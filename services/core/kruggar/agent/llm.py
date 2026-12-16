"""Provider-neutral LLM interface. Messages use the OpenAI chat shape internally;
adapters translate at their boundary."""

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Protocol

# Called with each chunk of reply text as the model produces it (streaming).
DeltaCallback = Callable[[str], Awaitable[None]]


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
    """transient=True means a retry later may succeed (timeouts, rate limits, 5xx)."""

    def __init__(self, message: str, *, transient: bool = False):
        super().__init__(message)
        self.transient = transient


class LLMProvider(Protocol):
    async def complete(
        self, *, model: str, messages: list[dict], tools: list[dict], on_delta: DeltaCallback | None = None
    ) -> LLMResponse:
        """Returns the full response. If on_delta is given, the provider may stream and call it
        with reply text as it arrives; the returned content is still the complete text."""
        ...
