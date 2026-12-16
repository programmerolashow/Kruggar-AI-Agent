import json

from sqlalchemy import select

from kruggar.models import Memory
from tests.conftest import call, register, say


async def _conv(client, h) -> str:
    r = await client.post("/v1/conversations", headers=h)
    assert r.status_code == 201
    return r.json()["id"]


async def _send(client, h, cid, text):
    r = await client.post(f"/v1/conversations/{cid}/messages", json={"text": text}, headers=h)
    assert r.status_code == 200, r.text
    return r.json()


async def test_plain_reply(client, user, llm):
    llm.push(say("I'm here. What can I help you with?"))
    cid = await _conv(client, user["headers"])
    out = await _send(client, user["headers"], cid, "Hey Kruggar, are you there?")
    assert out["reply"] == "I'm here. What can I help you with?"
    assert out["task"]["status"] == "completed"
    sent = llm.calls[0]["messages"]
    assert sent[0]["role"] == "system" and "Kruggar" in sent[0]["content"]
    assert sent[-1] == {"role": "user", "content": "Hey Kruggar, are you there?"}
    assert {t["function"]["name"] for t in llm.calls[0]["tools"]} >= {"memory_save", "get_current_datetime"}


async def test_memory_save_executes_verifies_and_encrypts(client, app, user, llm):
    llm.push(call("memory_save", {"content": "Usual Monday team meeting is 10:00 with Dev team", "kind": "routine"}),
             say("Got it, I'll remember that."))
    cid = await _conv(client, user["headers"])
    out = await _send(client, user["headers"], cid, "Remember my usual Monday meeting is 10am with the Dev team")
    assert out["task"]["status"] == "completed"
    # tool result fed back to the model carries verified=true
    tool_msg = llm.calls[1]["messages"][-1]
    payload = json.loads(tool_msg["content"])
    assert tool_msg["role"] == "tool" and payload["ok"] and payload["verified"]
    # task detail shows a verified succeeded step
    task = (await client.get(f"/v1/tasks/{out['task']['id']}", headers=user["headers"])).json()
    assert [s["status"] for s in task["steps"]] == ["succeeded"] and task["steps"][0]["verified"] is True
    # stored encrypted, readable via API
    async with app.state.sessionmaker() as db:
        row = await db.scalar(select(Memory))
        assert "Monday" not in row.content_ciphertext
    mems = (await client.get("/v1/memories", headers=user["headers"])).json()
    assert mems[0]["content"].startswith("Usual Monday")
    # next turn: relevant memory is injected into the system prompt
    llm.push(say("Scheduling your usual meeting."))
    await _send(client, user["headers"], cid, "Schedule my usual Monday team meeting")
    assert "Usual Monday team meeting" in llm.calls[2]["messages"][0]["content"]


async def test_sensitive_tool_pauses_then_approve(client, user, llm):
    h = user["headers"]
    mem = (await client.post("/v1/memories", json={"content": "Favourite colour is green", "kind": "preference"}, headers=h)).json()
    llm.push(call("memory_forget", {"memory_id": mem["id"]}))
    cid = await _conv(client, h)
    out = await _send(client, h, cid, "Forget my favourite colour")
    assert out["task"]["status"] == "awaiting_confirmation" and out["reply"] is None
    conf = out["pending_confirmations"][0]
    assert conf["requires_step_up"] is False
    assert conf["summary"] == 'Forget this memory: "Favourite colour is green"'
    # nothing deleted yet
    assert len((await client.get("/v1/memories", headers=h)).json()) == 1
    llm.push(say("Done, I've forgotten it."))
    r = await client.post(f"/v1/confirmations/{conf['id']}/decision", json={"approve": True}, headers=h)
    assert r.status_code == 200, r.text
    assert r.json()["task"]["status"] == "completed"
    assert (await client.get("/v1/memories", headers=h)).json() == []
    # double decision rejected
    assert (await client.post(f"/v1/confirmations/{conf['id']}/decision", json={"approve": True}, headers=h)).status_code == 409


async def test_sensitive_tool_declined(client, user, llm):
    h = user["headers"]
    mem = (await client.post("/v1/memories", json={"content": "Likes jollof", "kind": "preference"}, headers=h)).json()
    llm.push(call("memory_forget", {"memory_id": mem["id"]}))
    cid = await _conv(client, h)
    out = await _send(client, h, cid, "Forget that I like jollof")
    llm.push(say("Okay, I kept it."))
    r = await client.post(f"/v1/confirmations/{out['pending_confirmations'][0]['id']}/decision", json={"approve": False}, headers=h)
    assert r.json()["task"]["status"] == "cancelled"
    declined = json.loads(llm.calls[-1]["messages"][-1]["content"])
    assert declined["status"] == "declined" and not declined["ok"]
    assert len((await client.get("/v1/memories", headers=h)).json()) == 1


