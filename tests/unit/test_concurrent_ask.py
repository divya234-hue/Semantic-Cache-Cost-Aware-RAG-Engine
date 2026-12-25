"""Generation runs outside the tenant lock, and changes made meanwhile are re-validated."""

import hashlib
import math
import threading
import time
from collections.abc import Callable, Sequence
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.app.models.domain import AnswerResult, RetrievedChunk
from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.embeddings import _LockedTokenizer
from backend.app.services.rag_service import ConcurrentUpdateError, RagService

TENANT = "tenant-default"
DIMENSION = 32


class WordTokenizer:
    def __init__(self) -> None:
        self._ids: dict[str, int] = {}
        self._words: dict[int, str] = {}
        self._lock = threading.Lock()

    def encode(self, text: str, *, add_special_tokens=False, truncation=False) -> list[int]:
        del add_special_tokens, truncation
        with self._lock:
            ids = []
            for word in text.split():
                if word not in self._ids:
                    self._ids[word] = len(self._ids)
                    self._words[self._ids[word]] = word
                ids.append(self._ids[word])
            return ids

    def decode(self, ids: Sequence[int], **_kwargs) -> str:
        return " ".join(self._words[token_id] for token_id in ids)


class HashingEmbedder:
    """Distinct, deterministic vectors so different questions are different cache keys."""

    tokenizer = WordTokenizer()
    dimension = DIMENSION

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self.embed_query(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        vector = [0.0] * DIMENSION
        for word in text.casefold().split():
            word = word.strip(".,?!")
            digest = hashlib.sha256(word.encode("utf-8")).digest()
            vector[digest[0] % DIMENSION] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]


class GatedProvider:
    """Answers with the context it was given, optionally waiting at a gate first."""

    name = "gated"

    def __init__(self, delay: float = 0.0) -> None:
        self.delay = delay
        self.calls = 0
        self.entered = threading.Event()
        self.release = threading.Event()
        self.release.set()
        self.during_generation: Callable[[int], None] | None = None
        self._lock = threading.Lock()

    def generate(self, query: str, chunks: Sequence[RetrievedChunk]) -> AnswerResult:
        with self._lock:
            self.calls += 1
            call = self.calls
        self.entered.set()
        if self.during_generation is not None:
            self.during_generation(call)
        assert self.release.wait(10), "test gate was never released"
        time.sleep(self.delay)
        return AnswerResult(
            answer=" ".join(item.chunk.text for item in chunks),
            source_chunk_ids=tuple(item.chunk.chunk_id for item in chunks),
            confidence=1.0,
        )


@pytest.fixture
def corpus(tmp_path: Path):
    documents = tmp_path / "documents"
    documents.mkdir()
    (documents / "falcon.txt").write_text(
        "Project Falcon budget is 40 thousand dollars for the design phase.", encoding="utf-8"
    )
    (documents / "secret.txt").write_text(
        "Payroll secret: the salary band for staff engineers is confidential.", encoding="utf-8"
    )
    store = QdrantVectorStore(str(tmp_path / "qdrant"), "docs", DIMENSION)
    embedder = HashingEmbedder()
    provider = GatedProvider()
    service = RagService(
        loader=DocumentLoader(documents, 1_000_000),
        chunker=TextChunker(embedder.tokenizer, 200, 20),
        embedder=embedder,
        vector_store=store,
        answer_provider=provider,
        min_retrieval_score=0.0,
    )
    service.ingest(TENANT)
    yield service, provider, store, documents
    store.client.close()


def _document_id(store: QdrantVectorStore, filename: str) -> str:
    version = store.current_corpus_version(TENANT)
    chunks = store.search([1.0] * DIMENSION, 50, tenant_id=TENANT, corpus_version=version)
    return next(item.chunk.document_id for item in chunks if item.chunk.source_path == filename)


def _ask_in_thread(service: RagService, query: str, **kwargs):
    outcome: dict[str, object] = {}

    def run() -> None:
        try:
            outcome["result"] = service.ask(query, 3, TENANT, **kwargs)
        except Exception as exc:  # surfaced by the test below
            outcome["error"] = exc

    thread = threading.Thread(target=run)
    thread.start()
    return thread, outcome


def test_concurrent_same_tenant_questions_do_not_queue_behind_generation(corpus) -> None:
    service, provider, _store, _documents = corpus
    provider.delay = 1.0
    questions = [
        "What is the Falcon budget?",
        "How much money does Project Falcon have?",
        "Which phase is the Falcon budget for?",
        "Tell me the design phase budget",
        "Falcon thousand dollars design",
    ]

    started = time.perf_counter()
    with ThreadPoolExecutor(max_workers=5) as pool:
        results = list(pool.map(lambda query: service.ask(query, 3, TENANT), questions))
    elapsed = time.perf_counter() - started

    assert provider.calls == 5
    assert all(result["status"] == "supported" for result in results)
    # Serialized generation would take at least 5 s.
    assert elapsed < 2.5, f"5 concurrent questions took {elapsed:.2f}s"


