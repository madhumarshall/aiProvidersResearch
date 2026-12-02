import asyncio
import json
from collections.abc import AsyncIterator
from typing import Any

import httpx
import pytest

from ai_architect.config.settings import Profile, ProviderName
from ai_architect.memory.session import Message
from ai_architect.models.provider import HTTPProvider, ProviderError


def sse(*events: dict[str, Any]) -> str:
    return "".join(f"data: {json.dumps(event)}\n\n" for event in events)


@pytest.mark.parametrize(
    ("name", "body", "input_tokens", "output_tokens"),
    [
        (
            "openai",
            sse(
                {"choices": [{"delta": {"content": "Hello"}, "finish_reason": None}]},
                {"choices": [{"delta": {}, "finish_reason": "stop"}]},
                {
                    "choices": [],
                    "usage": {
                        "prompt_tokens": 10,
                        "completion_tokens": 3,
                        "prompt_tokens_details": {"cached_tokens": 4},
                    },
                },
            )
            + "data: [DONE]\n\n",
            10,
            3,
        ),
        (
            "groq",
            sse(
                {"choices": [{"delta": {"content": "Hello"}, "finish_reason": None}]},
                {
                    "choices": [{"delta": {}, "finish_reason": "stop"}],
                    "x_groq": {"usage": {"prompt_tokens": 10, "completion_tokens": 3}},
                },
            )
            + "data: [DONE]\n\n",
            10,
            3,
        ),
        (
            "azure",
            sse(
                {"choices": [{"delta": {"content": "Hello"}, "finish_reason": "stop"}]},
                {"usage": {"prompt_tokens": 10, "completion_tokens": 3}},
            ),
            10,
            3,
        ),
        (
            "anthropic",
            sse(
                {
                    "type": "message_start",
                    "message": {"usage": {"input_tokens": 6, "cache_read_input_tokens": 4}},
                },
                {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "Hello"}},
                {
                    "type": "message_delta",
                    "usage": {"output_tokens": 3},
                    "delta": {"stop_reason": "end_turn"},
                },
                {"type": "message_stop"},
            ),
            10,
            3,
        ),
        (
            "google",
            sse(
                {
                    "candidates": [
                        {"content": {"parts": [{"text": "Hello"}]}, "finishReason": "STOP"}
                    ],
                    "usageMetadata": {"promptTokenCount": 10, "candidatesTokenCount": 3},
                },
            ),
            10,
            3,
        ),
        (
            "ollama",
            json.dumps({"message": {"thinking": "INTERNAL_NOT_VISIBLE"}, "done": False})
            + "\n"
            + json.dumps({"message": {"content": "Hello"}, "done": False})
            + "\n"
            + json.dumps({"done": True, "prompt_eval_count": 10, "eval_count": 3})
            + "\n",
            10,
            3,
        ),
    ],
)
async def test_native_streams_and_usage(
    name: ProviderName, body: str, input_tokens: int, output_tokens: int
) -> None:
    captured = []

    def handle(request: httpx.Request) -> httpx.Response:
        captured.append(request)
        return httpx.Response(200, text=body)

    profile = Profile(
        provider=name,
        model="test-model",
        base_url="https://test.openai.azure.com" if name == "azure" else None,
    )
    provider = HTTPProvider(profile, "TEST_ONLY", transport=httpx.MockTransport(handle))
    deltas = [
        d
        async for d in provider.stream(
            [
                Message("system", "test policy"),
                Message("user", "hi"),
            ]
        )
    ]
    assert "".join(d.text for d in deltas) == "Hello"
    usage = deltas[-1].usage
    assert usage is not None
    assert (usage.input_tokens, usage.output_tokens) == (input_tokens, output_tokens)
    assert not usage.estimated
    request = captured[0]
    assert "TEST_ONLY" not in str(request.url)
    payload = json.loads(request.content)
    if name == "google":
        assert request.headers["x-goog-api-key"] == "TEST_ONLY"
        assert payload["contents"][0]["role"] == "user"
    elif name == "anthropic":
        assert request.headers["x-api-key"] == "TEST_ONLY"
    elif name == "azure":
        assert "/deployments/test-model/" in str(request.url)
        assert request.headers["api-key"] == "TEST_ONLY"
    elif name == "ollama":
        assert "think" not in payload
    elif name == "groq":
        assert str(request.url) == "https://api.groq.com/openai/v1/chat/completions"
        assert request.headers["Authorization"] == "Bearer TEST_ONLY"
        assert payload["messages"][-1] == {"role": "user", "content": "hi"}
        assert payload["max_tokens"] == profile.max_output_tokens
        assert "stream_options" not in payload


@pytest.mark.parametrize(
    "body",
    [
        sse({"choices": [{"delta": {"content": "partial"}}]}),
        sse({"choices": [{"delta": {"content": "partial"}, "finish_reason": "length"}]}),
        sse({"error": {"message": "provider failure"}}),
        "data: invalid json\n\n",
    ],
)
async def test_partial_or_failed_streams_are_not_success(body: str) -> None:
    provider = HTTPProvider(
        Profile(provider="openai"),
        "TEST_ONLY",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, text=body)),
    )
    with pytest.raises(ProviderError):
        _ = [d async for d in provider.stream([Message("user", "hello")])]


async def test_auth_failure_does_not_expose_provider_body() -> None:
    provider = HTTPProvider(
        Profile(provider="openai"),
        "TEST_ONLY",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(401, text="sensitive echoed request")
        ),
    )
    with pytest.raises(ProviderError, match="HTTP 401") as error:
        _ = [d async for d in provider.stream([Message("user", "hello")])]
    assert "sensitive" not in str(error.value)


async def test_groq_late_stream_error_rejects_an_otherwise_completed_response() -> None:
    provider = HTTPProvider(
        Profile(provider="groq"),
        "TEST_ONLY",
        transport=httpx.MockTransport(
            lambda r: httpx.Response(
                200,
                text=sse(
                    {"choices": [{"delta": {"content": "partial"}, "finish_reason": "stop"}]},
                    {"choices": [], "x_groq": {"error": "must not echo private details"}},
                ),
            )
        ),
    )
    with pytest.raises(ProviderError, match="Groq reported a stream error") as error:
        _ = [d async for d in provider.stream([Message("user", "hello")])]
    assert "private" not in str(error.value)


def test_prompt_cache_breakpoint_and_endpoint_validation() -> None:
    p = HTTPProvider(Profile(provider="anthropic", prompt_cache=True), "TEST_ONLY")
    _, _, body = p.request([Message("system", "policy"), Message("user", "question")])
    assert body["system"][0]["cache_control"] == {"type": "ephemeral"}
    for url in ("http://example.com", "https://user:pass@example.com", "https://example.com?q=x"):
        with pytest.raises(ValueError):
            Profile(provider="openai", base_url=url)


async def test_generation_has_total_deadline_not_just_socket_timeout() -> None:
    class SlowStream(httpx.AsyncByteStream):
        async def __aiter__(self) -> AsyncIterator[bytes]:
            yield b'data: {"choices":[{"delta":{"content":"partial"}}]}\n\n'
            await asyncio.sleep(10)

    provider = HTTPProvider(
        Profile(provider="openai", timeout_seconds=1),
        "TEST_ONLY",
        transport=httpx.MockTransport(lambda r: httpx.Response(200, stream=SlowStream())),
    )
    with pytest.raises(ProviderError, match="total deadline"):
        _ = [delta async for delta in provider.stream([Message("user", "question")])]
