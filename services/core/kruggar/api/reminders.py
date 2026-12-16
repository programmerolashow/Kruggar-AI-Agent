import uuid
from datetime import datetime

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from kruggar import audit
from kruggar.db import get_db
from kruggar.deps import current_user
from kruggar.models import PushSubscription, User

router = APIRouter(prefix="/v1", tags=["reminders", "push"])


class ReminderOut(BaseModel):
    id: uuid.UUID
    text: str
    due_at: datetime
    status: str
    task_id: uuid.UUID | None
    delivered_at: datetime | None
    created_at: datetime


class PushKeys(BaseModel):
    p256dh: str = Field(min_length=1, max_length=200)
    auth: str = Field(min_length=1, max_length=100)


class PushSubscriptionIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2000, pattern=r"^https://")
    keys: PushKeys


class PushUnsubscribeIn(BaseModel):
    endpoint: str = Field(min_length=1, max_length=2000)


@router.get("/reminders", response_model=list[ReminderOut])
async def list_reminders(request: Request, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    return [ReminderOut(**vars(i)) for i in await request.app.state.reminders.list(db, user.id)]


@router.delete("/reminders/{reminder_id}", status_code=204)
async def cancel_reminder(reminder_id: uuid.UUID, request: Request, db: AsyncSession = Depends(get_db),
                          user: User = Depends(current_user)):
    if not await request.app.state.reminders.cancel(db, user.id, reminder_id):
        raise HTTPException(404, "no upcoming reminder with that id")
    audit.record(db, user_id=user.id, actor="user", action="reminder.cancelled", target_type="reminder", target_id=reminder_id)
    await db.commit()


@router.get("/push/public-key")
async def push_public_key(request: Request, user: User = Depends(current_user)):
    pusher = request.app.state.pusher
    return {"enabled": pusher.enabled, "public_key": pusher.public_key if pusher.enabled else None}


@router.post("/push/subscriptions", status_code=204)
async def subscribe(body: PushSubscriptionIn, request: Request, db: AsyncSession = Depends(get_db),
                    user: User = Depends(current_user)):
    if not request.app.state.pusher.enabled:
        raise HTTPException(409, "push notifications are not configured on this server")
    sub = await db.scalar(select(PushSubscription).where(PushSubscription.endpoint == body.endpoint))
    if sub is None:
        sub = PushSubscription(user_id=user.id, endpoint=body.endpoint, p256dh=body.keys.p256dh, auth=body.keys.auth)
        db.add(sub)
    else:  # same browser: keep one row, owned by whoever signed in last
        sub.user_id, sub.p256dh, sub.auth = user.id, body.keys.p256dh, body.keys.auth
    sub.user_agent = (request.headers.get("user-agent") or "")[:300] or None
    audit.record(db, user_id=user.id, actor="user", action="push.subscribed", target_type="push_subscription")
    await db.commit()


@router.post("/push/subscriptions/remove", status_code=204)
async def unsubscribe(body: PushUnsubscribeIn, db: AsyncSession = Depends(get_db), user: User = Depends(current_user)):
    await db.execute(delete(PushSubscription).where(PushSubscription.endpoint == body.endpoint,
                                                    PushSubscription.user_id == user.id))
    await db.commit()
