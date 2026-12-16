import uuid
from typing import Literal

from pydantic import BaseModel, Field

from kruggar.tools.base import RiskLevel, Tool, ToolContext, ToolResult, Verification

Kind = Literal["preference", "fact", "routine", "contact", "project"]


class MemorySaveArgs(BaseModel):
    content: str = Field(min_length=1, max_length=2000, description="The fact to remember, phrased as a standalone statement.")
    kind: Kind = "fact"


class MemorySave(Tool):
    name = "memory_save"
    description = (
        "Save a long-term memory about the user. Only use when the user explicitly asks you to remember "
        "something or has approved saving it."
    )
    risk = RiskLevel.LOW
    Args = MemorySaveArgs

    async def describe(self, ctx: ToolContext, args: MemorySaveArgs) -> str:
        return f"Remember ({args.kind}): {args.content}"

    async def run(self, ctx: ToolContext, args: MemorySaveArgs) -> ToolResult:
        if not ctx.settings.memory_enabled:
            return ToolResult(False, error="memory is disabled in the user's settings")
        m = await ctx.memory.add(ctx.db, ctx.user_id, args.content, args.kind, source="assistant_saved")
        return ToolResult(True, {"memory_id": str(m.id)})

    async def verify(self, ctx: ToolContext, args: MemorySaveArgs, result: ToolResult) -> Verification:
        item = await ctx.memory.get(ctx.db, ctx.user_id, uuid.UUID(result.data["memory_id"]))
        if item is None:
            return Verification(False, "memory row not found on read-back")
        if item.content != args.content.strip():
            return Verification(False, "stored content does not match")
        return Verification(True, "memory read back and decrypted successfully")


class MemorySearchArgs(BaseModel):
    query: str = Field("", max_length=500, description="Keywords. Empty returns the most recent memories.")


class MemorySearch(Tool):
    name = "memory_search"
    description = "Search the user's saved long-term memories (preferences, routines, contacts, projects)."
    risk = RiskLevel.LOW
    Args = MemorySearchArgs

    async def run(self, ctx: ToolContext, args: MemorySearchArgs) -> ToolResult:
        items = await ctx.memory.search(ctx.db, ctx.user_id, args.query, limit=10)
        return ToolResult(True, {"memories": [{"id": str(i.id), "kind": i.kind, "content": i.content} for i in items]})

    async def verify(self, ctx, args, result) -> Verification:
        return Verification(True, "read-only")


class MemoryForgetArgs(BaseModel):
    memory_id: uuid.UUID


class MemoryForget(Tool):
    name = "memory_forget"
    description = "Permanently delete one of the user's saved memories by id (find the id with memory_search first)."
    risk = RiskLevel.SENSITIVE
    Args = MemoryForgetArgs

    async def describe(self, ctx: ToolContext, args: MemoryForgetArgs) -> str:
        item = await ctx.memory.get(ctx.db, ctx.user_id, args.memory_id)
        if item is None:
            return "Forget a saved memory (it no longer exists)"
        return f'Forget this memory: "{item.content}"'

    async def run(self, ctx: ToolContext, args: MemoryForgetArgs) -> ToolResult:
        if not await ctx.memory.delete(ctx.db, ctx.user_id, args.memory_id):
            return ToolResult(False, error="memory not found")
        return ToolResult(True, {"deleted": str(args.memory_id)})

    async def verify(self, ctx: ToolContext, args: MemoryForgetArgs, result: ToolResult) -> Verification:
        if await ctx.memory.get(ctx.db, ctx.user_id, args.memory_id) is not None:
            return Verification(False, "memory still present after delete")
        return Verification(True, "memory no longer exists")
