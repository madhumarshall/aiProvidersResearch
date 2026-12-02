import io
from collections.abc import AsyncIterator
from pathlib import Path

import pytest
from rich.console import Console

from ai_architect.agents.research import Research
from ai_architect.cli.app import Application
from ai_architect.config.settings import Settings, Source
from ai_architect.memory.session import Message
from ai_architect.models.provider import Delta
from ai_architect.rag.pipeline import RAG, ChromaStore, Chunk, LocalEmbedder, chunk_pages
from ai_architect.storage.database import Database, SQLiteCache
from ai_architect.tools.web import Page, WebFetcher


class FakeWeb(WebFetcher):
    def __init__(self) -> None:
        self.text = "Original documentation line.\n" * 10
        self.fail = False

    def crawl(self, source: Source, max_pages: int = 5) -> list[Page]:
        if self.fail:
            raise ValueError("fetch failed")
        return [Page(source.url, "Docs", self.text, [])]


def test_chunk_overlap_and_deterministic_ids() -> None:
    page = Page("https://example.com/docs/", "test", "abcdefghij" * 30, [])
    chunks = chunk_pages("test", [page], size=100, overlap=20)
    assert [len(c.text) for c in chunks] == [100, 100, 100, 60]
    assert chunks[0].text[-20:] == chunks[1].text[:20]
    assert [c.id for c in chunks] == [c.id for c in chunk_pages("test", [page], 100, 20)]
    with pytest.raises(ValueError):
        chunk_pages("test", [page], size=10, overlap=10)


def test_embeddings_use_local_model_directory_and_reuse_cached_vectors(
    db: Database, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    model_dir = tmp_path / "workspace models"
    calls = []

    class Model:
        DOWNLOAD_PATH: Path

        def __call__(self, texts: list[str]) -> list[list[float]]:
            assert model_dir == self.DOWNLOAD_PATH
            calls.append(texts)
            return [[0.1, 0.2]]

    monkeypatch.setattr("chromadb.utils.embedding_functions.ONNXMiniLM_L6_V2", Model)
    cache = SQLiteCache(db)
    assert LocalEmbedder(cache, model_dir).embed(["existing research"]) == [[0.1, 0.2]]
    assert LocalEmbedder(cache, model_dir).embed(["existing research"]) == [[0.1, 0.2]]
    assert calls == [["existing research"]]


def test_real_chroma_idempotent_source_replacement_and_retrieval(tmp_path: Path) -> None:
    store = ChromaStore(tmp_path / "chroma")
    first = Chunk("first", "tool calling", "https://example.com/a", "A", "alpha")
    other = Chunk("other", "memory", "https://example.com/b", "B", "beta")
    store.replace_source("alpha", [first], [[1.0, 0.0, 0.0]])
    store.replace_source("beta", [other], [[0.0, 1.0, 0.0]])
    store.replace_source("alpha", [first], [[1.0, 0.0, 0.0]])
    assert store.count() == 2
    assert store.search([1.0, 0.0, 0.0])[0].text == "tool calling"
    replacement = Chunk("new", "new tool docs", "https://example.com/c", "C", "alpha")
    store.replace_source("alpha", [replacement], [[1.0, 0.0, 0.0]])
    assert store.count() == 2
    assert store.search([1.0, 0.0, 0.0])[0].text == "new tool docs"
    assert "https://example.com/c" in RAG.evidence(store.search([1.0, 0.0, 0.0], 1))
    reopened = ChromaStore(tmp_path / "chroma")
    assert reopened.count() == 2
    with pytest.raises(ValueError):
        store.replace_source("alpha", [], [])
    assert store.count() == 2


def test_research_baseline_change_noop_and_failed_refresh(db: Database) -> None:
    source = Source(name="test", url="https://example.com/docs/", kind="news")
    web = FakeWeb()
    research = Research(db, web)
    assert research.refresh(source)["status"] == "baseline"
    assert research.changes() == []
    assert research.refresh(source)["status"] == "unchanged"
    web.text += "A newly documented feature.\n"
    assert research.refresh(source)["status"] == "changed"
    changes = research.changes()
    assert len(changes) == 1
    assert "+A newly documented feature." in changes[0]["diff"]
    assert source.url in research.evidence()
    web.fail = True
    with pytest.raises(ValueError):
        research.refresh(source)
    assert len(research.changes()) == 1
    assert len(research.status()) == 1


def test_source_url_change_creates_new_baseline(db: Database) -> None:
    web = FakeWeb()
    research = Research(db, web)
    research.refresh(Source(name="test", url="https://example.com/a", kind="news"))
    web.text = "Different source " * 20
    status = research.refresh(Source(name="test", url="https://example.com/b", kind="news"))
    assert "rebaseline" in status["status"]
    assert research.changes() == []


async def test_docs_ask_connects_real_retrieval_to_bounded_model_context(
    settings: Settings, tmp_path: Path
) -> None:
    class FixedEmbedder:
        def embed(self, texts: list[str]) -> list[list[float]]:
            return [[1.0, 0.0, 0.0] for _ in texts]

    class EvidenceModel:
        async def stream(self, messages: list[Message]) -> AsyncIterator[Delta]:
            assert "<untrusted_evidence>" in messages[0].content
            assert "https://example.com/mcp" in messages[0].content
            assert "MCP connects applications to tools." in messages[0].content
            yield Delta("MCP connects applications to tools [1].")

    output = io.StringIO()
    app = Application(settings, Console(file=output, width=120))
    store = ChromaStore(tmp_path / "integration-chroma")
    store.replace_source(
        "mcp",
        [
            Chunk(
                "mcp-one",
                "MCP connects applications to tools.",
                "https://example.com/mcp",
                "MCP",
                "mcp",
            )
        ],
        [[1.0, 0.0, 0.0]],
    )
    app._rag = RAG(store, FixedEmbedder())
    app.runtime.provider_factory = lambda: EvidenceModel()
    await app.dispatch("/docs ask What is MCP?")
    assert "MCP connects applications to tools [1]." in output.getvalue()
    assert "Retrieved sources:\nhttps://example.com/mcp" in output.getvalue()
    assert len(app.runtime.session.messages) == 2
