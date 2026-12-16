import uuid
from datetime import UTC, datetime, timedelta
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field, model_validator

from kruggar.tools.base import RiskLevel, Tool, ToolContext, ToolResult, Verification

MAX_AHEAD = timedelta(days=366 * 2)


def _user_tz(ctx: ToolContext) -> ZoneInfo:
    try:
        return ZoneInfo(ctx.settings.timezone)
    except (ZoneInfoNotFoundError, ValueError):
        return ZoneInfo("UTC")


def _when(ctx: ToolContext, args: "ReminderCreateArgs") -> datetime:
    if args.in_minutes is not None:
        return datetime.now(UTC) + timedelta(minutes=args.in_minutes)
    due = datetime.fromisoformat(args.due_at)  # validated already
    return (due if due.tzinfo else due.replace(tzinfo=_user_tz(ctx))).astimezone(UTC)


def _local(ctx: ToolContext, dt: datetime) -> str:
    return dt.astimezone(_user_tz(ctx)).strftime("%a %d %b %Y, %H:%M %Z")


class ReminderCreateArgs(BaseModel):
    text: str = Field(min_length=1, max_length=500, description="What to remind the user about, phrased for them to read.")
    due_at: str | None = Field(None, description=(
        "When, as ISO 8601, e.g. 2026-12-17T09:00. Without an offset it is read in the user's timezone. "
        "Call get_current_datetime first to resolve words like 'tomorrow'."))
    in_minutes: int | None = Field(None, ge=1, le=60 * 24 * 30, description="Alternative to due_at: minutes from now.")

    @model_validator(mode="after")
    def _one_time(self):
        if (self.due_at is None) == (self.in_minutes is None):
            raise ValueError("give exactly one of due_at or in_minutes")
        if self.due_at is not None:
            try:
                datetime.fromisoformat(self.due_at)
            except ValueError as e:
                raise ValueError(f"due_at is not ISO 8601: {self.due_at!r}") from e
        return self


class ReminderCreate(Tool):
    name = "reminder_create"
    description = "Schedule a reminder that Kruggar shows (and pushes as a notification) to the user at a given time."
    risk = RiskLevel.LOW
    Args = ReminderCreateArgs

    async def describe(self, ctx: ToolContext, args: ReminderCreateArgs) -> str:
        return f'Remind you "{args.text}" at {_local(ctx, _when(ctx, args))}'

    async def run(self, ctx: ToolContext, args: ReminderCreateArgs) -> ToolResult:
        due = _when(ctx, args)
        now = datetime.now(UTC)
        if due <= now:
            return ToolResult(False, error=f"that time ({_local(ctx, due)}) is in the past")
        if due - now > MAX_AHEAD:
            return ToolResult(False, error="reminders can be at most two years ahead")
        r = await ctx.reminders.create(ctx.db, ctx.user_id, args.text, due, task_id=ctx.task_id)
        return ToolResult(True, {"reminder_id": str(r.id), "due_at": due.isoformat(), "due_local": _local(ctx, due)})

    async def verify(self, ctx: ToolContext, args: ReminderCreateArgs, result: ToolResult) -> Verification:
        item = await ctx.reminders.get(ctx.db, ctx.user_id, uuid.UUID(result.data["reminder_id"]))
        if item is None:
            return Verification(False, "reminder row not found on read-back")
        if item.text != args.text.strip() or item.status != "scheduled":
            return Verification(False, "stored reminder does not match")
        if item.due_at.isoformat() != result.data["due_at"]:
            return Verification(False, "stored time does not match")
        return Verification(True, "reminder read back, scheduled for the requested time")


class ReminderListArgs(BaseModel):
    include_done: bool = Field(False, description="Also list delivered and cancelled reminders.")


class ReminderList(Tool):
    name = "reminder_list"
    description = "List the user's reminders (upcoming by default), with ids and times in the user's timezone."
    risk = RiskLevel.LOW
    Args = ReminderListArgs

    async def run(self, ctx: ToolContext, args: ReminderListArgs) -> ToolResult:
        items = await ctx.reminders.list(ctx.db, ctx.user_id, include_done=args.include_done, limit=50)
        return ToolResult(True, {"reminders": [
            {"id": str(i.id), "text": i.text, "due_local": _local(ctx, i.due_at), "status": i.status} for i in items]})

    async def verify(self, ctx, args, result) -> Verification:
        return Verification(True, "read-only")


class ReminderCancelArgs(BaseModel):
    reminder_id: uuid.UUID


class ReminderCancel(Tool):
    name = "reminder_cancel"
    description = "Cancel one of the user's upcoming reminders by id (find the id with reminder_list first)."
    risk = RiskLevel.LOW  # trivially reversible: the user can just ask for it again
    Args = ReminderCancelArgs

    async def describe(self, ctx: ToolContext, args: ReminderCancelArgs) -> str:
        item = await ctx.reminders.get(ctx.db, ctx.user_id, args.reminder_id)
        return f'Cancel the reminder "{item.text}"' if item else "Cancel a reminder (it no longer exists)"

    async def run(self, ctx: ToolContext, args: ReminderCancelArgs) -> ToolResult:
        if not await ctx.reminders.cancel(ctx.db, ctx.user_id, args.reminder_id):
            return ToolResult(False, error="no upcoming reminder with that id")
        return ToolResult(True, {"cancelled": str(args.reminder_id)})

    async def verify(self, ctx: ToolContext, args: ReminderCancelArgs, result: ToolResult) -> Verification:
        item = await ctx.reminders.get(ctx.db, ctx.user_id, args.reminder_id)
        if item is None or item.status != "cancelled":
            return Verification(False, "reminder is not cancelled on read-back")
        return Verification(True, "reminder read back as cancelled")
