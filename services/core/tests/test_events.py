"""Slice 1.3 (inline mode): events, streaming deltas, retries, interrupted steps, WebSocket auth."""

import asyncio
import json

import pytest
from cryptography.fernet import Fernet
from sqlalchemy import select
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from kruggar.agent.llm import LLMError
from kruggar.agent.orchestrator import RetryableLLMFailure
from kruggar.config import Settings
from kruggar.main import create_app
from kruggar.models import Base, Conversation, StepStatus, Task, TaskStatus, TaskStep
from tests.conftest import ScriptedLLM, call, say
from tests.test_orchestrator import _conv, _send


class Collector:
    def __init__(self, bus, user_id):
        self.events: list[dict] = []
        self._task = asyncio.create_task(self._run(bus, user_id))

    async def _run(self, bus, user_id):
        async for e in bus.subscribe(user_id):
            self.events.append(json.loads(json.dumps(e, default=str)))

    async def stop(self):
        await asyncio.sleep(0)
        self._task.cancel()

    def of(self, kind):
        return [e for e in self.events if e["type"] == kind]


async def _user_id(app):
    async with app.state.sessionmaker() as db:
        return (await db.scalar(select(Conversation.user_id))) or None


async def test_events_and_streamed_reply(app, client, user, llm):
    h = user["headers"]
    cid = await _conv(client, h)
    uid = await _user_id(app)
    col = Collector(app.state.events, uid)
    await asyncio.sleep(0)
    llm.push(say("I'm here and listening."))
    out = await _send(client, h, cid, "are you there?")
    await col.stop()

    statuses = [e["task"]["status"] for e in col.of("task.updated") if e["task"]["id"] == out["task"]["id"]]
    assert statuses[0] == "queued" and statuses[-1] == "completed" and "planning" in statuses
    assert "".join(e["delta"] for e in col.of("reply.delta")).strip() == "I'm here and listening."
    assert [e["message"]["role"] for e in col.of("message.created")] == ["user", "assistant"]
    # task.updated for "completed" comes after the assistant message is announced
    kinds = [(e["type"], e.get("task", {}).get("status")) for e in col.events]
    assert kinds.index(("task.updated", "completed")) > kinds.index(("message.created", None))


async def test_confirmation_event(app, client, user, llm):
    h = user["headers"]
    mem = (await client.post("/v1/memories", json={"content": "Likes tea", "kind": "preference"}, headers=h)).json()
    cid = await _conv(client, h)
    col = Collector(app.state.events, await _user_id(app))
    await asyncio.sleep(0)
    llm.push(call("memory_forget", {"memory_id": mem["id"]}))
    out = await _send(client, h, cid, "forget that I like tea")
    await col.stop()
    [conf] = col.of("confirmation.created")
    assert conf["confirmation"]["id"] == out["pending_confirmations"][0]["id"]
    assert conf["confirmation"]["summary"] == 'Forget this memory: "Likes tea"'
    assert col.of("task.updated")[-1]["task"]["status"] == "awaiting_confirmation"


async def _queued_task(app, client, h, text="hi"):
    cid = await _conv(client, h)
    async with app.state.sessionmaker() as db:
        conv = await db.get(Conversation, __import__("uuid").UUID(cid))
        return (await app.state.orchestrator.start_task(db, conv, text)).id


async def test_transient_llm_failure_is_retryable_then_resumes(app, client, user, llm):
    task_id = await _queued_task(app, client, user["headers"])
    orch = app.state.orchestrator
    llm.push(LLMError("503 overloaded", transient=True), say("Back now."))
    async with app.state.sessionmaker() as db:
        task = await db.get(Task, task_id)
        with pytest.raises(RetryableLLMFailure):
            await orch.drive(db, task, final_attempt=False)
    async with app.state.sessionmaker() as db:
        task = await db.get(Task, task_id)
        assert task.status == TaskStatus.PLANNING  # state kept for the retry
        result = await orch.drive(db, task, final_attempt=False)
        assert result.reply == "Back now." and task.status == TaskStatus.COMPLETED


