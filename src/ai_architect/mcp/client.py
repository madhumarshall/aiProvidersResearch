from __future__ import annotations

import asyncio
import os
import time
import tomllib
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit

import httpx
from mcp import ClientSession, StdioServerParameters
from mcp.client.stdio import stdio_client
from mcp.client.streamable_http import streamablehttp_client
from pydantic import BaseModel, ConfigDict, Field, model_validator

from ai_architect.tools.metrics import Metrics

RESEARCH_CATEGORIES = ("filesystem", "github", "browser", "fetch", "memory")


class Server(BaseModel):
    model_config = ConfigDict(extra="forbid")
    transport: Literal["stdio", "http"] = "stdio"
    command: str | None = None
    args: list[str] = Field(default_factory=list)
    env: list[str] = Field(default_factory=list)
    url: str | None = None
    token_env: str | None = None
    category: Literal["filesystem", "github", "browser", "fetch", "memory"] | None = None

    @model_validator(mode="after")
    def validate_transport(self) -> Server:
        if self.transport == "stdio" and not self.command:
            raise ValueError("stdio MCP requires command")
        if self.transport == "http":
            parts = urlsplit(self.url or "")
            if (
                parts.scheme != "https"
                or not parts.hostname
                or parts.username
                or parts.password
                or parts.query
                or parts.fragment
            ):
                raise ValueError("HTTP MCP requires credential-free HTTPS URL")
        return self


class MCPClient:
    def __init__(self, path: Path, metrics: Metrics, research_only: bool = False) -> None:
        self.metrics = metrics
        self.servers: dict[str, Server] = {}
        self.excluded: list[str] = []
        if path.exists():
            with path.open("rb") as f:
                self.servers = {
                    name: Server.model_validate(value)
                    for name, value in tomllib.load(f).get("servers", {}).items()
                }
        if research_only:
            self.excluded = [
                name
                for name, server in self.servers.items()
                if (server.category or name.casefold()) not in RESEARCH_CATEGORIES
                or any(word in name.casefold() for word in ("jira", "confluence", "datadog"))
            ]
            self.servers = {
                name: server for name, server in self.servers.items() if name not in self.excluded
            }
            self.servers = dict(
                sorted(
                    self.servers.items(),
                    key=lambda item: RESEARCH_CATEGORIES.index(
                        item[1].category or item[0].casefold()
                    ),
                )
            )

    def server(self, name: str) -> Server:
        if name not in self.servers:
            raise ValueError("Unknown MCP server; register it in config/mcp.toml")
        return self.servers[name]

    @asynccontextmanager
    async def session(self, server: Server) -> AsyncIterator[ClientSession]:
        async with asyncio.timeout(60):
            if server.transport == "stdio":
                env = {
                    k: os.environ[k]
                    for k in ("PATH", "SYSTEMROOT", "TEMP", "HOME")
                    if k in os.environ
                }
                for key in server.env:
                    if key not in os.environ:
                        raise ValueError(f"Missing MCP environment variable: {key}")
                    env[key] = os.environ[key]
                params = StdioServerParameters(
                    command=str(server.command), args=server.args, env=env
                )
                async with (
                    stdio_client(params) as (read, write),
                    ClientSession(read, write) as session,
                ):
                    await session.initialize()
                    yield session
            else:
                headers = {}
                if server.token_env:
                    token = os.environ.get(server.token_env)
                    if not token:
                        raise ValueError(f"Missing MCP environment variable: {server.token_env}")
                    headers["Authorization"] = f"Bearer {token}"

                def factory(
                    headers: dict[str, str] | None = None,
                    timeout: httpx.Timeout | None = None,
                    auth: httpx.Auth | None = None,
                ) -> httpx.AsyncClient:
                    return httpx.AsyncClient(
                        headers=headers,
                        timeout=timeout or httpx.Timeout(30),
                        auth=auth,
                        follow_redirects=False,
                        trust_env=False,
                    )

                async with (
                    streamablehttp_client(
                        str(server.url), headers=headers, httpx_client_factory=factory
                    ) as (read, write, _),
                    ClientSession(read, write) as session,
                ):
                    await session.initialize()
                    yield session

    async def probe(self, name: str) -> list[dict[str, Any]]:
        start = time.monotonic()
        success = False
        try:
            async with self.session(self.server(name)) as session:
                result = await session.list_tools()
                success = True
                return [
                    {"name": t.name, "description": t.description, "inputSchema": t.inputSchema}
                    for t in result.tools[:100]
                ]
        finally:
            self.metrics.tool(f"mcp:{name}:probe", (time.monotonic() - start) * 1000, success)

    async def call(self, name: str, tool: str, args: dict[str, Any]) -> dict[str, Any]:
        start = time.monotonic()
        success = False
        try:
            async with self.session(self.server(name)) as session:
                result = await session.call_tool(tool, args)
                success = not bool(result.isError)
                if not success:
                    raise RuntimeError("MCP tool reported failure; output withheld")
                return result.model_dump(mode="json")
        finally:
            self.metrics.tool(f"mcp:{name}:{tool}", (time.monotonic() - start) * 1000, success)
