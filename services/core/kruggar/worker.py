"""arq worker: runs Orchestrator.drive() for queued tasks.

Run with:  python -m arq kruggar.worker.WorkerSettings   (needs KRUGGAR_REDIS_URL)

Durability: the task's state lives in Postgres and drive() resumes from it. arq re-runs a job
whose worker was stopped (on a clean shutdown at once; after a crash once the job's in-progress
marker lapses), and on startup the worker also re-queues any task left in an active status, so a
task survives both API and worker restarts. Steps that were mid-execution are failed rather than
repeated (see Orchestrator._fail_interrupted_steps).
"""

import logging
import uuid

from arq import Retry, cron
from arq.connections import RedisSettings
from arq.jobs import Job, JobStatus
from sqlalchemy import select

from kruggar.agent.orchestrator import RetryableLLMFailure
from kruggar.config import get_settings
from kruggar.events import RedisEventBus
from kruggar.models import Task, TaskStatus
from kruggar.reminders import WebPusher, deliver_due
from kruggar.runner import QUEUE_NAME, ArqRunner, TaskLock, task_job_ids
from kruggar.services import build_orchestrator

log = logging.getLogger(__name__)

MAX_TRIES = 6
RETRY_DELAYS_S = (5, 10, 20, 40, 60)
LOCK_WAIT_S = 20
JOB_TIMEOUT_S = 900
# Tasks in these statuses have work left that no one is waiting on the user for.
ACTIVE = (TaskStatus.QUEUED, TaskStatus.UNDERSTANDING, TaskStatus.PLANNING, TaskStatus.EXECUTING, TaskStatus.VERIFYING)


async def drive_task(ctx: dict, task_id: str) -> str:
    lock = TaskLock(ctx["redis"], task_id)
    if not await lock.acquire(wait_s=LOCK_WAIT_S):
        raise Retry(defer=10)  # another job is driving this task; try again after it
    try:
        async with ctx["sessionmaker"]() as db:
            task = await db.get(Task, uuid.UUID(task_id))
            if task is None:
                return "missing"
            attempt = ctx.get("job_try", 1)
            try:
                result = await ctx["orchestrator"].drive(db, task, final_attempt=attempt >= MAX_TRIES)
            except RetryableLLMFailure as e:
                delay = RETRY_DELAYS_S[min(attempt, len(RETRY_DELAYS_S)) - 1]
                await ctx["events"].publish(task.user_id, {"type": "task.retrying", "task_id": task.id,
                                                           "attempt": attempt, "delay_s": delay, "reason": str(e)[:200]})
                raise Retry(defer=delay) from e
            return str(result.task.status)
    finally:
        await lock.release()


async def deliver_reminders(ctx: dict) -> int:
    return await deliver_due(ctx["sessionmaker"], ctx["orchestrator"].reminders, ctx["events"], ctx["pusher"])


async def startup(ctx: dict) -> None:
    settings = get_settings()
    events = RedisEventBus(ctx["redis"])
    engine, sessionmaker, orchestrator = build_orchestrator(settings, events)
    ctx.update(engine=engine, sessionmaker=sessionmaker, orchestrator=orchestrator, events=events,
               pusher=WebPusher(settings.vapid_private_key, settings.vapid_public_key, settings.vapid_subject))
    await requeue_stranded(ctx["redis"], sessionmaker, orchestrator)


async def requeue_stranded(redis, sessionmaker, orchestrator) -> int:
    """Queue a drive for every active task that has no job waiting to run.

    A job still marked in progress is not trusted: after a crash arq keeps that mark until the job
    timeout lapses. The new job waits on the task lock, so if the old one is in fact alive the two
    run one after the other and the second finds nothing left to do."""
    runner = ArqRunner(orchestrator, redis)
    count = 0
    async with sessionmaker() as db:
        for task in list(await db.scalars(select(Task).where(Task.status.in_([s.value for s in ACTIVE])))):
            statuses = [await Job(j, redis, _queue_name=QUEUE_NAME).status() for j in await task_job_ids(redis, task.id)]
            if any(st in (JobStatus.queued, JobStatus.deferred) for st in statuses):
                continue
            await runner.run(db, task)
            count += 1
    if count:
        log.info("re-queued %d task(s) left active by a previous run", count)
    return count


async def shutdown(ctx: dict) -> None:
    if "engine" in ctx:  # absent if startup failed; don't hide that error behind a KeyError
        await ctx["engine"].dispose()


def _redis_settings() -> RedisSettings:
    url = get_settings().redis_url
    if not url:
        raise RuntimeError("KRUGGAR_REDIS_URL is not set; the worker needs Redis")
    return RedisSettings.from_dsn(url)


class WorkerSettings:
    functions = [drive_task]
    # Every 15s. unique=True (default) keeps two workers from running the same tick.
    cron_jobs = [cron(deliver_reminders, second={0, 15, 30, 45}, run_at_startup=True)]
    on_startup = startup
    on_shutdown = shutdown
    queue_name = QUEUE_NAME
    max_tries = MAX_TRIES
    job_timeout = JOB_TIMEOUT_S
    allow_abort_jobs = True
    keep_result = 3600
    max_jobs = 20


# arq reads redis_settings as a class attribute at import time; resolve lazily so importing this
# module (e.g. in tests) doesn't require the env.
try:
    WorkerSettings.redis_settings = _redis_settings()
except Exception:  # noqa: BLE001
    pass
