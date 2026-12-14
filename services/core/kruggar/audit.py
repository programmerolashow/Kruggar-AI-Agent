import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from kruggar.models import AuditEvent


def record(
    db: AsyncSession,
    *,
    user_id: uuid.UUID | None,
    actor: str,
    action: str,
    target_type: str | None = None,
    target_id: object | None = None,
    detail: dict | None = None,
    ip: str | None = None,
) -> None:
    """Adds an audit row to the current transaction (committed with the action it describes)."""
    db.add(
        AuditEvent(
            user_id=user_id,
            actor=actor,
            action=action,
            target_type=target_type,
            target_id=str(target_id) if target_id is not None else None,
            detail=detail or {},
            ip=ip,
        )
    )
