from collections.abc import AsyncIterator

import pytest

from ai_architect.agents.runtime import Runtime
from ai_architect.config.settings import Settings
from ai_architect.memory.session import Message
from ai_architect.models.provider import Delta, Usage


class FakeModel:
    def __init__(self, fail: bool = False) -> None:
        self.fail = fail
        self.calls = 0

    async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
        self.calls += 1
        yield Delta("Test answer")
        if self.fail:
            raise RuntimeError("interrupted")
        yield Delta(usage=Usage(100, 10, 0, False))


async def test_stream_commit_failure_metrics_and_no_transcript_autosave(settings: Settings) -> None:
    model = FakeModel()
    runtime = Runtime(settings, lambda: model)
    assert "".join([p async for p in runtime.ask("hello")]) == "Test answer"
    assert len(runtime.session.messages) == 2
    assert runtime.db.rows("SELECT * FROM sessions") == []
    model.fail = True
    with pytest.raises(RuntimeError):
        _ = [p async for p in runtime.ask("second")]
    assert len(runtime.session.messages) == 2
    rows = runtime.db.rows("SELECT success FROM metrics")
    assert [r["success"] for r in rows] == [1, 0]


async def test_cache_key_includes_context_and_model(settings: Settings) -> None:
    settings.profile.response_cache = True
    model = FakeModel()
    runtime = Runtime(settings, lambda: model)
    _ = [p async for p in runtime.ask("same")]
    runtime.session.messages.clear()
    _ = [p async for p in runtime.ask("same")]
    assert model.calls == 1
    runtime.session.messages.clear()
    settings.profile.model = "different-model"
    _ = [p async for p in runtime.ask("same")]
    assert model.calls == 2
    rows = runtime.db.rows("SELECT * FROM metrics")
    assert rows[1]["cache_hit"] == 1
    assert rows[1]["input_tokens"] == 0
    assert rows[1]["cost_usd"] == 0


def test_total_context_budget_and_secret_refusal(settings: Settings) -> None:
    runtime = Runtime(settings, lambda: FakeModel())
    settings.profile.context_chars = 6000
    runtime.session.messages = [Message("user", "x" * 20000), Message("assistant", "old")]
    runtime.memory.remember("preferences", "format", "simple")
    messages = runtime.messages("hello", evidence="untrusted " * 10000)
    assert sum(len(m.content) for m in messages) <= 6000
    assert messages[-1].content == "hello"
    assert "untrusted_evidence" in messages[0].content
    assert not any(m.content == "old" for m in messages)
    with pytest.raises(ValueError, match="budget"):
        runtime.messages("x" * 6001)


async def test_compression_preserves_recent_turns_and_no_fake_conversation(
    settings: Settings,
) -> None:
    runtime = Runtime(settings, lambda: FakeModel())
    for i in range(4):
        runtime.session.messages.extend([Message("user", f"q{i}"), Message("assistant", f"a{i}")])
    recent = runtime.session.messages[-4:]
    session_id = runtime.session.id
    result = await runtime.compress()
    assert result == "Test answer"
    assert runtime.session.summary == result
    assert runtime.session.messages == recent
    assert runtime.session.id == session_id


async def test_secret_prompt_never_reaches_provider(settings: Settings) -> None:
    model = FakeModel()
    runtime = Runtime(settings, lambda: model)
    with pytest.raises(ValueError, match="credential"):
        _ = [p async for p in runtime.ask("password=not-a-real-password")]
    assert model.calls == 0
