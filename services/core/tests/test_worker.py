"""Slice 1.3 with real Redis + an in-process arq worker. Skipped if Redis isn't reachable.

Uses redis://127.0.0.1:6379/15 (override with KRUGGAR_TEST_REDIS_URL) and flushes that DB.
Start Redis with `docker compose up -d` from the repo root.
"""

import asyncio
import json
import os
import uuid

import pytest
from arq import Worker
from arq.connections import RedisSettings, create_pool

from kruggar import worker as worker_mod
from kruggar.agent.llm import LLMError
from kruggar.main import connect_redis, create_app
from kruggar.models import Base, Conversation, Task
from kruggar.runner import QUEUE_NAME
from tests.conftest import ScriptedLLM, register, say

REDIS_URL = os.environ.get("KRUGGAR_TEST_REDIS_URL", "redis://127.0.0.1:6379/15")


async def _redis_up() -> bool:
    try:
        pool = await create_pool(RedisSettings.from_dsn(REDIS_URL), retry=0)
        await pool.ping()
        await pool.aclose()
        return True
    except Exception:
        return False


class BlockingLLM(ScriptedLLM):
    """Hangs in complete() until cancelled, so a job is genuinely in flight."""

    def __init__(self):
        super().__init__()
        self.started = asyncio.Event()

    async def complete(self, **kw):
        self.started.set()
        await asyncio.sleep(3600)


@pytest.fixture
async def rapp(settings):
    if not await _redis_up():
        pytest.skip("Redis not reachable (docker compose up -d)")
    settings.redis_url = REDIS_URL
    llm = ScriptedLLM()
    app = create_app(settings, llm=llm)
    async with app.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    await connect_redis(app)
    await app.state.redis.flushdb()
    app.state.test_llm = llm
    yield app
    await app.state.redis.flushdb()
    await app.state.redis.aclose()
    await app.state.engine.dispose()


@pytest.fixture
async def rclient(rapp):
    from httpx import ASGITransport, AsyncClient

    async with AsyncClient(transport=ASGITransport(app=rapp), base_url="http://test") as c:
        yield c


def make_worker(app, burst=True) -> Worker:
    ctx = {"sessionmaker": app.state.sessionmaker, "orchestrator": app.state.orchestrator, "events": app.state.events}
    return Worker(functions=[worker_mod.drive_task], redis_pool=app.state.redis, queue_name=QUEUE_NAME, burst=burst,
                  ctx=ctx, max_tries=worker_mod.MAX_TRIES, allow_abort_jobs=True, poll_delay=0.05,
                  handle_signals=False, job_timeout=60)


