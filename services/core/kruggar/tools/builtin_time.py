from datetime import datetime
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from pydantic import BaseModel, Field

from kruggar.tools.base import RiskLevel, Tool, ToolContext, ToolResult, Verification


class CurrentDateTimeArgs(BaseModel):
    timezone: str | None = Field(None, description="IANA timezone, e.g. Africa/Lagos. Defaults to the user's timezone.")


class CurrentDateTime(Tool):
    name = "get_current_datetime"
    description = "Get the current date, time and weekday in the user's (or a given) timezone."
    risk = RiskLevel.LOW
    Args = CurrentDateTimeArgs

    async def run(self, ctx: ToolContext, args: CurrentDateTimeArgs) -> ToolResult:
        tz_name = args.timezone or ctx.settings.timezone
        try:
            tz = ZoneInfo(tz_name)
        except (ZoneInfoNotFoundError, ValueError):
            return ToolResult(False, error=f"unknown timezone {tz_name!r}")
        now = datetime.now(tz)
        return ToolResult(True, {"iso": now.isoformat(timespec="seconds"), "weekday": now.strftime("%A"), "timezone": tz_name})

    async def verify(self, ctx, args, result) -> Verification:
        return Verification(True, "read-only")
