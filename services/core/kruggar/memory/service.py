"""Encrypted long-term memory. All access is scoped by user_id."""

import re
import uuid
from dataclasses import dataclass
from datetime import datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.models import Memory, utcnow
from kruggar.security.crypto import DataCipher

MEMORY_KINDS = ("preference", "fact", "routine", "contact", "project")
_WORD = re.compile(r"[a-z0-9]+")


@dataclass
class MemoryItem:
    id: uuid.UUID
    kind: str
    content: str
    source: str
    created_at: datetime
    updated_at: datetime


def _tokens(text: str) -> set[str]:
    return {w for w in _WORD.findall(text.lower()) if len(w) > 2}


class MemoryService:
    def __init__(self, cipher: DataCipher):
        self.cipher = cipher

    def _item(self, m: Memory) -> MemoryItem:
        return MemoryItem(m.id, m.kind, self.cipher.decrypt(m.content_ciphertext), m.source, m.created_at, m.updated_at)

    async def add(self, db: AsyncSession, user_id: uuid.UUID, content: str, kind: str, source: str) -> Memory:
        if kind not in MEMORY_KINDS:
            raise ValueError(f"kind must be one of {MEMORY_KINDS}")
        m = Memory(user_id=user_id, kind=kind, content_ciphertext=self.cipher.encrypt(content.strip()), source=source)
        db.add(m)
        await db.flush()
        return m

    async def get(self, db: AsyncSession, user_id: uuid.UUID, memory_id: uuid.UUID) -> MemoryItem | None:
        m = await db.scalar(select(Memory).where(Memory.id == memory_id, Memory.user_id == user_id))
        return self._item(m) if m else None

    async def list(self, db: AsyncSession, user_id: uuid.UUID) -> list[MemoryItem]:
        rows = await db.scalars(select(Memory).where(Memory.user_id == user_id).order_by(Memory.updated_at.desc()))
        return [self._item(m) for m in rows]

    async def search(self, db: AsyncSession, user_id: uuid.UUID, query: str, limit: int = 8) -> list[MemoryItem]:
        """Keyword-overlap ranking over decrypted memories (per-user volume is small)."""
        items = await self.list(db, user_id)
        q = _tokens(query)
        if not q:
            return items[:limit]
        scored = [(len(q & _tokens(i.content + " " + i.kind)), i) for i in items]
        hits = [i for score, i in sorted(scored, key=lambda s: s[0], reverse=True) if score > 0]
        if hits:
            ids = [i.id for i in hits[:limit]]
            for m in await db.scalars(select(Memory).where(Memory.id.in_(ids), Memory.user_id == user_id)):
                m.last_used_at = utcnow()
        return hits[:limit]

    async def delete(self, db: AsyncSession, user_id: uuid.UUID, memory_id: uuid.UUID) -> bool:
        res = await db.execute(delete(Memory).where(Memory.id == memory_id, Memory.user_id == user_id))
        return res.rowcount > 0
