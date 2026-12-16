"""Per-user event stream: the orchestrator publishes, WebSocket connections subscribe.

Events are notifications, not the source of truth: every one of them describes state that is
already committed to the database (except reply.delta, which is streamed text whose final form
is committed as a message). A client that misses events refetches over HTTP.

Event shapes (all carry "type"):
  task.updated        {task: {id, conversation_id, status, summary, error}}
  task.retrying       {task_id, attempt, delay_s, reason}
  message.created     {message: {id, conversation_id, task_id, seq, role}}
  confirmation.created{confirmation: {id, task_id, step_id, summary, requires_step_up, expires_at}}
  reply.delta         {task_id, conversation_id, delta}
  reminder.due        {reminder: {id, text, due_at, task_id}}
"""

import asyncio
import json
import logging
import uuid
from collections import defaultdict
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Protocol

log = logging.getLogger(__name__)


def channel(user_id: uuid.UUID | str) -> str:
    return f"kruggar:events:{user_id}"


class EventBus(Protocol):
    async def publish(self, user_id: uuid.UUID, event: dict) -> None: ...

    def subscribe(self, user_id: uuid.UUID) -> "AsyncIterator[dict]": ...


class MemoryEventBus:
    """Single-process bus, used when core runs without Redis (tests, inline mode)."""

    def __init__(self) -> None:
        self._subs: dict[str, set[asyncio.Queue]] = defaultdict(set)

    async def publish(self, user_id: uuid.UUID, event: dict) -> None:
        for q in list(self._subs.get(str(user_id), ())):
            q.put_nowait(event)

    @asynccontextmanager
    async def _queue(self, user_id: uuid.UUID):
        q: asyncio.Queue = asyncio.Queue()
        self._subs[str(user_id)].add(q)
        try:
            yield q
        finally:
            self._subs[str(user_id)].discard(q)

    async def subscribe(self, user_id: uuid.UUID) -> AsyncIterator[dict]:
        async with self._queue(user_id) as q:
            while True:
                yield await q.get()


class RedisEventBus:
    """Redis pub/sub: workers publish, any API process forwards to its WebSockets."""

    def __init__(self, redis) -> None:  # redis.asyncio.Redis
        self._redis = redis

    async def publish(self, user_id: uuid.UUID, event: dict) -> None:
        try:
            await self._redis.publish(channel(user_id), json.dumps(event, default=str))
        except Exception:  # events are best-effort; the DB already holds the state
            log.warning("event publish failed", exc_info=True)

    async def subscribe(self, user_id: uuid.UUID) -> AsyncIterator[dict]:
        pubsub = self._redis.pubsub()
        await pubsub.subscribe(channel(user_id))
        try:
            async for msg in pubsub.listen():
                if msg.get("type") == "message":
                    yield json.loads(msg["data"])
        finally:
            await pubsub.unsubscribe()
            await pubsub.aclose()


class NullEventBus:
    async def publish(self, user_id: uuid.UUID, event: dict) -> None:
        return None

    async def subscribe(self, user_id: uuid.UUID) -> AsyncIterator[dict]:
        await asyncio.Event().wait()
        yield {}  # pragma: no cover
