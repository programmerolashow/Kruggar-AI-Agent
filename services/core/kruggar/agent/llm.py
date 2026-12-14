"""Provider-neutral LLM interface. Messages use the OpenAI chat shape internally;
adapters translate at their boundary."""

from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class ToolCall:
    id: str
    name: str
    arguments: dict | None  # None => model emitted unparseable JSON
    raw_arguments: str = ""
    # Provider-specific data that must round-trip on the stored tool call
    # (e.g. Gemini's thought signature under "extra_content").
    extra: dict | None = None


@dataclass
class LLMResponse:
    content: str | None
    tool_calls: list[ToolCall] = field(default_factory=list)


class LLMError(Exception):
    pass


class LLMProvider(Protocol):
    async def complete(self, *, model: str, messages: list[dict], tools: list[dict]) -> LLMResponse: ...
