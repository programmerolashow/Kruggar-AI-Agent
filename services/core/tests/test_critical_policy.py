"""Category-3 tools always require confirmation + step-up, even if listed as auto-approved."""

from pydantic import BaseModel

from kruggar.tools.base import RiskLevel, Tool, ToolResult, Verification
from tests.conftest import call, say

RAN: list[str] = []


class _Args(BaseModel):
    note: str


class FakeCritical(Tool):
    name = "test_critical_action"
    description = "test-only critical action"
    risk = RiskLevel.CRITICAL
    Args = _Args

    async def run(self, ctx, args):
        RAN.append(args.note)
        return ToolResult(True, {"note": args.note})

    async def verify(self, ctx, args, result):
        return Verification(args.note in RAN, "checked in-memory log")


class NeedsGrant(FakeCritical):
    name = "test_needs_grant"
    risk = RiskLevel.LOW
    requires = ("google.calendar.write",)


async def test_critical_requires_step_up(app, client, user, llm):
    app.state.registry.register(FakeCritical())
    h = user["headers"]
    cid = (await client.post("/v1/conversations", headers=h)).json()["id"]
    llm.push(call("test_critical_action", {"note": "n1"}))
    out = (await client.post(f"/v1/conversations/{cid}/messages", json={"text": "do it"}, headers=h)).json()
    conf = out["pending_confirmations"][0]
    assert conf["requires_step_up"] is True
    r = await client.post(f"/v1/confirmations/{conf['id']}/decision", json={"approve": True}, headers=h)
    assert r.status_code == 403 and RAN == []
    tok = (await client.post("/v1/auth/step-up", json={"password": "correct horse battery"}, headers=h)).json()["step_up_token"]
    llm.push(say("Done."))
    r = await client.post(f"/v1/confirmations/{conf['id']}/decision", json={"approve": True, "step_up_token": tok}, headers=h)
    assert r.status_code == 200 and r.json()["task"]["status"] == "completed" and RAN == ["n1"]
    # cannot be auto-approved
    assert (await client.patch("/v1/me/settings", json={"auto_approved_tools": ["test_critical_action"]}, headers=h)).status_code == 422


async def test_missing_grant_blocks(app, client, user, llm):
    app.state.registry.register(NeedsGrant())
    h = user["headers"]
    cid = (await client.post("/v1/conversations", headers=h)).json()["id"]
    llm.push(call("test_needs_grant", {"note": "n2"}), say("Please connect Google Calendar first."))
    out = (await client.post(f"/v1/conversations/{cid}/messages", json={"text": "book it"}, headers=h)).json()
    assert out["task"]["status"] == "awaiting_permission"
    assert "n2" not in RAN
    task = (await client.get(f"/v1/tasks/{out['task']['id']}", headers=h)).json()
    assert task["steps"][0]["status"] == "blocked" and "google.calendar.write" in task["steps"][0]["error"]
