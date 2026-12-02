from __future__ import annotations

from pathlib import Path
from urllib.parse import urlsplit

from ai_architect.config.settings import Source
from ai_architect.workspace.files import read_local


def additional_sources(project: Path) -> list[Source]:
    path = project / "SOURCES.md"
    if not path.exists():
        return []
    text = read_local(path, project)
    if "<!-- sources:start -->" not in text:
        return []
    block, end, _ = text.partition("<!-- sources:start -->")[2].partition("<!-- sources:end -->")
    if not end:
        raise ValueError("SOURCES.md has an unclosed sources block")
    result: list[Source] = []
    for line in block.splitlines():
        line = line.strip()
        if not line:
            continue
        cells = [part.strip() for part in line.strip("|").split("|")]
        if cells == ["Name", "Kind", "URL"] or set("".join(cells)) <= {"-", ":"}:
            continue
        if len(cells) != 3:
            raise ValueError("SOURCES.md rows require Name | Kind | URL")
        source = Source.model_validate(dict(zip(("name", "kind", "url"), cells, strict=True)))
        parts = urlsplit(source.url)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise ValueError("SOURCES.md requires credential-free HTTPS URLs")
        if any(s.name == source.name for s in result):
            raise ValueError(f"Duplicate additional source: {source.name}")
        result.append(source)
    return result
