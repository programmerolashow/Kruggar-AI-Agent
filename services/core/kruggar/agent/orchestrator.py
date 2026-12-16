"""Task orchestration: plan -> gate (grants, risk) -> execute -> verify -> report.

The persisted conversation history is the resumable state: the assistant message carrying
tool_calls is stored first; every tool call then gets exactly one tool-result message when its
step finishes (succeeded / failed / blocked / declined / cancelled). Pausing for a confirmation
leaves some calls unanswered until the user decides or moves on.

Entry points only record what happened (start_task, apply_decision, cancel); drive() does the
work. The API either calls drive() inline or hands the task id to a worker (kruggar.runner), so
drive() must be safe to call again on the same task: it no-ops on finished or paused tasks and
fails, without re-running, any step a crashed worker left mid-execution.

Every commit goes through _commit, which publishes the events staged since the last commit, so
subscribers only ever hear about committed state.
"""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass, field
from datetime import timedelta

from pydantic import ValidationError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar import audit
from kruggar.agent.llm import LLMError, LLMProvider
from kruggar.events import EventBus, NullEventBus
from kruggar.agent.permissions import PermissionChecker
from kruggar.agent.prompts import build_system_prompt
from kruggar.memory.service import MemoryService
from kruggar.models import (
    Confirmation,
    ConfirmationStatus,
    Conversation,
    Message,
    StepStatus,
    Task,
    TaskStatus,
    TaskStep,
    UserSettings,
    as_utc,
    utcnow,
)
from kruggar.reminders import ReminderService
from kruggar.tools.base import RiskLevel, Tool, ToolContext, ToolResult, Verification
from kruggar.tools.registry import ToolRegistry

log = logging.getLogger(__name__)

MAX_MODEL_TURNS = 8
HISTORY_LIMIT = 40
TOOL_TIMEOUT_S = 30
LLM_TIMEOUT_S = 150
CONFIRMATION_TTL = timedelta(minutes=15)
TERMINAL_TASK = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}
INTERRUPTED_STEP = {StepStatus.EXECUTING, StepStatus.VERIFYING}
FINISHED_STEP = {StepStatus.SUCCEEDED, StepStatus.FAILED, StepStatus.BLOCKED, StepStatus.DECLINED, StepStatus.CANCELLED}


class DecisionError(Exception):
    def __init__(self, status_code: int, message: str):
        super().__init__(message)
        self.status_code = status_code


class RetryableLLMFailure(Exception):
    """The LLM call failed in a way a later attempt may fix. The task's state is committed, so the
    caller can schedule drive() again; on the final attempt drive() reports the failure instead."""


def task_event(task: Task) -> dict:
    return {
        "type": "task.updated",
        "task": {"id": task.id, "conversation_id": task.conversation_id, "status": str(task.status),
                 "summary": task.summary, "error": task.error},
    }


@dataclass
class TurnResult:
    task: Task
    reply: str | None
    pending_confirmations: list[Confirmation] = field(default_factory=list)