def test_invalidation_during_generation_prevents_the_cache_write(corpus) -> None:
    service, provider, store, _documents = corpus
    version = store.current_corpus_version(TENANT)
    provider.release.clear()

    thread, outcome = _ask_in_thread(service, "What is the Falcon budget?")
    assert provider.entered.wait(5)
    service.invalidate_cache(TENANT)  # must not wait for the generation to finish
    provider.release.set()
    thread.join(10)

    result = outcome["result"]
    assert result["status"] == "supported"
    assert result["cache_reason"] == "invalidated_during_generation"
    assert store.cache_entry_count(TENANT, version) == 0
    again = service.ask("What is the Falcon budget?", 3, TENANT)
    assert again["cache_hit"] is False


def test_permission_revoked_during_generation_does_not_leak_the_answer(corpus) -> None:
    service, provider, store, _documents = corpus
    secret_id = _document_id(store, "secret.txt")
    falcon_id = _document_id(store, "falcon.txt")
    permissions = {"ids": [secret_id, falcon_id]}

    def refresh() -> tuple[list[str], str]:
        return list(permissions["ids"]), "scope:" + ",".join(permissions["ids"])

    def revoke(call: int) -> None:
        if call == 1:
            # What the permissions endpoint does: commit the change, then invalidate.
            permissions["ids"] = [falcon_id]
            service.invalidate_cache(TENANT)

    provider.during_generation = revoke
    result = service.ask(
        "What is the payroll salary band secret?",
        3,
        TENANT,
        allowed_document_ids=list(permissions["ids"]),
        permission_scope="scope:before",
        refresh_permissions=refresh,
    )

    assert "salary band" not in result["answer"]
    assert all(citation["document_id"] != secret_id for citation in result["citations"])
    assert store.cache_entry_count(TENANT, store.current_corpus_version(TENANT)) <= 2
    assert provider.calls == 2  # regenerated once, from the documents still permitted


def test_unchanged_permissions_keep_the_answer_but_skip_the_cache(corpus) -> None:
    service, provider, store, _documents = corpus
    falcon_id = _document_id(store, "falcon.txt")
    version = store.current_corpus_version(TENANT)

    def touch(call: int) -> None:
        service.invalidate_cache(TENANT)

    provider.during_generation = touch
    result = service.ask(
        "What is the Falcon budget?",
        3,
        TENANT,
        allowed_document_ids=[falcon_id],
        permission_scope="scope:falcon",
        refresh_permissions=lambda: ([falcon_id], "scope:falcon"),
    )

    assert result["status"] == "supported"
    assert result["cache_reason"] == "invalidated_during_generation"
    assert provider.calls == 1
    assert store.cache_entry_count(TENANT, version) == 0


def test_corpus_change_during_generation_does_not_cache_a_stale_answer(corpus) -> None:
    service, provider, store, documents = corpus
    old_version = store.current_corpus_version(TENANT)

    def reingest(call: int) -> None:
        if call == 1:
            (documents / "falcon.txt").write_text(
                "Project Falcon budget is 95 thousand dollars for the design phase.",
                encoding="utf-8",
            )
            service.ingest(TENANT)  # must not wait for the generation to finish

    provider.during_generation = reingest
    result = service.ask("What is the Falcon budget?", 3, TENANT)
    new_version = store.current_corpus_version(TENANT)

    assert new_version != old_version
    assert provider.calls == 2
    assert "95 thousand" in result["answer"]
    assert "40 thousand" not in result["answer"]
    assert store.cache_entry_count(TENANT, old_version) == 0
    assert store.cache_entry_count(TENANT, new_version) > 0


def test_corpus_changing_on_every_attempt_returns_a_retryable_error(corpus) -> None:
    service, provider, store, documents = corpus
    old_version = store.current_corpus_version(TENANT)

    def reingest(call: int) -> None:
        (documents / "falcon.txt").write_text(
            f"Project Falcon budget is {call}0 thousand dollars.", encoding="utf-8"
        )
        service.ingest(TENANT)

    provider.during_generation = reingest
    with pytest.raises(ConcurrentUpdateError):
        service.ask("What is the Falcon budget?", 3, TENANT)
    assert provider.calls == 2
    for version in (old_version, store.current_corpus_version(TENANT)):
        assert store.cache_entry_count(TENANT, version) == 0


def test_locked_tokenizer_serializes_concurrent_callers() -> None:
    class ReentrancyDetector:
        def __init__(self) -> None:
            self.active = 0
            self.overlaps = 0

        def encode(self, text: str, **_kwargs) -> list[int]:
            self.active += 1
            if self.active > 1:
                self.overlaps += 1
            time.sleep(0.005)
            self.active -= 1
            return [len(text)]

    raw = ReentrancyDetector()
    tokenizer = _LockedTokenizer(raw, threading.RLock())
    with ThreadPoolExecutor(max_workers=8) as pool:
        list(pool.map(lambda index: tokenizer.encode(str(index)), range(40)))
    assert raw.overlaps == 0
