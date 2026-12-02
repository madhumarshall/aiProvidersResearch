from __future__ import annotations

import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

from ai_architect.tools.safety import refuse_secrets


def read_local(path: Path, root: Path, max_bytes: int = 128000) -> str:
    if not path.resolve().is_relative_to(root.resolve()):
        raise ValueError(f"Workspace file escapes its root: {path.name}")
    with path.open("rb") as stream:
        content = stream.read(max_bytes + 1)
    if len(content) > max_bytes:
        raise ValueError(f"Workspace file exceeds {max_bytes} bytes: {path.name}")
    text = content.decode("utf-8-sig").replace("\r\n", "\n")
    refuse_secrets(text)
    return text


@dataclass(frozen=True)
class Skill:
    name: str
    content: str
    sources: tuple[str, ...]


class Skills:
    def __init__(self, root: Path) -> None:
        self.root = root
        self.items: dict[str, Skill] = {}
        self.files: dict[str, str] = {}
        for path in sorted(root.glob("*/SKILL.md")):
            text = read_local(path, root.parent)
            sections = {
                match[1].strip().casefold(): match[2].strip()
                for match in re.finditer(r"(?ms)^## ([^\n]+)\n(.*?)(?=^## |\Z)", text)
            }
            required = {"purpose", "sources", "workflow", "tools", "output format"}
            if not required <= sections.keys():
                raise ValueError(f"Skill {path.parent.name} is missing required sections")
            sources = tuple(
                line[2:].strip()
                for line in sections["sources"].splitlines()
                if line.startswith("- ")
            )
            name = path.parent.name
            self.items[name] = Skill(name, text, sources)
            self.files[str(path.relative_to(root.parent))] = text

    def get(self, name: str) -> Skill:
        if name not in self.items:
            raise ValueError(
                f"Unknown skill: {name}. Use /skills; existing files are not regenerated."
            )
        return self.items[name]


class Reports:
    def __init__(self, project: Path) -> None:
        self.project = project
        self.root = project / "reports"

    def paths(self) -> list[Path]:
        if not self.root.resolve().is_relative_to(self.project.resolve()):
            raise ValueError("Reports directory escapes the workspace")
        paths = []
        for path in self.root.rglob("*.md"):
            if not path.resolve().is_relative_to(self.root.resolve()):
                raise ValueError("Report symlink escapes the reports directory")
            if path.is_file():
                paths.append(path)
        return sorted(paths, key=lambda p: (p.stat().st_mtime_ns, str(p)), reverse=True)

    def read(self, report_id: str) -> str:
        for path in self.paths():
            if str(path.relative_to(self.root)) == report_id:
                return read_local(path, self.project)
        raise ValueError("Report not found. Use /reports list.")

    def save(self, command: str, text: str) -> str:
        refuse_secrets(text)
        if not self.root.resolve().is_relative_to(self.project.resolve()):
            raise ValueError("Reports directory escapes the workspace")
        if not re.fullmatch(r"[a-z0-9-]+", command):
            raise ValueError("Invalid report command name")
        digest = hashlib.sha256(f"{command}\0{text}".encode()).hexdigest()
        self.root.mkdir(parents=True, exist_ok=True)
        path = self.root / f"{command}-{digest}.md"
        # Compare body rather than timestamp so retries never create duplicate reports.
        if path.exists():
            if read_local(path, self.project).partition("\n\n")[2] != text:
                raise ValueError("An existing report was edited; refusing to overwrite it")
            return path.name
        content = f"Generated: {datetime.now(UTC).isoformat()}\n\n{text}"
        if len(content.encode()) > 128000:
            raise ValueError("Report exceeds the workspace report size limit")
        try:
            with path.open("x", encoding="utf-8", newline="\n") as stream:
                stream.write(content)
        except FileExistsError:
            if read_local(path, self.project).partition("\n\n")[2] != text:
                raise ValueError("Concurrent report collision; existing file preserved") from None
        return path.name
