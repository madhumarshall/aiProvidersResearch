from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncGenerator, AsyncIterator
from contextlib import aclosing
from dataclasses import dataclass
from typing import Any, Protocol
from urllib.parse import quote

import httpx

from ai_architect.config.settings import Profile
from ai_architect.memory.session import Message


@dataclass
class Usage:
    input_tokens: int = 0
    output_tokens: int = 0
    cached_tokens: int = 0
    estimated: bool = True


@dataclass
class Delta:
    text: str = ""
    usage: Usage | None = None


class ModelProvider(Protocol):
    def stream(self, messages: list[Message]) -> AsyncIterator[Delta]: ...


class ProviderError(RuntimeError):
    pass


class HTTPProvider:
    """Native streaming APIs. No SDK global state, redirects, or secret-bearing logs."""

    def __init__(
        self, profile: Profile, key: str, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self.profile = profile
        self.key = key
        self.transport = transport

    def request(self, messages: list[Message]) -> tuple[str, dict[str, str], dict[str, Any]]:
        p = self.profile
        headers = {"Content-Type": "application/json"}
        body: dict[str, Any] = {"model": p.model, "stream": True}
        system = "\n".join(m.content for m in messages if m.role == "system")
        turns = [m.payload() for m in messages if m.role != "system"]
        if p.provider == "anthropic":
            url = (p.base_url or "https://api.anthropic.com").rstrip("/") + "/v1/messages"
            headers.update({"x-api-key": self.key, "anthropic-version": "2023-06-01"})
            body.update(system=system, messages=turns, max_tokens=p.max_output_tokens)
            if p.prompt_cache:
                body["system"] = [
                    {"type": "text", "text": system, "cache_control": {"type": "ephemeral"}}
                ]
        elif p.provider == "google":
            base = (p.base_url or "https://generativelanguage.googleapis.com").rstrip("/")
            url = f"{base}/v1beta/models/{quote(p.model, safe='')}:streamGenerateContent?alt=sse"
            headers["x-goog-api-key"] = self.key
            body = {
                "systemInstruction": {"parts": [{"text": system}]},
                "contents": [
                    {
                        "role": "model" if m["role"] == "assistant" else "user",
                        "parts": [{"text": m["content"]}],
                    }
                    for m in turns
                ],
                "generationConfig": {"maxOutputTokens": p.max_output_tokens},
            }
        elif p.provider == "ollama":
            url = (p.base_url or "http://127.0.0.1:11434").rstrip("/") + "/api/chat"
            body.update(
                messages=[m.payload() for m in messages],
                options={"num_predict": p.max_output_tokens},
            )
        else:
            if p.provider == "azure":
                base = str(p.base_url).rstrip("/")
                url = (
                    f"{base}/openai/deployments/{quote(p.model, safe='')}/chat/completions"
                    f"?api-version={quote(p.api_version, safe='')}"
                )
                headers["api-key"] = self.key
            elif p.provider == "groq":
                url = (p.base_url or "https://api.groq.com").rstrip(
                    "/"
                ) + "/openai/v1/chat/completions"
                headers["Authorization"] = f"Bearer {self.key}"
            else:
                url = (p.base_url or "https://api.openai.com").rstrip("/") + "/v1/chat/completions"
                headers["Authorization"] = f"Bearer {self.key}"
            body.update(
                messages=[m.payload() for m in messages],
                max_tokens=p.max_output_tokens,
            )
            if p.provider != "groq":
                body["stream_options"] = {"include_usage": True}
        return url, headers, body

    async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
        try:
            async with (
                asyncio.timeout(self.profile.timeout_seconds),
                aclosing(self._stream(messages)) as events,
            ):
                async for delta in events:
                    yield delta
        except TimeoutError as exc:
            raise ProviderError(
                f"Generation exceeded {self.profile.timeout_seconds:g}s total deadline. "
                "Increase timeout_seconds or select a faster model; partial output not saved."
            ) from exc

    async def _stream(self, messages: list[Message]) -> AsyncGenerator[Delta, None]:
        url, headers, body = self.request(messages)
        finished = False
        usage = Usage()
        text_chars = 0
        async with (
            httpx.AsyncClient(
                timeout=httpx.Timeout(self.profile.timeout_seconds, connect=15),
                transport=self.transport,
                follow_redirects=False,
                trust_env=False,
            ) as client,
            client.stream("POST", url, headers=headers, json=body) as response,
        ):
            if response.status_code != 200:
                # Do not expose provider response bodies: they can echo user input or credentials.
                raise ProviderError(
                    f"{self.profile.provider} HTTP {response.status_code}; "
                    "check endpoint, credential permissions, quota and model availability"
                )
            async for line in response.aiter_lines():
                if not line or line.startswith((":", "event:", "id:", "retry:")):
                    continue
                if line.startswith("data:"):
                    line = line[5:].strip()
                elif self.profile.provider != "ollama":
                    continue
                if line == "[DONE]":
                    break
                if len(line) > 2_000_000:
                    raise ProviderError("Provider event exceeds size limit")
                try:
                    event = json.loads(line)
                except json.JSONDecodeError as exc:
                    raise ProviderError("Invalid JSON in provider stream") from exc
                if event.get("error") or event.get("type") == "error":
                    raise ProviderError("Provider reported a stream error")
                text, end = self._event(event, usage)
                finished = finished or end
                text_chars += len(text)
                if text_chars > self.profile.max_output_tokens * 32:
                    raise ProviderError("Provider output exceeded configured safety limit")
                if text:
                    yield Delta(text)
        if not finished:
            raise ProviderError(
                "Provider stream ended without completion; partial output not saved"
            )
        yield Delta(usage=usage)

    def _event(self, e: dict[str, Any], usage: Usage) -> tuple[str, bool]:
        provider = self.profile.provider
        if provider == "ollama":
            if e.get("done"):
                if e.get("done_reason") == "length":
                    raise ProviderError("Output token limit reached; increase max_output_tokens")
                usage.input_tokens = e.get("prompt_eval_count", 0)
                usage.output_tokens = e.get("eval_count", 0)
                usage.estimated = "eval_count" not in e
            return e.get("message", {}).get("content", ""), bool(e.get("done"))
        if provider == "anthropic":
            if e.get("type") == "message_start":
                u = e["message"].get("usage", {})
                usage.input_tokens = (
                    u.get("input_tokens", 0)
                    + u.get("cache_read_input_tokens", 0)
                    + u.get("cache_creation_input_tokens", 0)
                )
                usage.cached_tokens = u.get("cache_read_input_tokens", 0)
                usage.estimated = False
            if e.get("type") == "message_delta":
                usage.output_tokens = e.get("usage", {}).get("output_tokens", usage.output_tokens)
                if e.get("delta", {}).get("stop_reason") == "max_tokens":
                    raise ProviderError("Output token limit reached; increase max_output_tokens")
            return e.get("delta", {}).get("text", ""), e.get("type") == "message_stop"
        if provider == "google":
            u = e.get("usageMetadata")
            if u:
                usage.input_tokens = u.get("promptTokenCount", 0)
                usage.output_tokens = u.get("candidatesTokenCount", 0) + u.get(
                    "thoughtsTokenCount", 0
                )
                usage.cached_tokens = u.get("cachedContentTokenCount", 0)
                usage.estimated = False
            if e.get("promptFeedback", {}).get("blockReason"):
                raise ProviderError("Provider safety filter blocked the request")
            candidates = e.get("candidates", [])
            if not candidates:
                return "", False
            candidate = candidates[0]
            reason = candidate.get("finishReason")
            if reason and reason != "STOP":
                raise ProviderError(f"Provider stopped generation: {reason}")
            return "".join(
                p.get("text", "")
                for p in candidate.get("content", {}).get("parts", [])
                if not p.get("thought")
            ), reason == "STOP"
        groq = e.get("x_groq") or {}
        if provider == "groq" and groq.get("error"):
            raise ProviderError("Groq reported a stream error; partial output not saved")
        u = e.get("usage") or (groq.get("usage") if provider == "groq" else None)
        if u:
            usage.input_tokens = u.get("prompt_tokens", 0)
            usage.output_tokens = u.get("completion_tokens", 0)
            usage.cached_tokens = (u.get("prompt_tokens_details") or {}).get("cached_tokens", 0)
            usage.estimated = False
        choices = e.get("choices", [])
        if not choices:
            return "", False
        choice = choices[0]
        reason = choice.get("finish_reason")
        if reason and reason != "stop":
            raise ProviderError(f"Provider stopped generation: {reason}")
        return choice.get("delta", {}).get("content") or "", reason == "stop"
