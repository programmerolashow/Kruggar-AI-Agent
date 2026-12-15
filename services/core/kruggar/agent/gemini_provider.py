"""Gemini via its OpenAI-compatible Chat Completions endpoint.

Gemini 3+ attaches a thought signature to function calls (under a non-OpenAI
`extra_content` key on the tool call). It must be sent back unchanged on the next
request or the API rejects the turn with a 400, so we carry it in ToolCall.extra and
the orchestrator persists it alongside the stored tool call.

With on_delta the request is streamed: reply text is forwarded as it arrives, and tool
calls are assembled from their per-index fragments (the thought signature can arrive on
any fragment, so it is taken from whichever carries it).
"""

import json

from openai import (
    APIConnectionError,
    APITimeoutError,
    AsyncOpenAI,
    InternalServerError,
    OpenAIError,
    RateLimitError,
)

from kruggar.agent.llm import DeltaCallback, LLMError, LLMResponse, ToolCall

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"
_TRANSIENT = (APIConnectionError, APITimeoutError, InternalServerError, RateLimitError)


def _tool_call(call_id: str, name: str, raw: str, extra: dict | None) -> ToolCall:
    raw = raw or "{}"
    try:
        args = json.loads(raw)
        if not isinstance(args, dict):
            args = None
    except json.JSONDecodeError:
        args = None
    return ToolCall(call_id, name, args, raw, extra=extra)


def _extra(obj) -> dict | None:
    return (getattr(obj, "model_extra", None) or {}).get("extra_content")


class GeminiProvider:
    def __init__(self, api_key: str):
        self._client = AsyncOpenAI(api_key=api_key, base_url=GEMINI_OPENAI_BASE_URL, max_retries=2, timeout=120)

    async def complete(
        self, *, model: str, messages: list[dict], tools: list[dict], on_delta: DeltaCallback | None = None
    ) -> LLMResponse:
        kwargs = dict(model=model, messages=messages, tools=tools or None, tool_choice="auto" if tools else None)
        try:
            if on_delta is not None:
                return await self._stream(kwargs, on_delta)
            resp = await self._client.chat.completions.create(**kwargs)
        except OpenAIError as e:
            raise LLMError(f"Gemini request failed: {type(e).__name__}: {e}", transient=isinstance(e, _TRANSIENT)) from e
        if not resp.choices:
            raise LLMError("Gemini returned no choices", transient=True)
        msg = resp.choices[0].message
        calls = [_tool_call(tc.id, tc.function.name, tc.function.arguments, _extra(tc)) for tc in msg.tool_calls or []]
        return LLMResponse(msg.content, calls)

    async def _stream(self, kwargs: dict, on_delta: DeltaCallback) -> LLMResponse:
        stream = await self._client.chat.completions.create(**kwargs, stream=True)
        text: list[str] = []
        parts: dict[int, dict] = {}
        saw_choice = False
        async for chunk in stream:
            if not chunk.choices:
                continue
            saw_choice = True
            delta = chunk.choices[0].delta
            if delta.content:
                text.append(delta.content)
                await on_delta(delta.content)
            for tc in delta.tool_calls or []:
                idx = tc.index
                if idx is None:  # some servers omit index: a new id starts a new call
                    known = {v["id"]: k for k, v in parts.items()}
                    idx = known.get(tc.id, len(parts)) if tc.id else max(parts, default=0)
                p = parts.setdefault(idx, {"id": None, "name": "", "args": "", "extra": None})
                p["id"] = tc.id or p["id"]
                if tc.function is not None:
                    p["name"] += tc.function.name or ""
                    p["args"] += tc.function.arguments or ""
                p["extra"] = _extra(tc) or p["extra"]
        if not saw_choice:
            raise LLMError("Gemini returned no choices", transient=True)
        calls = [
            _tool_call(p["id"] or f"call_{i}", p["name"], p["args"], p["extra"]) for i, p in sorted(parts.items())
        ]
        return LLMResponse("".join(text) or None, calls)


class UnconfiguredProvider:
    """Used when no provider key is set: fails loudly instead of faking replies."""

    async def complete(self, **_) -> LLMResponse:
        raise LLMError("No LLM provider configured (set KRUGGAR_GEMINI_API_KEY)")
