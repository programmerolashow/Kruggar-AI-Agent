"""Where drive() runs: inline in the API process, or on an arq worker via Redis.

Only one drive() may touch a task at a time. With workers that is a Redis lock per task
(TaskLock), renewed while held so a crashed worker's lock lapses within LOCK_TTL_S. Cancelling a
running task aborts its arq job and then takes the same lock before writing, so the worker can't
overwrite the cancellation with a later commit.
"""

import asyncio
import logging
import secrets
import uuid
from typing import Protocol

from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.agent.orchestrator import TERMINAL_TASK, Orchestrator, TurnResult
from kruggar.models import Task

log = logging.getLogger(__name__)

QUEUE_NAME = "kruggar:queue"
LOCK_TTL_S = 60
LOCK_RENEW_S = 20
CANCEL_LOCK_WAIT_S = 15


class CancelTimeout(Exception):
    """The task's worker did not let go in time; nothing was changed."""


class TaskRunner(Protocol):
    async def run(self, db: AsyncSession, task: Task) -> TurnResult:
        """Drive the task now (inline) or queue it (worker). Inline returns the finished turn;
        queued returns the task as it stands, with reply=None."""
        ...

    async def cancel(self, db: AsyncSession, task: Task) -> None: ...


class InlineRunner:
    def __init__(self, orchestrator: Orchestrator):
        self.orchestrator = orchestrator

    async def run(self, db: AsyncSession, task: Task) -> TurnResult:
        return await self.orchestrator.drive(db, task)

    async def cancel(self, db: AsyncSession, task: Task) -> None:
        await self.orchestrator.cancel(db, task)


def jobs_key(task_id: uuid.UUID | str) -> str:
    """Redis set of every arq job id queued for the task (cancel aborts them all)."""
    return f"kruggar:task-jobs:{task_id}"


async def task_job_ids(redis, task_id: uuid.UUID | str) -> list[str]:
    return [j.decode() if isinstance(j, bytes) else j for j in await redis.smembers(jobs_key(task_id))]


class TaskLock:
    _RELEASE = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('del', KEYS[1]) else return 0 end"
    _RENEW = "if redis.call('get', KEYS[1]) == ARGV[1] then return redis.call('pexpire', KEYS[1], ARGV[2]) else return 0 end"

    def __init__(self, redis, task_id: uuid.UUID | str):
        self.redis = redis
        self.key = f"kruggar:task-lock:{task_id}"
        self.token = secrets.token_hex(16)
        self._renewer: asyncio.Task | None = None

    async def acquire(self, wait_s: float = 0) -> bool:
        loop = asyncio.get_running_loop()
        deadline = loop.time() + wait_s
        while True:
            if await self.redis.set(self.key, self.token, nx=True, ex=LOCK_TTL_S):
                self._renewer = asyncio.create_task(self._renew())
                return True
            if loop.time() >= deadline:
                return False
            await asyncio.sleep(0.25)

    async def _renew(self) -> None:
        while True:
            await asyncio.sleep(LOCK_RENEW_S)
            try:
                await self.redis.eval(self._RENEW, 1, self.key, self.token, LOCK_TTL_S * 1000)
            except Exception:
                log.warning("task lock renew failed for %s", self.key, exc_info=True)

    async def release(self) -> None:
        if self._renewer:
            self._renewer.cancel()
            self._renewer = None
        await self.redis.eval(self._RELEASE, 1, self.key, self.token)


class ArqRunner:
    def __init__(self, orchestrator: Orchestrator, pool):  # pool: arq.ArqRedis
        self.orchestrator = orchestrator
        self.pool = pool

    async def run(self, db: AsyncSession, task: Task) -> TurnResult:
        job_id = f"drive:{task.id}:{secrets.token_hex(4)}"
        await self.pool.sadd(jobs_key(task.id), job_id)
        await self.pool.expire(jobs_key(task.id), 24 * 3600)
        await self.pool.enqueue_job("drive_task", str(task.id), _job_id=job_id, _queue_name=QUEUE_NAME)
        return TurnResult(task, None)

    async def cancel(self, db: AsyncSession, task: Task) -> None:
        from arq.jobs import Job

        for job_id in await task_job_ids(self.pool, task.id):
            try:
                await Job(job_id, self.pool, _queue_name=QUEUE_NAME).abort(timeout=0)
            except Exception:  # abort(timeout=0) raises once it has asked; the lock below is what we rely on
                pass
        lock = TaskLock(self.pool, task.id)
        if not await lock.acquire(wait_s=CANCEL_LOCK_WAIT_S):
            raise CancelTimeout(f"task {task.id} is still held by a worker")
        try:
            await db.refresh(task)
            if task.status not in TERMINAL_TASK:
                await self.orchestrator.cancel(db, task)
        finally:
            await lock.release()
