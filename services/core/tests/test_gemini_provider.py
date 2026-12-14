"""Gemini adapter: thought signatures must survive storage and be replayed verbatim."""

from types import SimpleNamespace

from openai.types.chat import ChatCompletion

from kruggar.agent.gemini_provider import GEMINI_OPENAI_BASE_URL, GeminiProvider
from kruggar.agent.llm import LLMResponse, ToolCall
from tests.test_orchestrator import _conv, _send

SIG = {"google": {"thought_signature": "c2lnLWJ5dGVz"}}


async def test_thought_signature_round_trips_through_history(client, user, llm):
    llm.push(LLMResponse(None, [ToolCall("call_1", "get_current_datetime", {}, "{}", extra=SIG)]),
             LLMResponse("It's Monday."))
    cid = await _conv(client, user["headers"])
    out = await _send(client, user["headers"], cid, "What day is it?")
    assert out["task"]["status"] == "completed"
    assistant = next(m for m in llm.calls[1]["messages"] if m.get("tool_calls"))
    assert assistant["tool_calls"][0]["extra_content"] == SIG


async def test_no_extra_content_key_when_provider_sends_none(client, user, llm):
    llm.push(LLMResponse(None, [ToolCall("call_1", "get_current_datetime", {}, "{}")]), LLMResponse("Monday."))
    cid = await _conv(client, user["headers"])
    await _send(client, user["headers"], cid, "What day is it?")
    assistant = next(m for m in llm.calls[1]["messages"] if m.get("tool_calls"))
    assert "extra_content" not in assistant["tool_calls"][0]


async def test_provider_parses_extra_content_from_response():
    completion = ChatCompletion.model_validate({
        "id": "x", "object": "chat.completion", "created": 0, "model": "gemini-4-hydrogen",
        "choices": [{"index": 0, "finish_reason": "tool_calls", "message": {
            "role": "assistant", "content": None,
            "tool_calls": [{"id": "c1", "type": "function", "extra_content": SIG,
                            "function": {"name": "memory_search", "arguments": "{\"query\": \"x\"}"}}]}}],
    })
    p = GeminiProvider("test-key")
    assert str(p._client.base_url) == GEMINI_OPENAI_BASE_URL

    async def fake_create(**kwargs):
        return completion
    p._client = SimpleNamespace(chat=SimpleNamespace(completions=SimpleNamespace(create=fake_create)))
    resp = await p.complete(model="gemini-4-hydrogen", messages=[], tools=[])
    assert resp.tool_calls[0].arguments == {"query": "x"}
    assert resp.tool_calls[0].extra == SIG
