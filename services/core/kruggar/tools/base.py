"""Tool contract. Every tool declares risk, required grants, and an independent verify()."""

import uuid
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from enum import IntEnum
from typing import Any, ClassVar

from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.memory.service import MemoryService
from kruggar.models import UserSettings
from kruggar.reminders import ReminderService


class RiskLevel(IntEnum):
    LOW = 1  # read-only / trivially reversible: runs once granted
    SENSITIVE = 2  # send/share/delete/change: confirmation unless user auto-approved the tool
    CRITICAL = 3  # money, credentials, destructive: confirmation + step-up, never auto-approved


@dataclass
class ToolContext:
    db: AsyncSession
    user_id: uuid.UUID
    settings: UserSettings
    memory: MemoryService
    reminders: ReminderService
    task_id: uuid.UUID | None = None


@dataclass
class ToolResult:
    ok: bool
    data: dict[str, Any] = field(default_factory=dict)
    error: str | None = None


@dataclass
class Verification:
    verified: bool
    detail: str


class Tool(ABC):
    name: ClassVar[str]
    description: ClassVar[str]
    risk: ClassVar[RiskLevel]
    Args: ClassVar[type[BaseModel]]
    # Capability/grant keys, e.g. "google.calendar.write" or "device.desktop.app.launch".
    requires: ClassVar[tuple[str, ...]] = ()

    async def describe(self, ctx: ToolContext, args: BaseModel) -> str:
        """One plain sentence shown on confirmation cards. Override it in any tool that can need confirmation."""
        return f"Run {self.name.replace('_', ' ')}"

    @abstractmethod
    async def run(self, ctx: ToolContext, args: BaseModel) -> ToolResult: ...

    @abstractmethod
    async def verify(self, ctx: ToolContext, args: BaseModel, result: ToolResult) -> Verification:
        """Independently confirm the effect happened (read-back). Read-only tools may return verified."""

    def schema(self) -> dict:
        params = self.Args.model_json_schema()
        params.pop("title", None)
        return {"type": "function", "function": {"name": self.name, "description": self.description, "parameters": params}}
