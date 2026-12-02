from __future__ import annotations

import hashlib
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Protocol

import numpy as np

from ai_architect.config.settings import Source
from ai_architect.storage.database import SQLiteCache
from ai_architect.tools.web import Page, WebFetcher

EMBEDDING_VERSION = "all-MiniLM-L6-v2-onnx-v1"
COLLECTION = "documentation_minilm_v1"


@dataclass
class Chunk:
    id: str
    text: str
    url: str
    title: str
    source: str


@dataclass
class Hit:
    text: str
    url: str
    title: str
    distance: float


class Embedder(Protocol):
    def embed(self, texts: list[str]) -> list[list[float]]: ...


class VectorStore(Protocol):
    def replace_source(
        self, source: str, chunks: list[Chunk], vectors: list[list[float]]
    ) -> None: ...
    def search(self, vector: list[float], limit: int = 5) -> list[Hit]: ...
    def count(self) -> int: ...


def chunk_pages(source: str, pages: list[Page], size: int = 900, overlap: int = 150) -> list[Chunk]:
    if not 0 <= overlap < size:
        raise ValueError("Chunk overlap must be nonnegative and smaller than chunk size")
    chunks = []
    for page in pages:
        for offset in range(0, len(page.text), size - overlap):
            text = page.text[offset : offset + size].strip()
            if not text:
                continue
            identity = f"{source}\0{page.url}\0{offset}\0{text}"
            chunks.append(
                Chunk(
                    hashlib.sha256(identity.encode()).hexdigest(),
                    text,
                    page.url,
                    page.title,
                    source,
                )
            )
            if offset + size >= len(page.text):
                break
    return chunks


class LocalEmbedder:
    """MiniLM runs on CPU locally; first ingest downloads its public ONNX model."""

    def __init__(self, cache: SQLiteCache, model_dir: Path | None = None) -> None:
        self.cache = cache
        self.model_dir = model_dir or cache.db.path.parent / "models" / "all-MiniLM-L6-v2"
        self._model: Any = None

    def embed(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            key = hashlib.sha256(f"{EMBEDDING_VERSION}\0{text}".encode()).hexdigest()
            cached = self.cache.get("embeddings", key)
            if cached is None:
                if self._model is None:
                    from chromadb.utils.embedding_functions import ONNXMiniLM_L6_V2

                    self._model = ONNXMiniLM_L6_V2()
                    self._model.DOWNLOAD_PATH = self.model_dir
                cached = [float(v) for v in self._model([text])[0]]
                self.cache.put("embeddings", key, cached, ttl=365 * 86400)
            vectors.append([float(v) for v in cached])
        return vectors


class ChromaStore:
    def __init__(self, path: Path, *, create: bool = True) -> None:
        import chromadb
        from chromadb.config import Settings as ChromaSettings

        self.client = chromadb.PersistentClient(
            path=str(path), settings=ChromaSettings(anonymized_telemetry=False)
        )
        self.collection = (
            self.client.get_or_create_collection(
                COLLECTION,
                embedding_function=None,
                metadata={"hnsw:space": "cosine", "embedding": EMBEDDING_VERSION},
            )
            if create
            else self.client.get_collection(COLLECTION, embedding_function=None)
        )

    def replace_source(self, source: str, chunks: list[Chunk], vectors: list[list[float]]) -> None:
        if not chunks or len(chunks) != len(vectors):
            raise ValueError("Cannot replace source with empty or mismatched embeddings")
        old = set(self.collection.get(where={"source": source})["ids"])
        for start in range(0, len(chunks), 128):
            batch = chunks[start : start + 128]
            self.collection.upsert(
                ids=[c.id for c in batch],
                documents=[c.text for c in batch],
                embeddings=np.asarray(vectors[start : start + 128], dtype=np.float32),
                metadatas=[{"url": c.url, "title": c.title, "source": c.source} for c in batch],
            )
        obsolete = old - {c.id for c in chunks}
        if obsolete:
            self.collection.delete(ids=sorted(obsolete))

    def count(self) -> int:
        return self.collection.count()

    def search(self, vector: list[float], limit: int = 5) -> list[Hit]:
        count = self.count()
        if count == 0:
            return []
        result = self.collection.query(
            query_embeddings=np.asarray([vector], dtype=np.float32), n_results=min(limit, count)
        )
        docs = result.get("documents")
        metas = result.get("metadatas")
        distances = result.get("distances")
        if not docs or not metas or not distances:
            raise RuntimeError("Vector store returned incomplete retrieval data")
        return [
            Hit(text, str(meta["url"]), str(meta["title"]), float(distance))
            for text, meta, distance in zip(docs[0], metas[0], distances[0], strict=True)
        ]


class RAG:
    def __init__(
        self, store: VectorStore, embedder: Embedder, web: WebFetcher | None = None
    ) -> None:
        self.store = store
        self.embedder = embedder
        self.web = web or WebFetcher()

    def ingest(self, source: Source, max_pages: int = 5) -> int:
        chunks = chunk_pages(source.name, self.web.crawl(source, max_pages))
        if not chunks:
            raise ValueError("No indexable content; existing index preserved")
        vectors = self.embedder.embed([c.text for c in chunks])
        self.store.replace_source(source.name, chunks, vectors)
        return len(chunks)

    def search(self, question: str, limit: int = 5) -> list[Hit]:
        if not question.strip() or not 1 <= limit <= 20:
            raise ValueError("Search requires nonempty text and limit between 1 and 20")
        if not self.store.count():
            return []
        return self.store.search(self.embedder.embed([question])[0], limit)

    @staticmethod
    def evidence(hits: list[Hit]) -> str:
        return "\n\n".join(
            f"[{i}] {h.title}\nURL: {h.url}\nExcerpt: {h.text}" for i, h in enumerate(hits, 1)
        )