async def test_transient_failure_on_final_attempt_reports(app, client, user, llm):
    task_id = await _queued_task(app, client, user["headers"])
    llm.push(LLMError("timeout", transient=True))
    async with app.state.sessionmaker() as db:
        task = await db.get(Task, task_id)
        result = await app.state.orchestrator.drive(db, task, final_attempt=True)
        assert task.status == TaskStatus.FAILED and "couldn't reach" in result.reply


async def test_permanent_llm_failure_is_not_retried(app, client, user, llm):
    task_id = await _queued_task(app, client, user["headers"])
    llm.push(LLMError("400 bad request", transient=False))
    async with app.state.sessionmaker() as db:
        task = await db.get(Task, task_id)
        await app.state.orchestrator.drive(db, task, final_attempt=False)
        assert task.status == TaskStatus.FAILED


async def test_drive_is_a_noop_on_finished_and_paused_tasks(app, client, user, llm):
    h = user["headers"]
    mem = (await client.post("/v1/memories", json={"content": "x", "kind": "fact"}, headers=h)).json()
    cid = await _conv(client, h)
    llm.push(call("memory_forget", {"memory_id": mem["id"]}))
    out = await _send(client, h, cid, "forget x")
    calls_before = len(llm.calls)
    async with app.state.sessionmaker() as db:
        task = await db.get(Task, __import__("uuid").UUID(out["task"]["id"]))
        r = await app.state.orchestrator.drive(db, task)  # paused: must not call the model again
        assert task.status == TaskStatus.AWAITING_CONFIRMATION and len(r.pending_confirmations) == 1
    assert len(llm.calls) == calls_before


async def test_step_left_executing_is_failed_not_rerun(app, client, user, llm):
    """A worker died mid-step: the next drive fails that step and tells the model, without re-running it."""
    task_id = await _queued_task(app, client, user["headers"], "save a memory")
    async with app.state.sessionmaker() as db:
        task = await db.get(Task, task_id)
        conv = await db.get(Conversation, task.conversation_id)
        orch = app.state.orchestrator
        await orch._append(db, conv, task, role="assistant", content=None, tool_calls=[
            {"id": "c1", "type": "function", "function": {"name": "memory_save", "arguments": '{"content": "a", "kind": "fact"}'}}])
        db.add(TaskStep(task_id=task.id, user_id=task.user_id, seq=1, tool_name="memory_save", tool_call_id="c1",
                        arguments={"content": "a", "kind": "fact"}, risk_level=1, status=StepStatus.EXECUTING))
        task.status = TaskStatus.EXECUTING
        await db.commit()
    llm.push(say("That step was interrupted; I didn't repeat it."))
    async with app.state.sessionmaker() as db:
        task = await db.get(Task, task_id)
        await app.state.orchestrator.drive(db, task)
        step = await db.scalar(select(TaskStep).where(TaskStep.task_id == task_id))
        assert step.status == StepStatus.FAILED and "Interrupted" in step.error
        assert task.status == TaskStatus.FAILED
    tool_msg = llm.calls[-1]["messages"][-1]
    assert tool_msg["role"] == "tool" and "Interrupted" in tool_msg["content"]
    assert (await client.get("/v1/memories", headers=user["headers"])).json() == []  # not re-run


# ---------------------------------------------------------------- WebSocket (sync TestClient)

