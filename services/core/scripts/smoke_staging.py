import asyncio, json, time
from alembic.autogenerate import compare_metadata
from alembic.migration import MigrationContext
from httpx import ASGITransport, AsyncClient
from kruggar.config import get_settings
from kruggar.main import create_app
from kruggar.models import Base

async def main():
    app = create_app(get_settings())
    async with app.state.engine.connect() as c:
        diff = await c.run_sync(lambda sc: compare_metadata(
            MigrationContext.configure(sc, opts={"compare_type": True, "include_schemas": False,
                "include_name": lambda n, t, p: not (t == "table" and n not in Base.metadata.tables)}), Base.metadata))
        print("schema diff vs models:", diff or "none")
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://smoke", timeout=180) as c:
        email = f"smoke+{int(time.time())}@example.com"
        r = await c.post("/v1/auth/register", json={"email": email, "password": "smoke-test-password-1"})
        print("register:", r.status_code); h = {"Authorization": f"Bearer {r.json()['access_token']}"}
        cid = (await c.post("/v1/conversations", headers=h)).json()["id"]
        async def say(t):
            r = await c.post(f"/v1/conversations/{cid}/messages", json={"text": t}, headers=h)
            d = r.json(); print(f"\n> {t}\n  http={r.status_code} task={d['task']['status']}\n  reply={d['reply']!r}")
            return d
        await say("Hey Kruggar, are you there?")
        d = await say("Remember that my usual team meeting is Mondays at 10am.")
        steps = (await c.get(f"/v1/tasks/{d['task']['id']}", headers=h)).json()["steps"]
        print("  steps:", [(s["tool_name"], s["status"], s["verified"]) for s in steps])
        mems = (await c.get("/v1/memories", headers=h)).json()
        print("  memories:", [m["content"] for m in mems])
        d = await say("Actually, forget that memory about my team meeting.")
        steps = (await c.get(f"/v1/tasks/{d['task']['id']}", headers=h)).json()["steps"]
        print("  steps:", [(s["tool_name"], s["status"]) for s in steps])
        if d["pending_confirmations"]:
            conf = d["pending_confirmations"][0]; print("  confirmation card:", conf["summary"])
            r = await c.post(f"/v1/confirmations/{conf['id']}/decision", json={"approve": True}, headers=h)
            d = r.json(); print(f"  approve -> http={r.status_code} task={d['task']['status']} reply={d['reply']!r}")
            print("  memories after:", [m["content"] for m in (await c.get("/v1/memories", headers=h)).json()])
        print("\naudit:", sorted({e["action"] for e in (await c.get("/v1/audit", headers=h)).json()}))
    await app.state.engine.dispose()
asyncio.run(main())
