from tests.conftest import register


async def test_register_login_me(client):
    t = await register(client, "Bob@Example.com")
    me = await client.get("/v1/me", headers=t["headers"])
    assert me.status_code == 200 and me.json()["email"] == "bob@example.com"
    assert (await client.post("/v1/auth/login", json={"email": "bob@example.com", "password": "correct horse battery"})).status_code == 200
    assert (await client.post("/v1/auth/login", json={"email": "bob@example.com", "password": "wrong password!"})).status_code == 401
    assert (await client.post("/v1/auth/login", json={"email": "nobody@example.com", "password": "whatever123"})).status_code == 401


async def test_duplicate_and_weak_password(client):
    await register(client)
    assert (await client.post("/v1/auth/register", json={"email": "ada@example.com", "password": "another long one"})).status_code == 409
    assert (await client.post("/v1/auth/register", json={"email": "x@example.com", "password": "short"})).status_code == 422


async def test_unauthenticated_and_bad_token(client):
    assert (await client.get("/v1/me")).status_code == 401
    assert (await client.get("/v1/me", headers={"Authorization": "Bearer nope"})).status_code == 401


async def test_refresh_rotation_and_reuse_detection(client):
    t = await register(client)
    r1 = await client.post("/v1/auth/refresh", json={"refresh_token": t["refresh_token"]})
    assert r1.status_code == 200
    new = r1.json()
    # old token reused -> rejected, and all sessions revoked (including the new one)
    assert (await client.post("/v1/auth/refresh", json={"refresh_token": t["refresh_token"]})).status_code == 401
    assert (await client.post("/v1/auth/refresh", json={"refresh_token": new["refresh_token"]})).status_code == 401
    assert (await client.get("/v1/me", headers={"Authorization": f"Bearer {new['access_token']}"})).status_code == 401


async def test_logout_revokes_session(client, user):
    assert (await client.post("/v1/auth/logout", json={"refresh_token": user["refresh_token"]}, headers=user["headers"])).status_code == 204
    assert (await client.get("/v1/me", headers=user["headers"])).status_code == 401


async def test_step_up(client, user):
    assert (await client.post("/v1/auth/step-up", json={"password": "bad"}, headers=user["headers"])).status_code == 401
    r = await client.post("/v1/auth/step-up", json={"password": "correct horse battery"}, headers=user["headers"])
    assert r.status_code == 200 and r.json()["step_up_token"]


async def test_settings_validation(client, user):
    h = user["headers"]
    assert (await client.patch("/v1/me/settings", json={"timezone": "Mars/Base"}, headers=h)).status_code == 422
    assert (await client.patch("/v1/me/settings", json={"auto_approved_tools": ["memory_save"]}, headers=h)).status_code == 422
    r = await client.patch("/v1/me/settings", json={"timezone": "Africa/Lagos", "auto_approved_tools": ["memory_forget"]}, headers=h)
    assert r.status_code == 200 and r.json()["timezone"] == "Africa/Lagos"


async def test_login_rate_limited(client):
    await register(client)
    codes = [(await client.post("/v1/auth/login", json={"email": "ada@example.com", "password": "nope nope"})).status_code for _ in range(12)]
    assert codes[-1] == 429


async def test_new_user_gets_default_model(client, user):
    from kruggar.models import DEFAULT_LLM_MODEL

    s = (await client.get("/v1/me/settings", headers=user["headers"])).json()
    assert s["llm_model"] == DEFAULT_LLM_MODEL == "gemini-4-hydrogen"
