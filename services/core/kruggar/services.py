"""Builds the shared object graph (DB, memory, tools, orchestrator) for the API and the worker."""

from sqlalchemy.ext.asyncio import AsyncEngine, async_sessionmaker

from kruggar.agent.gemini_provider import GeminiProvider, UnconfiguredProvider
from kruggar.agent.llm import LLMProvider
from kruggar.agent.orchestrator import Orchestrator
from kruggar.agent.permissions import PermissionChecker
from kruggar.config import Settings
from kruggar.db import make_engine, make_sessionmaker
from kruggar.events import EventBus
from kruggar.memory.service import MemoryService
from kruggar.security.crypto import DataCipher
from kruggar.tools.registry import default_registry


def build_orchestrator(
    settings: Settings, events: EventBus, llm: LLMProvider | None = None
) -> tuple[AsyncEngine, async_sessionmaker, Orchestrator]:
    engine = make_engine(settings.database_url)
    sessionmaker = make_sessionmaker(engine)
    if llm is None:
        llm = GeminiProvider(settings.gemini_api_key) if settings.gemini_api_key else UnconfiguredProvider()
    memory = MemoryService(DataCipher(settings.data_encryption_keys))
    orchestrator = Orchestrator(llm, default_registry(), memory, PermissionChecker(), events)
    return engine, sessionmaker, orchestrator
