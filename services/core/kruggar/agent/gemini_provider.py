"""Gemini via its OpenAI-compatible Chat Completions endpoint.

Gemini 3+ attaches a thought signature to function calls (under a non-OpenAI
`extra_content` key on the tool call). It must be sent back unchanged on the next
request or the API rejects the turn with a 400, so we carry it in ToolCall.extra and
the orchestrator persists it alongside the stored tool call.
"""

import json

from openai import AsyncOpenAI, OpenAIError

from kruggar.agent.llm import LLMError, LLMResponse, ToolCall

GEMINI_OPENAI_BASE_URL = "https://generativelanguage.googleapis.com/v1beta/openai/"


class GeminiProvider:
    def __init__(self, api_key: str):
        self._client = AsyncOpenAI(api_key=api_key, base_url=GEMINI_OPENAI_BASE_URL, max_retries=2, timeout=120)

    async def complete(self, *, model: str, messages: list[dict], tools: list[dict]) -> LLMResponse:
        try:
            resp = await self._client.chat.completions.create(
                model=model, messages=messages, tools=tools or None, tool_choice="auto" if tools else None
            )
        except OpenAIError as e:
            raise LLMError(f"Gemini request failed: {type(e).__name__}: {e}") from e
        if not resp.choices:
            raise LLMError("Gemini returned no choices")
        msg = resp.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            raw = tc.function.arguments or "{}"
            try:
                args = json.loads(raw)
                if not isinstance(args, dict):
                    args = None
            except json.JSONDecodeError:
                args = None
            extra = (getattr(tc, "model_extra", None) or {}).get("extra_content")
            calls.append(ToolCall(tc.id, tc.function.name, args, raw, extra=extra))
        return LLMResponse(msg.content, calls)


class UnconfiguredProvider:
    """Used when no provider key is set: fails loudly instead of faking replies."""

    async def complete(self, **_) -> LLMResponse:
        raise LLMError("No LLM provider configured (set KRUGGAR_GEMINI_API_KEY)")