class Orchestrator:
    def __init__(self, llm: LLMProvider, registry: ToolRegistry, memory: MemoryService, permissions: PermissionChecker,
                 events: EventBus | None = None):
        self.llm = llm
        self.registry = registry
        self.memory = memory
        self.permissions = permissions
        self.events: EventBus = events or NullEventBus()
        self.reminders = ReminderService(memory.cipher)

    # ------------------------------------------------------------------ entry points

    async def handle_user_message(self, db: AsyncSession, conversation: Conversation, text: str,
                                  channel: str = "text") -> TurnResult:
        """Inline convenience: start_task then drive in this process."""
        task = await self.start_task(db, conversation, text, channel)
        return await self.drive(db, task)

    async def decide(
        self, db: AsyncSession, confirmation: Confirmation, approve: bool, step_up_verified: bool
    ) -> TurnResult:
        """Inline convenience: apply_decision then drive in this process."""
        task = await self.apply_decision(db, confirmation, approve, step_up_verified)
        return await self.drive(db, task)

    async def start_task(self, db: AsyncSession, conversation: Conversation, text: str, channel: str = "text") -> Task:
        user_id = conversation.user_id
        superseded = await self._supersede_open_tasks(db, conversation)
        task = Task(user_id=user_id, conversation_id=conversation.id, instruction=text, channel=channel,
                    status=TaskStatus.QUEUED)
        db.add(task)
        await db.flush()
        await self._append(db, conversation, task, role="user", content=text)
        if conversation.title is None:
            conversation.title = text[:80]
        audit.record(db, user_id=user_id, actor="user", action="task.created", target_type="task", target_id=task.id,
                     detail={"channel": channel})
        await self._commit(db, task, *superseded)
        return task

    async def apply_decision(
        self, db: AsyncSession, confirmation: Confirmation, approve: bool, step_up_verified: bool
    ) -> Task:
        """Records the user's decision and leaves the task queued for drive()."""
        if confirmation.status != ConfirmationStatus.PENDING:
            raise DecisionError(409, f"confirmation already {confirmation.status}")
        if as_utc(confirmation.expires_at) < utcnow():
            confirmation.status = ConfirmationStatus.EXPIRED
            await db.commit()
            raise DecisionError(409, "confirmation expired")
        if approve and confirmation.requires_step_up and not step_up_verified:
            raise DecisionError(403, "this action requires step-up authentication")

        step = await db.get(TaskStep, confirmation.step_id)
        task = await db.get(Task, confirmation.task_id)
        conversation = await db.get(Conversation, task.conversation_id)
        confirmation.decided_at = utcnow()
        if approve:
            confirmation.status = ConfirmationStatus.APPROVED
            step.status = StepStatus.PENDING
            step.approved_at = utcnow()
        else:
            confirmation.status = ConfirmationStatus.DECLINED
            await self._finish_step(
                db, conversation, task, step, StepStatus.DECLINED, ToolResult(False, error="The user declined this action."), None
            )
        self._set_status(task, TaskStatus.QUEUED)
        audit.record(
            db,
            user_id=confirmation.user_id,
            actor="user",
            action="confirmation.approved" if approve else "confirmation.declined",
            target_type="task_step",
            target_id=step.id,
            detail={"tool": step.tool_name, "step_up": step_up_verified},
        )
        await self._commit(db, task)
        return task

    async def drive(self, db: AsyncSession, task: Task, *, final_attempt: bool = True) -> TurnResult:
        """Advances the task until it finishes or pauses. Raises RetryableLLMFailure on a
        transient LLM failure unless final_attempt."""
        if task.status in TERMINAL_TASK:
            return TurnResult(task, None)
        waiting = list(await db.scalars(
            select(Confirmation).where(Confirmation.task_id == task.id, Confirmation.status == ConfirmationStatus.PENDING)
        ))
        if waiting:
            return TurnResult(task, None, waiting)
        conversation = await db.get(Conversation, task.conversation_id)
        await self._fail_interrupted_steps(db, conversation, task)
        return await self._drive(db, conversation, task, final_attempt)

    async def cancel(self, db: AsyncSession, task: Task) -> None:
        conversation = await db.get(Conversation, task.conversation_id)
        await self._cancel_open_steps(db, conversation, task, "Cancelled by the user.")
        task.status = TaskStatus.CANCELLED
        task.completed_at = utcnow()
        audit.record(db, user_id=task.user_id, actor="user", action="task.cancelled", target_type="task", target_id=task.id)
        await self._commit(db, task)

    # ------------------------------------------------------------------ main loop

    async def _drive(self, db: AsyncSession, conversation: Conversation, task: Task, final_attempt: bool) -> TurnResult:
        settings = await self._settings(db, task.user_id)
        ctx = ToolContext(db=db, user_id=task.user_id, settings=settings, memory=self.memory,
                          reminders=self.reminders, task_id=task.id)

        for _ in range(MAX_MODEL_TURNS):
            pending = await self._process_pending_steps(db, conversation, task, ctx)
            if pending:
                await self._commit(db, task)
                return TurnResult(task, None, pending)

            self._set_status(task, TaskStatus.PLANNING)
            await self._commit(db, task)

            async def on_delta(delta: str) -> None:
                await self.events.publish(task.user_id, {"type": "reply.delta", "task_id": task.id,
                                                         "conversation_id": task.conversation_id, "delta": delta})
            try:
                messages = await self._build_messages(db, conversation, task, settings)
                resp = await asyncio.wait_for(
                    self.llm.complete(model=settings.llm_model, messages=messages, tools=self.registry.schemas(),
                                      on_delta=on_delta),
                    LLM_TIMEOUT_S,
                )
            except (LLMError, TimeoutError) as e:
                transient = isinstance(e, TimeoutError) or e.transient
                log.warning("LLM failure for task %s (transient=%s): %s", task.id, transient, e)
                if transient and not final_attempt:
                    raise RetryableLLMFailure(str(e) or type(e).__name__) from e
                reply = "I couldn't reach my reasoning service just now, so nothing was done. Please try again."
                await self._append(db, conversation, task, role="assistant", content=reply)
                self._finish_task(task, TaskStatus.FAILED, error=f"llm: {e or type(e).__name__}")
                await self._commit(db, task)
                return TurnResult(task, reply)

            if not resp.tool_calls:
                reply = resp.content or ""
                await self._append(db, conversation, task, role="assistant", content=reply)
                self._finish_task(task, await self._outcome(db, task), summary=reply[:500])
                await self._commit(db, task)
                return TurnResult(task, reply)

            # Persist the model's plan, then one step per tool call.
            stored_calls = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments) if tc.arguments is not None else tc.raw_arguments,
                    },
                    **({"extra_content": tc.extra} if tc.extra else {}),
                }
                for tc in resp.tool_calls
            ]
            await self._append(db, conversation, task, role="assistant", content=resp.content, tool_calls=stored_calls)
            next_seq = (await db.scalar(select(func.max(TaskStep.seq)).where(TaskStep.task_id == task.id)) or 0) + 1
            for i, tc in enumerate(resp.tool_calls):
                tool = self.registry.get(tc.name)
                db.add(
                    TaskStep(
                        task_id=task.id,
                        user_id=task.user_id,
                        seq=next_seq + i,
                        tool_name=tc.name,
                        tool_call_id=tc.id,
                        arguments=tc.arguments if tc.arguments is not None else {"_unparseable": tc.raw_arguments[:2000]},
                        risk_level=int(tool.risk) if tool else int(RiskLevel.CRITICAL),
                        status=StepStatus.PENDING,
                    )
                )
            await db.flush()

        await self._cancel_open_steps(db, conversation, task, "Not executed: step limit reached.")
        reply = "That took more steps than I'm allowed in one go, so I stopped. Here's where things stand in the task log."
        await self._append(db, conversation, task, role="assistant", content=reply)
        self._finish_task(task, TaskStatus.FAILED, error="model turn limit reached")
        await self._commit(db, task)
        return TurnResult(task, reply)

    async def _process_pending_steps(
        self, db: AsyncSession, conversation: Conversation, task: Task, ctx: ToolContext
    ) -> list[Confirmation]:
        """Runs pending steps in order. Returns confirmations if paused."""
        steps = await db.scalars(
            select(TaskStep).where(TaskStep.task_id == task.id, TaskStep.status == StepStatus.PENDING).order_by(TaskStep.seq)
        )
        for step in list(steps):
            tool = self.registry.get(step.tool_name)
            if tool is None:
                await self._finish_step(db, conversation, task, step, StepStatus.FAILED,
                                        ToolResult(False, error=f"unknown tool {step.tool_name!r}"), None)
                continue
            try:
                args = tool.Args.model_validate(step.arguments)
            except ValidationError as e:
                await self._finish_step(db, conversation, task, step, StepStatus.FAILED,
                                        ToolResult(False, error=f"invalid arguments: {e.errors(include_url=False)}"), None)
                continue

            missing = await self.permissions.missing(db, task.user_id, tool)
            if missing:
                self._set_status(task, TaskStatus.AWAITING_PERMISSION)
                await self._finish_step(db, conversation, task, step, StepStatus.BLOCKED,
                                        ToolResult(False, error=f"missing permissions: {', '.join(missing)}. "
                                                   "The user must connect/grant these first."), None)
                continue

            if step.approved_at is None and self._needs_confirmation(tool, ctx.settings):
                step.status = StepStatus.AWAITING_CONFIRMATION
                conf = Confirmation(
                    user_id=task.user_id,
                    task_id=task.id,
                    step_id=step.id,
                    summary=await tool.describe(ctx, args),
                    status=ConfirmationStatus.PENDING,
                    requires_step_up=tool.risk >= RiskLevel.CRITICAL,
                    expires_at=utcnow() + CONFIRMATION_TTL,
                )
                db.add(conf)
                self._set_status(task, TaskStatus.AWAITING_CONFIRMATION)
                await db.flush()
                self._stage(db, task.user_id, {"type": "confirmation.created", "confirmation": {
                    "id": conf.id, "task_id": task.id, "step_id": step.id, "summary": conf.summary,
                    "requires_step_up": conf.requires_step_up, "expires_at": conf.expires_at}})
                return [conf]

            await self._execute_step(db, conversation, task, step, tool, args, ctx)
        return []

    async def _execute_step(self, db, conversation, task, step: TaskStep, tool: Tool, args, ctx: ToolContext) -> None:
        self._set_status(task, TaskStatus.EXECUTING)
        step.status = StepStatus.EXECUTING
        step.started_at = utcnow()
        await db.flush()
        try:
            result = await asyncio.wait_for(tool.run(ctx, args), TOOL_TIMEOUT_S)
        except TimeoutError:
            result = ToolResult(False, error=f"timed out after {TOOL_TIMEOUT_S}s")
        except Exception as e:  # tool bugs must not crash the task loop
            log.exception("tool %s raised", tool.name)
            result = ToolResult(False, error=f"tool error: {type(e).__name__}")

        verification: Verification | None = None
        if result.ok:
            self._set_status(task, TaskStatus.VERIFYING)
            step.status = StepStatus.VERIFYING
            await db.flush()
            try:
                verification = await asyncio.wait_for(tool.verify(ctx, args, result), TOOL_TIMEOUT_S)
            except Exception as e:
                log.exception("verify for %s raised", tool.name)
                verification = Verification(False, f"verification error: {type(e).__name__}")
        status = StepStatus.SUCCEEDED if result.ok and verification and verification.verified else StepStatus.FAILED
        await self._finish_step(db, conversation, task, step, status, result, verification)
        audit.record(
            db, user_id=task.user_id, actor="assistant", action="tool.executed", target_type="task_step",
            target_id=step.id, detail={"tool": tool.name, "status": status, "risk": int(tool.risk)},
        )
        await self._commit(db, task)

    # ------------------------------------------------------------------ helpers

    @staticmethod
    def _needs_confirmation(tool: Tool, settings: UserSettings) -> bool:
        if tool.risk >= RiskLevel.CRITICAL:
            return True
        if tool.risk == RiskLevel.SENSITIVE:
            return tool.name not in (settings.auto_approved_tools or [])
        return False

    async def _finish_step(self, db, conversation, task, step: TaskStep, status: StepStatus,
                           result: ToolResult, verification: Verification | None) -> None:
        step.status = status
        step.result = result.data or None
        step.error = result.error
        step.verified = verification.verified if verification else False
        step.verification_detail = verification.detail if verification else None
        step.finished_at = utcnow()
        payload = {
            "ok": result.ok,
            "verified": step.verified,
            "status": str(status),
            "data": result.data,
            "error": result.error,
            "verification": step.verification_detail,
        }
        await self._append(db, conversation, task, role="tool", content=json.dumps(payload, default=str),
                           tool_call_id=step.tool_call_id)

    async def _cancel_open_steps(self, db, conversation, task: Task, reason: str) -> None:
        open_steps = await db.scalars(
            select(TaskStep).where(TaskStep.task_id == task.id, TaskStep.status.not_in([s.value for s in FINISHED_STEP]))
            .order_by(TaskStep.seq)
        )
        for step in list(open_steps):
            await self._finish_step(db, conversation, task, step, StepStatus.CANCELLED, ToolResult(False, error=reason), None)
        confs = await db.scalars(
            select(Confirmation).where(Confirmation.task_id == task.id, Confirmation.status == ConfirmationStatus.PENDING)
        )
        for c in confs:
            c.status = ConfirmationStatus.EXPIRED
            c.decided_at = utcnow()

    async def _supersede_open_tasks(self, db, conversation: Conversation) -> None:
        open_tasks = await db.scalars(
            select(Task).where(
                Task.conversation_id == conversation.id,
                Task.status.in_([TaskStatus.AWAITING_CONFIRMATION.value, TaskStatus.AWAITING_PERMISSION.value]),
            )
        )
        superseded = list(open_tasks)
        for t in superseded:
            await self._cancel_open_steps(db, conversation, t, "Not executed: the user moved on to a new request.")
            self._finish_task(t, TaskStatus.CANCELLED, error="superseded by a new message")
        return superseded

    async def _fail_interrupted_steps(self, db, conversation: Conversation, task: Task) -> None:
        """A step left executing/verifying means the process running it died. The tool may or may
        not have acted, so the step is failed (and the model told) rather than run a second time."""
        steps = list(await db.scalars(
            select(TaskStep).where(TaskStep.task_id == task.id, TaskStep.status.in_([s.value for s in INTERRUPTED_STEP]))
            .order_by(TaskStep.seq)
        ))
        for step in steps:
            await self._finish_step(db, conversation, task, step, StepStatus.FAILED, ToolResult(
                False, error="Interrupted: the worker stopped while this step was running. It may or may not have "
                             "taken effect and was not retried automatically. Check its result before repeating it."), None)
            audit.record(db, user_id=task.user_id, actor="system", action="step.interrupted", target_type="task_step",
                         target_id=step.id, detail={"tool": step.tool_name})
        if steps:
            await self._commit(db, task)
    async def _outcome(self, db, task: Task) -> TaskStatus:
        steps = list(await db.scalars(select(TaskStep).where(TaskStep.task_id == task.id).order_by(TaskStep.seq)))
        finished = [s for s in steps if s.status in (StepStatus.SUCCEEDED, StepStatus.FAILED, StepStatus.BLOCKED)]
        if finished and finished[-1].status == StepStatus.BLOCKED:
            return TaskStatus.AWAITING_PERMISSION  # surfaced in the dashboard; superseded by the next message
        if finished and finished[-1].status == StepStatus.FAILED:
            return TaskStatus.FAILED
        if any(s.status == StepStatus.DECLINED for s in steps) and not any(s.status == StepStatus.SUCCEEDED for s in steps):
            return TaskStatus.CANCELLED
        return TaskStatus.COMPLETED

    async def _build_messages(self, db, conversation: Conversation, task: Task, settings: UserSettings) -> list[dict]:
        rows = list(
            await db.scalars(
                select(Message).where(Message.conversation_id == conversation.id).order_by(Message.seq.desc()).limit(HISTORY_LIMIT)
            )
        )
        rows.reverse()
        while rows and rows[0].role == "tool":  # never start mid tool-exchange
            rows.pop(0)
        memories = await self.memory.search(db, task.user_id, task.instruction) if settings.memory_enabled else []
        out: list[dict] = [{"role": "system", "content": build_system_prompt(settings.timezone, memories, task.channel)}]
        for m in rows:
            if m.role == "tool":
                out.append({"role": "tool", "tool_call_id": m.tool_call_id, "content": m.content or ""})
            elif m.role == "assistant" and m.tool_calls:
                out.append({"role": "assistant", "content": m.content, "tool_calls": m.tool_calls})
            else:
                out.append({"role": m.role, "content": m.content or ""})
        return out

    async def _append(self, db, conversation: Conversation, task: Task | None, *, role: str, content: str | None,
                      tool_calls: list | None = None, tool_call_id: str | None = None) -> Message:
        seq = (await db.scalar(select(func.max(Message.seq)).where(Message.conversation_id == conversation.id)) or 0) + 1
        msg = Message(conversation_id=conversation.id, user_id=conversation.user_id, task_id=task.id if task else None,
                      seq=seq, role=role, content=content, tool_calls=tool_calls, tool_call_id=tool_call_id)
        db.add(msg)
        conversation.updated_at = utcnow()
        await db.flush()
        self._stage(db, conversation.user_id, {"type": "message.created", "message": {
            "id": msg.id, "conversation_id": conversation.id, "task_id": msg.task_id, "seq": seq, "role": role}})
        return msg

    @staticmethod
    def _stage(db: AsyncSession, user_id: uuid.UUID, event: dict) -> None:
        db.info.setdefault("kruggar_events", []).append((user_id, event))

    async def _commit(self, db: AsyncSession, *tasks: Task) -> None:
        """Commit, then publish what was staged plus a task.updated per task given."""
        staged = db.info.pop("kruggar_events", [])
        staged.extend((t.user_id, task_event(t)) for t in tasks)
        try:
            await db.commit()
        except Exception:
            db.info.pop("kruggar_events", None)
            raise
        for user_id, event in staged:
            await self.events.publish(user_id, event)

    async def _settings(self, db, user_id: uuid.UUID) -> UserSettings:
        s = await db.get(UserSettings, user_id)
        if s is None:
            s = UserSettings(user_id=user_id, timezone="UTC", auto_approved_tools=[], memory_enabled=True)
            db.add(s)
            await db.flush()
        return s

    @staticmethod
    def _set_status(task: Task, status: TaskStatus) -> None:
        task.status = status
        task.updated_at = utcnow()

    @staticmethod
    def _finish_task(task: Task, status: TaskStatus, *, summary: str | None = None, error: str | None = None) -> None:
        task.status = status
        task.summary = summary
        task.error = error
        task.updated_at = task.completed_at = utcnow()
