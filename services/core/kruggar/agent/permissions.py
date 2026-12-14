"""Grant checks. Phase 1 has no connected accounts or devices, so any tool that requires a
grant is reported missing. Phase 2/3 back this with connected_accounts / permission_grants."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.tools.base import Tool


class PermissionChecker:
    async def missing(self, db: AsyncSession, user_id: uuid.UUID, tool: Tool) -> list[str]:
        granted: set[str] = set()
        return [r for r in tool.requires if r not in granted]
