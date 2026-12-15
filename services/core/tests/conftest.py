import json
from collections.abc import Callable

import pytest
from cryptography.fernet import Fernet
from httpx import ASGITransport, AsyncClient

from kruggar.agent.llm import LLMResponse, ToolCall
from kruggar.config import Settings
from kruggar.main import create_app
from kruggar.models import Base


class ScriptedLLM:
    """Test double: returns pre-scripted responses (or computes them from the messages)."""

    def __init__(self) -> None:
        self.script: list[LLMResponse | Callable[[list[dict]], LLMResponse]] = []
        self.calls: list[dict] = []

    def push(self, *items) -> None:
        self.script.extend(items)

    async def complete(self, *, model, messages, tools, on_delta=None):
        self.calls.append({"model": model, "messages": json.loads(json.dumps(messages, default=str)), "tools": tools})
        if not self.script:
            raise AssertionError("ScriptedLLM ran out of responses")
        item = self.script.pop(0)
        if isinstance(item, BaseException):
            raise item
        resp = item(messages) if callable(item) else item
        if on_delta and resp.content:  # stream in word-sized chunks, like a real provider
            for chunk in resp.content.split(" "):
                await on_delta(chunk + " ")
        return resp


def say(text: str) -> LLMResponse:
    return LLMResponse(text)


def call(name: str, args: dict | None, call_id: str = "call_1") -> LLMResponse:
    return LLMResponse(None, [ToolCall(call_id, name, args, json.dumps(args) if args is not None else "{bad")])


@pytest.fixture
def settings(tmp_path) -> Settings:
    return Settings(
        database_url=f"sqlite+aiosqlite:///{(tmp_path / 'test.db').as_posix()}",
        jwt_secret="x" * 48,
        data_encryption_keys=Fernet.generate_key().decode(),
        redis_url=None,  # inline mode, even if .env sets KRUGGAR_REDIS_URL (worker tests opt in)
    )


@pytest.fixture
def llm() -> ScriptedLLM:
    return ScriptedLLM()


@pytest.fixture
async def app(settings, llm):
    app = create_app(settings, llm=llm)
    async with app.state.engine.begin() as conn:
        await conn.run_sync(Base.metadata.create_all)
    yield app
    await app.state.engine.dispose()


@pytest.fixture
async def client(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as c:
        yield c


async def register(client, email="ada@example.com", password="correct horse battery") -> dict:
    r = await client.post("/v1/auth/register", json={"email": email, "password": password})
    assert r.status_code == 201, r.text
    tokens = r.json()
    tokens["headers"] = {"Authorization": f"Bearer {tokens['access_token']}"}
    return tokens


@pytest.fixture
async def user(client) -> dict:
    return await register(client)
