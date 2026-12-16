"""Reminders: stored encrypted, delivered by a sweep over due rows.

Delivery is at-least-once: a reminder is marked delivered and committed first, then announced
(a `reminder.due` event to open Control Center tabs, and Web Push to subscribed browsers). If the
process dies between the commit and the announcement the reminder is not re-sent; the Reminders
page still shows it as delivered. The sweep claims rows with FOR UPDATE SKIP LOCKED on Postgres,
so several sweepers (API inline loop, workers) never deliver the same reminder twice.
"""

import asyncio
import json
import logging
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime

from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from kruggar import audit
from kruggar.events import EventBus
from kruggar.models import PushSubscription, Reminder, ReminderStatus
from kruggar.security.crypto import DataCipher

log = logging.getLogger(__name__)

SWEEP_BATCH = 100


def aware(dt: datetime) -> datetime:
    """SQLite hands back naive datetimes; every stored time is UTC."""
    return dt if dt.tzinfo else dt.replace(tzinfo=UTC)


@dataclass
class ReminderItem:
    id: uuid.UUID
    text: str
    due_at: datetime
    status: str
    task_id: uuid.UUID | None
    delivered_at: datetime | None
    created_at: datetime


class ReminderService:
    def __init__(self, cipher: DataCipher):
        self.cipher = cipher

    def item(self, r: Reminder) -> ReminderItem:
        return ReminderItem(r.id, self.cipher.decrypt(r.text_ciphertext), aware(r.due_at), r.status, r.task_id,
                            aware(r.delivered_at) if r.delivered_at else None, aware(r.created_at))

    async def create(self, db: AsyncSession, user_id: uuid.UUID, text: str, due_at: datetime,
                     task_id: uuid.UUID | None = None) -> Reminder:
        r = Reminder(user_id=user_id, text_ciphertext=self.cipher.encrypt(text.strip()),
                     due_at=due_at.astimezone(UTC), task_id=task_id)
        db.add(r)
        await db.flush()
        return r

    async def _row(self, db: AsyncSession, user_id: uuid.UUID, reminder_id: uuid.UUID) -> Reminder | None:
        return await db.scalar(select(Reminder).where(Reminder.id == reminder_id, Reminder.user_id == user_id))

    async def get(self, db: AsyncSession, user_id: uuid.UUID, reminder_id: uuid.UUID) -> ReminderItem | None:
        r = await self._row(db, user_id, reminder_id)
        return self.item(r) if r else None

    async def list(self, db: AsyncSession, user_id: uuid.UUID, *, include_done: bool = True,
                   limit: int = 200) -> list[ReminderItem]:
        q = select(Reminder).where(Reminder.user_id == user_id)
        if not include_done:
            q = q.where(Reminder.status == ReminderStatus.SCHEDULED)
        q = q.order_by(Reminder.due_at).limit(limit)
        return [self.item(r) for r in await db.scalars(q)]

    async def cancel(self, db: AsyncSession, user_id: uuid.UUID, reminder_id: uuid.UUID) -> bool:
        """Cancel a scheduled reminder. False if it doesn't exist or is no longer scheduled."""
        r = await self._row(db, user_id, reminder_id)
        if r is None or r.status != ReminderStatus.SCHEDULED:
            return False
        r.status = ReminderStatus.CANCELLED
        r.updated_at = datetime.now(UTC)
        await db.flush()
        return True


class WebPusher:
    """Sends Web Push messages (VAPID). Disabled when the keys aren't configured."""

    def __init__(self, private_key: str | None, public_key: str | None, subject: str | None):
        self.private_key, self.public_key = private_key, public_key
        self.subject = subject or "mailto:admin@localhost"

    @property
    def enabled(self) -> bool:
        return bool(self.private_key and self.public_key)

    def _send_sync(self, sub: PushSubscription, payload: dict) -> int:
        from pywebpush import WebPushException, webpush

        try:
            resp = webpush({"endpoint": sub.endpoint, "keys": {"p256dh": sub.p256dh, "auth": sub.auth}},
                           data=json.dumps(payload), vapid_private_key=self.private_key,
                           vapid_claims={"sub": self.subject}, ttl=3600, timeout=10)
            return resp.status_code
        except WebPushException as e:
            return e.response.status_code if e.response is not None else 0

    async def send(self, sub: PushSubscription, payload: dict) -> int:
        """HTTP status from the push service (0 when it couldn't be reached)."""
        try:
            return await asyncio.to_thread(self._send_sync, sub, payload)
        except Exception:  # noqa: BLE001 - a push failure must never break the sweep
            log.exception("web push failed")
            return 0


async def deliver_due(sessionmaker: async_sessionmaker, service: ReminderService, events: EventBus,
                      pusher: WebPusher | None, now: datetime | None = None) -> int:
    """Deliver every scheduled reminder whose time has come. Returns how many were delivered."""
    now = now or datetime.now(UTC)
    async with sessionmaker() as db:
        rows = list(await db.scalars(
            select(Reminder)
            .where(Reminder.status == ReminderStatus.SCHEDULED, Reminder.due_at <= now)
            .order_by(Reminder.due_at).limit(SWEEP_BATCH)
            .with_for_update(skip_locked=True)
        ))
        if not rows:
            return 0
        due = []
        for r in rows:
            r.status, r.delivered_at, r.updated_at = ReminderStatus.DELIVERED, now, now
            audit.record(db, user_id=r.user_id, actor="system", action="reminder.delivered",
                         target_type="reminder", target_id=r.id)
            due.append((r.user_id, service.item(r)))
        await db.commit()

        for user_id, item in due:
            await events.publish(user_id, {"type": "reminder.due", "reminder": {
                "id": str(item.id), "text": item.text, "due_at": item.due_at.isoformat(), "task_id": str(item.task_id) if item.task_id else None}})
        if pusher is not None and pusher.enabled:
            await _push(db, pusher, due, now)
    return len(due)


async def _push(db: AsyncSession, pusher: WebPusher, due: list[tuple[uuid.UUID, ReminderItem]], now: datetime) -> None:
    users = {u for u, _ in due}
    subs = list(await db.scalars(select(PushSubscription).where(PushSubscription.user_id.in_(users))))
    gone: list[uuid.UUID] = []
    for user_id, item in due:
        for sub in (s for s in subs if s.user_id == user_id and s.id not in gone):
            status = await pusher.send(sub, {"title": "Reminder", "body": item.text, "tag": f"reminder-{item.id}",
                                             "url": "/reminders"})
            if status in (404, 410):  # the browser dropped this subscription
                gone.append(sub.id)
            elif 200 <= status < 300:
                sub.last_success_at = now
    if gone:
        await db.execute(delete(PushSubscription).where(PushSubscription.id.in_(gone)))
    await db.commit()


async def sweep_forever(sessionmaker, service, events, pusher, interval_s: float) -> None:
    """Inline mode (no worker): the API process runs the sweep itself."""
    while True:
        try:
            await deliver_due(sessionmaker, service, events, pusher)
        except Exception:  # noqa: BLE001
            log.exception("reminder sweep failed")
        await asyncio.sleep(interval_s)