async def test_auto_approved_tool_skips_confirmation(client, user, llm):
    h = user["headers"]
    await client.patch("/v1/me/settings", json={"auto_approved_tools": ["memory_forget"]}, headers=h)
    mem = (await client.post("/v1/memories", json={"content": "temp", "kind": "fact"}, headers=h)).json()
    llm.push(call("memory_forget", {"memory_id": mem["id"]}), say("Forgotten."))
    out = await _send(client, h, await _conv(client, h), "forget temp")
    assert out["task"]["status"] == "completed"


async def test_new_message_supersedes_pending_confirmation(client, user, llm):
    h = user["headers"]
    mem = (await client.post("/v1/memories", json={"content": "x fact", "kind": "fact"}, headers=h)).json()
    llm.push(call("memory_forget", {"memory_id": mem["id"]}))
    cid = await _conv(client, h)
    first = await _send(client, h, cid, "forget x")
    llm.push(say("Sure, what's up?"))
    await _send(client, h, cid, "actually never mind")
    # history sent to the model is well-formed: the dangling tool call got a cancelled result
    msgs = llm.calls[-1]["messages"]
    cancelled = [m for m in msgs if m["role"] == "tool"]
    assert json.loads(cancelled[0]["content"])["status"] == "cancelled"
    old = (await client.get(f"/v1/tasks/{first['task']['id']}", headers=h)).json()
    assert old["status"] == "cancelled"
    conf_id = first["pending_confirmations"][0]["id"]
    assert (await client.post(f"/v1/confirmations/{conf_id}/decision", json={"approve": True}, headers=h)).status_code == 409


async def test_unknown_tool_and_bad_args_fail_honestly(client, user, llm):
    h = user["headers"]
    llm.push(call("unlock_phone", {}), say("I can't do that."))
    out = await _send(client, h, await _conv(client, h), "unlock my phone")
    assert out["task"]["status"] == "failed"
    llm.push(call("memory_save", None), say("Sorry, that failed."))
    out = await _send(client, h, await _conv(client, h), "remember something")
    detail = (await client.get(f"/v1/tasks/{out['task']['id']}", headers=h)).json()
    assert detail["steps"][0]["status"] == "failed" and "invalid arguments" in detail["steps"][0]["error"]


async def test_llm_failure_marks_task_failed(app, client, user):
    from kruggar.agent.llm import LLMError

    async def boom(**_):
        raise LLMError("down")

    app.state.orchestrator.llm.complete = boom
    out = await _send(client, user["headers"], await _conv(client, user["headers"]), "hi")
    assert out["task"]["status"] == "failed" and "nothing was done" in out["reply"]


async def test_turn_limit(client, user, llm):
    llm.push(*[call("get_current_datetime", {}, f"c{i}") for i in range(8)])
    out = await _send(client, user["headers"], await _conv(client, user["headers"]), "loop")
    assert out["task"]["status"] == "failed"


async def test_user_isolation(client, user, llm):
    llm.push(say("hello"))
    cid = await _conv(client, user["headers"])
    out = await _send(client, user["headers"], cid, "hi")
    mallory = await register(client, "mallory@example.com")
    mh = mallory["headers"]
    assert (await client.get(f"/v1/conversations/{cid}/messages", headers=mh)).status_code == 404
    assert (await client.post(f"/v1/conversations/{cid}/messages", json={"text": "x"}, headers=mh)).status_code == 404
    assert (await client.get(f"/v1/tasks/{out['task']['id']}", headers=mh)).status_code == 404
    assert (await client.get("/v1/conversations", headers=mh)).json() == []
    mem = (await client.post("/v1/memories", json={"content": "secret", "kind": "fact"}, headers=user["headers"])).json()
    assert (await client.delete(f"/v1/memories/{mem['id']}", headers=mh)).status_code == 404
    assert (await client.get("/v1/memories", headers=mh)).json() == []


async def test_audit_trail(client, user, llm):
    llm.push(call("get_current_datetime", {}), say("It's noon."))
    await _send(client, user["headers"], await _conv(client, user["headers"]), "what time is it")
    actions = {e["action"] for e in (await client.get("/v1/audit", headers=user["headers"])).json()}
    assert {"auth.registered", "task.created", "tool.executed"} <= actions
