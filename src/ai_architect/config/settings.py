from __future__ import annotations

import os
import re
import tomllib
from pathlib import Path
from typing import Literal
from urllib.parse import urlparse

from pydantic import BaseModel, ConfigDict, Field, model_validator

ProviderName = Literal["openai", "anthropic", "google", "azure", "ollama", "groq"]


class Profile(BaseModel):
    model_config = ConfigDict(extra="forbid")
    provider: ProviderName = "ollama"
    model: str = "qwen3:4b"
    base_url: str | None = None
    api_key_env: str | None = None
    api_version: str = "2024-10-21"
    context_chars: int = Field(default=24000, ge=4000, le=500000)
    max_output_tokens: int = Field(default=4096, ge=128, le=64000)
    response_cache: bool = False
    prompt_cache: bool = False
    cache_ttl_seconds: int = Field(default=3600, ge=1)
    timeout_seconds: float = Field(default=120, ge=1, le=600)
    input_per_million: float | None = Field(default=None, ge=0)
    output_per_million: float | None = Field(default=None, ge=0)
    cached_input_per_million: float | None = Field(default=None, ge=0)

    @model_validator(mode="after")
    def safe_endpoint(self) -> Profile:
        if self.base_url:
            parsed = urlparse(self.base_url)
            if parsed.username or parsed.password or parsed.query or parsed.fragment:
                raise ValueError("Endpoint must not contain credentials, query or fragment")
            local = parsed.hostname in {"localhost", "127.0.0.1", "::1"}
            if parsed.scheme != "https" and not (
                self.provider == "ollama" and parsed.scheme == "http" and local
            ):
                raise ValueError("HTTPS required except for loopback Ollama")
        if self.provider == "azure" and not self.base_url:
            raise ValueError("Azure requires an explicit resource base_url")
        return self


class Source(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str
    url: str
    kind: Literal["docs", "news"]


class Settings:
    def __init__(
        self, project: Path | None = None, home: Path | None = None, profile: str = "local"
    ) -> None:
        self.project = (project or Path.cwd()).resolve()
        self.home = (
            home or Path(os.environ.get("AI_AGENT_HOME", self.project / ".data"))
        ).resolve()
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,64}", profile):
            raise ValueError("Profile must be a simple name (letters, digits, _ or -)")
        self.profile_name = profile
        self.config_path = Path(
            os.environ.get("AI_AGENT_CONFIG", self.project / "config" / "profiles.toml")
        )
        self.config_dir = self.config_path.parent
        self.home.mkdir(parents=True, exist_ok=True)
        self.data = self.home / profile
        self.data.mkdir(parents=True, exist_ok=True)
        self.profiles = self._profiles()
        if profile not in self.profiles:
            raise ValueError(f"Unknown profile: {profile}")
        self.profile = self.profiles[profile]

    def _profiles(self) -> dict[str, Profile]:
        if not self.config_path.exists():
            return {"local": Profile()}
        with self.config_path.open("rb") as f:
            content = tomllib.load(f)
        return {name: Profile.model_validate(value) for name, value in content["profiles"].items()}

    def sources(self) -> list[Source]:
        from ai_architect.workspace.sources import additional_sources

        path = self.config_dir / "sources.toml"
        sources = {s.name: s for s in additional_sources(self.project)}
        if path.exists():
            with path.open("rb") as f:
                configured = [Source.model_validate(s) for s in tomllib.load(f).get("sources", [])]
            sources.update({s.name: s for s in configured})
        return list(sources.values())

    def source(self, name: str) -> Source:
        for source in self.sources():
            if source.name == name:
                return source
        raise ValueError(f"Unknown source: {name}. Use /sources.")

    def key(self) -> str:
        name = self.profile.api_key_env
        value = os.environ.get(name, "") if name else ""
        if self.profile.provider != "ollama" and not value:
            raise ValueError(f"Missing credential environment variable: {name or 'not configured'}")
        return value
