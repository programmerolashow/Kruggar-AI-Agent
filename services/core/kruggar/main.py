from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from kruggar.agent.llm import LLMProvider
from kruggar.agent.gemini_provider import GeminiProvider, UnconfiguredProvider
from kruggar.agent.orchestrator import Orchestrator
from kruggar.agent.permissions import PermissionChecker
from kruggar.api import agent as agent_api
from kruggar.api import auth as auth_api
from kruggar.api import memory as memory_api
from kruggar.config import Settings, get_settings
from kruggar.db import make_engine, make_sessionmaker
from kruggar.memory.service import MemoryService
from kruggar.security.crypto import DataCipher
from kruggar.security.ratelimit import RateLimiter
from kruggar.tools.registry import default_registry


def create_app(settings: Settings | None = None, llm: LLMProvider | None = None) -> FastAPI:
    settings = settings or get_settings()

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        yield
        await app.state.engine.dispose()

    app = FastAPI(title="Kruggar Core", version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.state.engine = make_engine(settings.database_url)
    app.state.sessionmaker = make_sessionmaker(app.state.engine)
    app.state.memory = MemoryService(DataCipher(settings.data_encryption_keys))
    app.state.registry = default_registry()
    app.state.auth_limiter = RateLimiter(max_events=10, window_seconds=60)
    if llm is None:
        llm = GeminiProvider(settings.gemini_api_key) if settings.gemini_api_key else UnconfiguredProvider()
    app.state.orchestrator = Orchestrator(llm, app.state.registry, app.state.memory, PermissionChecker())

    if settings.cors_origins:
        app.add_middleware(CORSMiddleware, allow_origins=settings.cors_origins, allow_credentials=True,
                           allow_methods=["*"], allow_headers=["*"])
    app.include_router(auth_api.router)
    app.include_router(agent_api.router)
    app.include_router(memory_api.router)

    @app.get("/healthz")
    async def healthz():
        return {"ok": True}

    @app.get("/v1/tools")
    async def list_tools():
        return [{"name": t.name, "description": t.description, "risk": int(t.risk), "requires": list(t.requires)}
                for t in app.state.registry.all()]

    return app