async def _send(client, h, text):
    cid = (await client.post("/v1/conversations", headers=h)).json()["id"]
    r = await client.post(f"/v1/conversations/{cid}/messages", json={"text": text}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def _task(app, task_id) -> Task:
    async with app.state.sessionmaker() as db:
        return await db.get(Task, uuid.UUID(str(task_id)))


async def test_message_is_queued_then_worker_completes_with_events(rapp, rclient):
    u = await register(rclient)
    events: list[dict] = []
    user_id = None

    async def listen():
        async for e in rapp.state.events.subscribe(user_id):
            events.append(e)

    rapp.state.test_llm.push(say("Hello from the worker."))
    out = await _send(rclient, u["headers"], "are you there?")
    assert out["task"]["status"] == "queued" and out["reply"] is None
    user_id = (await _task(rapp, out["task"]["id"])).user_id
    listener = asyncio.create_task(listen())
    await asyncio.sleep(0.2)  # let SUBSCRIBE land before the worker publishes

    w = make_worker(rapp)
    await w.main()
    await asyncio.sleep(0.2)
    listener.cancel()

    assert (await _task(rapp, out["task"]["id"])).status == "completed"
    msgs = (await rclient.get(f"/v1/conversations/{out['task']['conversation_id']}/messages", headers=u["headers"])).json()
    assert msgs[-1]["content"] == "Hello from the worker."
    assert "".join(e["delta"] for e in events if e["type"] == "reply.delta").strip() == "Hello from the worker."
    assert events[-1]["type"] == "task.updated" and events[-1]["task"]["status"] == "completed"


async def test_transient_llm_failure_is_retried_by_the_worker(rapp, rclient, monkeypatch):
    monkeypatch.setattr(worker_mod, "RETRY_DELAYS_S", (0, 0, 0, 0, 0))
    u = await register(rclient)
    rapp.state.test_llm.push(LLMError("503", transient=True), say("Second time lucky."))
    out = await _send(rclient, u["headers"], "hello?")
    w = make_worker(rapp)
    await w.main()
    task = await _task(rapp, out["task"]["id"])
    assert task.status == "completed" and task.summary == "Second time lucky."
    assert len(rapp.state.test_llm.calls) == 2


async def test_cancel_aborts_a_running_job(rapp, rclient):
    llm = BlockingLLM()
    rapp.state.orchestrator.llm = llm
    u = await register(rclient)
    out = await _send(rclient, u["headers"], "think hard")
    w = make_worker(rapp, burst=False)
    run = asyncio.create_task(w.async_run())
    await asyncio.wait_for(llm.started.wait(), 10)

    r = await rclient.post(f"/v1/tasks/{out['task']['id']}/cancel", headers=u["headers"])
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "cancelled"
    task = await _task(rapp, out["task"]["id"])
    assert task.status == "cancelled"
    # the worker let go of the task and did not overwrite the cancellation
    assert await rapp.state.redis.get(f"kruggar:task-lock:{task.id}") is None
    await asyncio.sleep(0.3)
    assert (await _task(rapp, task.id)).status == "cancelled"
    run.cancel()  # Worker.close() raises SIGUSR1, which Windows lacks; it would also close the shared pool
    await asyncio.gather(run, return_exceptions=True)


async def test_restart_requeues_stranded_tasks(rapp, rclient):
    """API process died after creating the task but before (or without) a job: a worker start picks it up."""
    u = await register(rclient)
    cid = (await rclient.post("/v1/conversations", headers=u["headers"])).json()["id"]
    async with rapp.state.sessionmaker() as db:
        conv = await db.get(Conversation, uuid.UUID(cid))
        task = await rapp.state.orchestrator.start_task(db, conv, "still there?")  # queued, never dispatched
    n = await worker_mod.requeue_stranded(rapp.state.redis, rapp.state.sessionmaker, rapp.state.orchestrator)
    assert n == 1
    # a second start while that job is still queued doesn't double-queue it
    assert await worker_mod.requeue_stranded(rapp.state.redis, rapp.state.sessionmaker, rapp.state.orchestrator) == 0
    rapp.state.test_llm.push(say("Yes."))
    await make_worker(rapp).main()
    assert (await _task(rapp, task.id)).status == "completed"
    assert len(rapp.state.test_llm.calls) == 1  # driven once


async def test_decision_resumes_on_the_worker(rapp, rclient):
    from tests.conftest import call

    u = await register(rclient)
    h = u["headers"]
    mem = (await rclient.post("/v1/memories", json={"content": "Old fact", "kind": "fact"}, headers=h)).json()
    rapp.state.test_llm.push(call("memory_forget", {"memory_id": mem["id"]}), say("Forgotten."))
    out = await _send(rclient, h, "forget the old fact")
    await make_worker(rapp).main()
    assert (await _task(rapp, out["task"]["id"])).status == "awaiting_confirmation"
    conf = (await rclient.get("/v1/confirmations", headers=h)).json()[0]
    r = await rclient.post(f"/v1/confirmations/{conf['id']}/decision", json={"approve": True}, headers=h)
    assert r.json()["task"]["status"] == "queued"
    await make_worker(rapp).main()
    assert (await _task(rapp, out["task"]["id"])).status == "completed"
    assert (await rclient.get("/v1/memories", headers=h)).json() == []


def test_events_are_json_safe():
    from kruggar.agent.orchestrator import task_event

    t = Task(id=uuid.uuid4(), conversation_id=uuid.uuid4(), user_id=uuid.uuid4(), instruction="x", status="queued")
    json.dumps(task_event(t), default=str)