@pytest.fixture
def ws_app(tmp_path):
    settings = Settings(database_url=f"sqlite+aiosqlite:///{(tmp_path / 'ws.db').as_posix()}", jwt_secret="y" * 48,
                        data_encryption_keys=Fernet.generate_key().decode(), cors_origins=["http://localhost:3000"],
                        redis_url=None)
    llm = ScriptedLLM()
    app = create_app(settings, llm=llm)

    async def create_all():
        async with app.state.engine.begin() as conn:
            await conn.run_sync(Base.metadata.create_all)
    with TestClient(app) as tc:
        tc.portal.call(create_all)
        r = tc.post("/v1/auth/register", json={"email": "w@example.com", "password": "correct horse battery"})
        h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        tc.refresh_token = r.json()["refresh_token"]
        yield tc, h, llm


def _ticket(tc, h):
    r = tc.post("/v1/ws-ticket", headers=h)
    assert r.status_code == 200, r.text
    return r.json()["ticket"]


def test_ws_streams_task_events(ws_app):
    tc, h, llm = ws_app
    cid = tc.post("/v1/conversations", headers=h).json()["id"]
    with tc.websocket_connect(f"/v1/ws?ticket={_ticket(tc, h)}", headers={"origin": "http://localhost:3000"}) as ws:
        assert ws.receive_json()["type"] == "hello"
        llm.push(say("Hello there."))
        tc.post(f"/v1/conversations/{cid}/messages", json={"text": "hi"}, headers=h)
        seen = []
        while not seen or seen[-1] != ("task.updated", "completed"):
            e = ws.receive_json()
            seen.append((e["type"], e.get("task", {}).get("status")))
        assert ("reply.delta", None) in seen
        ws.send_json({"type": "ping"})
        assert ws.receive_json()["type"] == "pong"


@pytest.mark.parametrize("bad", ["", "not-a-token", "ACCESS"])
def test_ws_rejects_bad_tickets(ws_app, bad):
    tc, h, _ = ws_app
    ticket = h["Authorization"].split()[1] if bad == "ACCESS" else bad  # an access token is not a ticket
    with pytest.raises(WebSocketDisconnect) as e:
        with tc.websocket_connect(f"/v1/ws?ticket={ticket}") as ws:
            ws.receive_json()
    assert e.value.code == 4401


def test_ws_rejects_foreign_origin_and_revoked_session(ws_app):
    tc, h, _ = ws_app
    with pytest.raises(WebSocketDisconnect) as e:
        with tc.websocket_connect(f"/v1/ws?ticket={_ticket(tc, h)}", headers={"origin": "https://evil.example"}) as ws:
            ws.receive_json()
    assert e.value.code == 4403
    ticket = _ticket(tc, h)
    assert tc.post("/v1/auth/logout", json={"refresh_token": tc.refresh_token}, headers=h).status_code == 204
    with pytest.raises(WebSocketDisconnect) as e:
        with tc.websocket_connect(f"/v1/ws?ticket={ticket}") as ws:
            ws.receive_json()
    assert e.value.code == 4401


def test_ws_ticket_requires_auth(ws_app):
    tc, _, _ = ws_app
    assert tc.post("/v1/ws-ticket").status_code == 401


# ---------------------------------------------------------------- voice channel (slice 1.4)

async def test_voice_turn_gets_spoken_reply_rules(client, user, llm):
    h = user["headers"]
    cid = await _conv(client, h)
    llm.push(say("Yes, I'm here."))
    r = await client.post(f"/v1/conversations/{cid}/messages", json={"text": "hey kruggar are you there", "channel": "voice"},
                          headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["task"]["channel"] == "voice"
    system = llm.calls[0]["messages"][0]["content"]
    assert "read aloud" in system and "no markdown" in system
    # a typed turn in the same conversation does not get the voice rules
    llm.push(say("Sure."))
    out = await _send(client, h, cid, "thanks")
    assert out["task"]["channel"] == "text"
    assert "read aloud" not in llm.calls[1]["messages"][0]["content"]


async def test_unknown_channel_rejected(client, user):
    cid = await _conv(client, user["headers"])
    r = await client.post(f"/v1/conversations/{cid}/messages", json={"text": "hi", "channel": "fax"}, headers=user["headers"])
    assert r.status_code == 422
