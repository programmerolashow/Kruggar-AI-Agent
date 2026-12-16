"""Conversations, tasks and confirmations."""

import uuid

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.agent.orchestrator import DecisionError, TurnResult
from kruggar.runner import CancelTimeout
from kruggar.db import get_db
from kruggar.deps import current_user
from kruggar.models import Confirmation, Conversation, Message, Task, TaskStatus, TaskStep, User
from kruggar.schemas import (
    ConfirmationOut,
    ConversationOut,
    DecisionIn,
    MessageOut,
    SendMessageIn,
    StepOut,
    TaskDetailOut,
    TaskOut,
    TurnOut,
)
from kruggar.security.tokens import TokenError, decode_token

router = APIRouter(prefix="/v1", tags=["agent"])
TERMINAL = {TaskStatus.COMPLETED, TaskStatus.FAILED, TaskStatus.CANCELLED}


def _not_found() -> HTTPException:
    return HTTPException(status.HTTP_404_NOT_FOUND, "not found")


async def _owned(db: AsyncSession, model, obj_id: uuid.UUID, user: User):
    obj = await db.scalar(select(model).where(model.id == obj_id, model.user_id == user.id))
    if obj is None:
        raise _not_found()
    return obj


def _turn(r: TurnResult) -> TurnOut:
    return TurnOut(
        task=TaskOut.model_validate(r.task),
        reply=r.reply,
        pending_confirmations=[ConfirmationOut.model_validate(c) for c in r.pending_confirmations],
    )


@router.post("/conversations", response_model=ConversationOut, status_code=201)
async def create_conversation(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    conv = Conversation(user_id=user.id)
    db.add(conv)
    await db.commit()
    return conv


@router.get("/conversations", response_model=list[ConversationOut])
async def list_conversations(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    rows = await db.scalars(select(Conversation).where(Conversation.user_id == user.id).order_by(Conversation.updated_at.desc()).limit(100))
    return list(rows)


@router.get("/conversations/{conversation_id}/messages", response_model=list[MessageOut])
async def list_messages(conversation_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    await _owned(db, Conversation, conversation_id, user)
    rows = await db.scalars(select(Message).where(Message.conversation_id == conversation_id).order_by(Message.seq))
    return list(rows)


@router.post("/conversations/{conversation_id}/messages", response_model=TurnOut)
async def send_message(conversation_id: uuid.UUID, body: SendMessageIn, request: Request,
                       db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    """Starts a task. Inline mode returns the finished turn; worker mode returns the queued task at
    once (reply=null) and the outcome arrives as events on /v1/ws (or by polling the task)."""
    conv = await _owned(db, Conversation, conversation_id, user)
    task = await request.app.state.orchestrator.start_task(db, conv, body.text, body.channel)
    return _turn(await request.app.state.runner.run(db, task))


@router.get("/tasks", response_model=list[TaskOut])
async def list_tasks(status_filter: str | None = Query(None, alias="status"),
                     db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    q = select(Task).where(Task.user_id == user.id)
    if status_filter:
        q = q.where(Task.status == status_filter)
    return list(await db.scalars(q.order_by(Task.created_at.desc()).limit(100)))


@router.get("/tasks/{task_id}", response_model=TaskDetailOut)
async def get_task(task_id: uuid.UUID, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    task = await _owned(db, Task, task_id, user)
    steps = await db.scalars(select(TaskStep).where(TaskStep.task_id == task.id).order_by(TaskStep.seq))
    return TaskDetailOut(**TaskOut.model_validate(task).model_dump(), steps=[StepOut.model_validate(s) for s in steps])


@router.post("/tasks/{task_id}/cancel", response_model=TaskOut)
async def cancel_task(task_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    task = await _owned(db, Task, task_id, user)
    if task.status in TERMINAL:
        raise HTTPException(status.HTTP_409_CONFLICT, f"task already {task.status}")
    try:
        await request.app.state.runner.cancel(db, task)
    except CancelTimeout:
        raise HTTPException(status.HTTP_503_SERVICE_UNAVAILABLE, "the task is busy; try cancelling again")
    return task


@router.get("/confirmations", response_model=list[ConfirmationOut])
async def list_confirmations(status_filter: str | None = Query("pending", alias="status"),
                             db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    q = select(Confirmation).where(Confirmation.user_id == user.id)
    if status_filter:
        q = q.where(Confirmation.status == status_filter)
    return list(await db.scalars(q.order_by(Confirmation.created_at.desc()).limit(100)))


@router.post("/confirmations/{confirmation_id}/decision", response_model=TurnOut)
async def decide(confirmation_id: uuid.UUID, body: DecisionIn, request: Request,
                 db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    conf = await db.scalar(
        select(Confirmation).where(Confirmation.id == confirmation_id, Confirmation.user_id == user.id).with_for_update()
    )
    if conf is None:
        raise _not_found()
    step_up_ok = False
    if body.step_up_token:
        try:
            claims = decode_token(request.app.state.settings.jwt_secret, body.step_up_token, "step_up")
            step_up_ok = claims["sub"] == str(user.id)
        except TokenError:
            step_up_ok = False
    try:
        task = await request.app.state.orchestrator.apply_decision(db, conf, body.approve, step_up_ok)
    except DecisionError as e:
        raise HTTPException(e.status_code, str(e))
    return _turn(await request.app.state.runner.run(db, task))
