import json
from datetime import UTC, datetime, timedelta

from zoneinfo import ZoneInfo

from sqlalchemy import select

from kruggar.models import PushSubscription, Reminder
from kruggar.reminders import WebPusher, deliver_due
from kruggar.vapid import generate
from tests.conftest import call, register, say


async def _conv(client, h) -> str:
    return (await client.post("/v1/conversations", headers=h)).json()["id"]


async def _send(client, h, cid, text):
    r = await client.post(f"/v1/conversations/{cid}/messages", json={"text": text}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


def _tool_payload(llm, call_index: int) -> dict:
    msg = llm.calls[call_index]["messages"][-1]
    assert msg["role"] == "tool"
    return json.loads(msg["content"])


async def test_reminder_create_in_minutes_verifies_and_encrypts(client, app, user, llm):
    h = user["headers"]
    llm.push(call("reminder_create", {"text": "Call the bank", "in_minutes": 30}), say("Done, I'll remind you."))
    out = await _send(client, h, await _conv(client, h), "Remind me to call the bank in 30 minutes")
    assert out["task"]["status"] == "completed"
    payload = _tool_payload(llm, 1)
    assert payload["ok"] and payload["verified"]

    async with app.state.sessionmaker() as db:
        row = await db.scalar(select(Reminder))
        assert "bank" not in row.text_ciphertext and row.task_id is not None
    items = (await client.get("/v1/reminders", headers=h)).json()
    assert [i["text"] for i in items] == ["Call the bank"] and items[0]["status"] == "scheduled"
    due = datetime.fromisoformat(items[0]["due_at"])
    assert timedelta(minutes=29) < due - datetime.now(UTC) <= timedelta(minutes=30)


async def test_naive_due_at_is_read_in_user_timezone(client, user, llm):
    h = user["headers"]
    r = await client.patch("/v1/me/settings", json={"timezone": "Africa/Lagos"}, headers=h)  # UTC+1, no DST
    assert r.status_code == 200, r.text
    local = datetime.now(ZoneInfo("Africa/Lagos")).replace(tzinfo=None, microsecond=0, second=0) + timedelta(days=1)
    llm.push(call("reminder_create", {"text": "Standup", "due_at": local.isoformat()}), say("Set."))
    await _send(client, h, await _conv(client, h), "Remind me about standup tomorrow at this time")
    item = (await client.get("/v1/reminders", headers=h)).json()[0]
    due = datetime.fromisoformat(item["due_at"])
    due = due if due.tzinfo else due.replace(tzinfo=UTC)
    assert due == local.replace(tzinfo=ZoneInfo("Africa/Lagos"))


async def test_past_time_and_bad_args_are_refused(client, user, llm):
    h = user["headers"]
    past = (datetime.now(UTC) - timedelta(hours=1)).isoformat()
    llm.push(call("reminder_create", {"text": "Too late", "due_at": past}),
             call("reminder_create", {"text": "Both", "due_at": past, "in_minutes": 5}, "call_2"),
             say("That time has passed."))
    await _send(client, h, await _conv(client, h), "Remind me an hour ago")
    first, second = _tool_payload(llm, 1), _tool_payload(llm, 2)
    assert not first["ok"] and "past" in first["error"]
    assert not second["ok"]
    assert (await client.get("/v1/reminders", headers=h)).json() == []


async def test_list_and_cancel_via_tools(client, user, llm):
    h = user["headers"]
    cid = await _conv(client, h)
    llm.push(call("reminder_create", {"text": "Water plants", "in_minutes": 60}), say("Set."))
    await _send(client, h, cid, "Remind me to water the plants in an hour")
    rid = (await client.get("/v1/reminders", headers=h)).json()[0]["id"]

    llm.push(call("reminder_list", {}), call("reminder_cancel", {"reminder_id": rid}, "call_2"), say("Cancelled."))
    out = await _send(client, h, cid, "Cancel my plant reminder")
    assert out["task"]["status"] == "completed"
    listed = _tool_payload(llm, 3)
    assert [r["text"] for r in listed["data"]["reminders"]] == ["Water plants"]
    cancelled = _tool_payload(llm, 4)
    assert cancelled["ok"] and cancelled["verified"]
    assert (await client.get("/v1/reminders", headers=h)).json()[0]["status"] == "cancelled"


async def test_api_cancel_is_owner_only(client, app, user, llm):
    h = user["headers"]
    llm.push(call("reminder_create", {"text": "Mine", "in_minutes": 10}), say("Set."))
    await _send(client, h, await _conv(client, h), "remind me")
    rid = (await client.get("/v1/reminders", headers=h)).json()[0]["id"]
    other = await register(client, email="eve@example.com")
    assert (await client.delete(f"/v1/reminders/{rid}", headers=other["headers"])).status_code == 404
    assert (await client.delete(f"/v1/reminders/{rid}", headers=h)).status_code == 204
    assert (await client.delete(f"/v1/reminders/{rid}", headers=h)).status_code == 404  # already cancelled


class FakePusher(WebPusher):
    def __init__(self, statuses: dict[str, int]):
        super().__init__("priv", "pub", None)
        self.statuses, self.sent = statuses, []

    async def send(self, sub, payload):
        self.sent.append((sub.endpoint, payload))
        return self.statuses.get(sub.endpoint, 201)


async def test_sweep_delivers_once_publishes_and_pushes(client, app, user, llm):
    h = user["headers"]
    llm.push(call("reminder_create", {"text": "Stretch", "in_minutes": 5}), say("Set."))
    await _send(client, h, await _conv(client, h), "remind me to stretch in 5 minutes")
    async with app.state.sessionmaker() as db:
        uid = (await db.scalar(select(Reminder))).user_id
        db.add_all([PushSubscription(user_id=uid, endpoint="https://push.example/live", p256dh="k", auth="a"),
                    PushSubscription(user_id=uid, endpoint="https://push.example/gone", p256dh="k", auth="a")])
        await db.commit()

    events = []

    class Bus:
        async def publish(self, user_id, event):
            events.append((user_id, event))

    pusher = FakePusher({"https://push.example/gone": 410})
    sm, svc = app.state.sessionmaker, app.state.reminders
    assert await deliver_due(sm, svc, Bus(), pusher) == 0  # not due yet
    later = datetime.now(UTC) + timedelta(minutes=6)
    assert await deliver_due(sm, svc, Bus(), pusher, now=later) == 1
    assert await deliver_due(sm, svc, Bus(), pusher, now=later) == 0  # never twice

    assert [e["type"] for _, e in events] == ["reminder.due"] and events[0][1]["reminder"]["text"] == "Stretch"
    assert sorted(ep for ep, _ in pusher.sent) == ["https://push.example/gone", "https://push.example/live"]
    assert pusher.sent[0][1]["body"] == "Stretch"
    item = (await client.get("/v1/reminders", headers=h)).json()[0]
    assert item["status"] == "delivered" and item["delivered_at"]
    async with sm() as db:  # the 410 subscription was removed, the live one marked
        subs = list(await db.scalars(select(PushSubscription)))
        assert [s.endpoint for s in subs] == ["https://push.example/live"] and subs[0].last_success_at is not None


async def test_push_subscription_endpoints(client, app, user):
    h = user["headers"]
    assert (await client.get("/v1/push/public-key", headers=h)).json() == {"enabled": False, "public_key": None}
    body = {"endpoint": "https://push.example/abc", "keys": {"p256dh": "p", "auth": "a"}}
    assert (await client.post("/v1/push/subscriptions", json=body, headers=h)).status_code == 409  # not configured

    priv, pub = generate()
    app.state.pusher = WebPusher(priv, pub, "mailto:ops@example.com")
    assert (await client.get("/v1/push/public-key", headers=h)).json() == {"enabled": True, "public_key": pub}
    assert (await client.post("/v1/push/subscriptions", json=body, headers=h)).status_code == 204
    assert (await client.post("/v1/push/subscriptions", json=body, headers=h)).status_code == 204  # idempotent
    other = await register(client, email="eve@example.com")
    # same browser, new account: the row moves rather than duplicating
    assert (await client.post("/v1/push/subscriptions", json=body, headers=other["headers"])).status_code == 204
    async with app.state.sessionmaker() as db:
        assert len(list(await db.scalars(select(PushSubscription)))) == 1
    assert (await client.post("/v1/push/subscriptions/remove", json={"endpoint": body["endpoint"]},
                              headers=other["headers"])).status_code == 204
    async with app.state.sessionmaker() as db:
        assert list(await db.scalars(select(PushSubscription))) == []
    bad = {"endpoint": "http://insecure.example/x", "keys": {"p256dh": "p", "auth": "a"}}
    assert (await client.post("/v1/push/subscriptions", json=bad, headers=h)).status_code == 422


def test_generated_vapid_keys_sign():
    from py_vapid import Vapid

    priv, pub = generate()
    v = Vapid.from_string(private_key=priv)
    headers = v.sign({"sub": "mailto:ops@example.com", "aud": "https://push.example"})
    assert headers["Authorization"].startswith("vapid t=") and pub in headers["Authorization"]
