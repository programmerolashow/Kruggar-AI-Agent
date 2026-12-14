import uuid

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar import audit
from kruggar.db import get_db
from kruggar.deps import current_user
from kruggar.models import AuditEvent, User
from kruggar.schemas import AuditOut, MemoryIn, MemoryOut

router = APIRouter(prefix="/v1", tags=["memory", "audit"])


@router.get("/memories", response_model=list[MemoryOut])
async def list_memories(request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    return [MemoryOut(**vars(i)) for i in await request.app.state.memory.list(db, user.id)]


@router.post("/memories", response_model=MemoryOut, status_code=201)
async def add_memory(body: MemoryIn, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    svc = request.app.state.memory
    m = await svc.add(db, user.id, body.content, body.kind, source="user_explicit")
    audit.record(db, user_id=user.id, actor="user", action="memory.created", target_type="memory", target_id=m.id)
    await db.commit()
    return MemoryOut(**vars(await svc.get(db, user.id, m.id)))


@router.delete("/memories/{memory_id}", status_code=204)
async def delete_memory(memory_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    if not await request.app.state.memory.delete(db, user.id, memory_id):
        raise HTTPException(404, "not found")
    audit.record(db, user_id=user.id, actor="user", action="memory.deleted", target_type="memory", target_id=memory_id)
    await db.commit()


@router.get("/audit", response_model=list[AuditOut])
async def list_audit(db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    rows = await db.scalars(select(AuditEvent).where(AuditEvent.user_id == user.id).order_by(AuditEvent.created_at.desc()).limit(200))
    return list(rows)
