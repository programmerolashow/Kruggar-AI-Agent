import asyncio
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kruggar.agent.llm import LLMProvider
from kruggar.api import agent as agent_api
from kruggar.api import auth as auth_api
from kruggar.api import events as events_api
from kruggar.api import memory as memory_api
from kruggar.api import reminders as reminders_api
from kruggar.config import Settings, get_settings
from kruggar.events import MemoryEventBus, RedisEventBus
from kruggar.reminders import WebPusher, sweep_forever
from kruggar.runner import ArqRunner, InlineRunner
from kruggar.security.ratelimit import RateLimiter
from kruggar.services import build_orchestrator


async def connect_redis(app: FastAPI) -> None:
    """Switch the app to Redis events and worker dispatch (KRUGGAR_REDIS_URL set)."""
    from arq import create_pool
    from arq.connections import RedisSettings

    pool = await create_pool(RedisSettings.from_dsn(app.state.settings.redis_url))
    app.state.redis = pool
    app.state.events = RedisEventBus(pool)
    app.state.orchestrator.events = app.state.events
    app.state.runner = ArqRunner(app.state.orchestrator, pool)


def create_app(settings: Settings | None = None, llm: LLMProvider | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        sweeper = None
        if settings.redis_url:
            await connect_redis(app)  # the worker sweeps reminders
        elif settings.reminder_sweep_seconds > 0:
            sweeper = asyncio.create_task(sweep_forever(app.state.sessionmaker, app.state.reminders, app.state.events,
                                                        app.state.pusher, settings.reminder_sweep_seconds))
        yield
        if sweeper is not None:
            sweeper.cancel()
        if app.state.redis is not None:
            await app.state.redis.aclose()
        await app.state.engine.dispose()

    app = FastAPI(title="Kruggar Core", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    # Without Redis (tests, a single-process dev setup) tasks run inline and events stay in-process.
    app.state.redis = None
    app.state.events = MemoryEventBus()
    app.state.engine, app.state.sessionmaker, app.state.orchestrator = build_orchestrator(settings, app.state.events, llm)
    app.state.memory = app.state.orchestrator.memory
    app.state.registry = app.state.orchestrator.registry
    app.state.reminders = app.state.orchestrator.reminders
    app.state.pusher = WebPusher(settings.vapid_private_key, settings.vapid_public_key, settings.vapid_subject)
    app.state.runner = InlineRunner(app.state.orchestrator)
    app.state.auth_limiter = RateLimiter(max_events=10, window_seconds=60)

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                           allow_methods=["*"], allow_headers=["*"])
    app.include_router(auth_api.router)
    app.include_router(agent_api.router)
    app.include_router(memory_api.router)
    app.include_router(events_api.router)
    app.include_router(reminders_api.router)

    @app.get("/healthz")
    async def healthz():
        return {"ok": True, "mode": "worker" if app.state.redis is not None else "inline"}

    @app.get("/v1/tools")
    async def list_tools():
        return [{"name": t.name, "description": t.description, "risk": int(t.risk), "requires": list(t.requires)}
                for t in app.state.registry.all()]

    return app
