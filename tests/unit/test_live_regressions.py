"""Regressions for defects found by running the real application end to end."""

import json
from datetime import datetime

import httpx
import pytest

from backend.app.core.config import Settings
from backend.app.models.domain import DocumentChunk, LoadedDocument, RetrievedChunk
from backend.app.services.answer_provider import (
    ExtractiveAnswerProvider,
    RoutedAnswerProvider,
)
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.evaluation_store import EvaluationStore
from backend.app.services.rag_service import RagService
from backend.app.services.retrieval import bm25_rank
from tests.unit.test_rag_cache_fallback import CacheSpyStore, Embedder


def _chunk(text: str, chunk_id: str = "chunk-1", score: float = 0.9) -> RetrievedChunk:
    return RetrievedChunk(DocumentChunk("doc", chunk_id, "doc.txt", "v1", text, 10), score)


class LossyFastTokenizer:
    """Mimics an uncased fast tokenizer: decoding is lossy but offsets are exact."""

    is_fast = True

    def __call__(self, text: str, **kwargs: object) -> dict[str, list]:
        assert kwargs["return_offsets_mapping"] is True
        offsets = []
        position = 0
        for word in text.split():
            start = text.index(word, position)
            position = start + len(word)
            offsets.append((start, position))
        return {"input_ids": list(range(len(offsets))), "offset_mapping": offsets}

    def encode(self, text: str, **kwargs: object) -> list[int]:
        return list(range(len(text.split())))

    def decode(self, token_ids, **kwargs: object) -> str:
        return "lossy text 4. 2"


def test_chunker_preserves_original_text_with_fast_tokenizers() -> None:
    text = "The Zephyr makes 4.2 MW.\nIt uses C++ and O(n) code."
    chunks = TextChunker(LossyFastTokenizer(), 6, 1).split(
        LoadedDocument("doc", "doc.txt", text), "v1"
    )

    assert chunks[0].text == "The Zephyr makes 4.2 MW.\nIt"
    assert chunks[1].text == "It uses C++ and O(n) code."
    assert [chunk.token_count for chunk in chunks] == [6, 6]


def test_bm25_does_not_treat_stop_words_as_evidence() -> None:
    candidates = [_chunk("The cache is in the store and it is fast.")]

    assert bm25_rank("Who is the winner of the match?", candidates, limit=5) == []
    assert len(bm25_rank("Is the cache fast?", candidates, limit=5)) == 1


def test_extractive_provider_declines_incidental_single_word_overlap() -> None:
    answer = ExtractiveAnswerProvider().generate(
        "Who won the 1987 cricket world cup final?", [_chunk("Make the class final.")]
    )

    assert answer is None


@pytest.mark.parametrize("answer", ["The evidence does not say.", "", None])
def test_llm_abstention_is_not_a_provider_failure(tmp_path, answer) -> None:
    settings = Settings(_env_file=None, LLM_PROVIDER="ollama", PROVIDER_RETRY_COUNT=0)
    provider = RoutedAnswerProvider(settings)
    provider._client = httpx.Client(
        transport=httpx.MockTransport(
            lambda _request: httpx.Response(
                200,
                json={
                    "message": {
                        "content": json.dumps(
                            {"answer": answer, "source_chunk_ids": [], "confidence": 0}
                        )
                    }
                },
            )
        )
    )
    embedder = Embedder()
    service = RagService(
        loader=DocumentLoader(tmp_path, 1024),
        chunker=TextChunker(embedder.tokenizer, 32, 2),
        embedder=embedder,
        vector_store=CacheSpyStore(),
        answer_provider=provider,
        min_retrieval_score=0.2,
    )

    result = service.ask("Who won the world cup?", 5)

    assert result["status"] == "insufficient_evidence"
    assert result["citations"] == []


def test_default_tenant_corpus_excludes_other_tenant_directories(tmp_path) -> None:
    private = tmp_path / "_tenants" / "abc"
    private.mkdir(parents=True)
    (private / "secret.txt").write_text("another tenant's secret", encoding="utf-8")
    (tmp_path / "shared.txt").write_text("shared text", encoding="utf-8")

    assert [d.source_path for d in DocumentLoader(tmp_path, 1024).load_all()] == ["shared.txt"]
    assert [d.source_path for d in DocumentLoader(private, 1024).load_all()] == ["secret.txt"]


def test_context_dependent_follow_up_is_not_cached_under_its_ambiguous_wording(tmp_path) -> None:
    embedder = Embedder()
    store = CacheSpyStore()
    service = RagService(
        loader=DocumentLoader(tmp_path, 1024),
        chunker=TextChunker(embedder.tokenizer, 32, 2),
        embedder=embedder,
        vector_store=store,
        answer_provider=ExtractiveAnswerProvider(),
        min_retrieval_score=0.2,
        retrieval_intelligence_enabled=True,
    )
    context = [{"role": "user", "content": "Tell me about RAG generation"}]

    result = service.ask("What does it combine with retrieval?", 5, conversation_context=context)

    assert result["cache_status"] == "bypassed"
    assert result["cache_reason"] == "conversation_context"
    assert (store.exact_lookups, store.semantic_lookups) == (0, 0)
    assert (store.exact_writes, store.semantic_writes) == (0, 0)


def test_ollama_request_constrains_citations_and_sizes_the_context_window() -> None:
    requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content))
        content = {"answer": "ok", "source_chunk_ids": ["a:1"], "confidence": 1}
        return httpx.Response(200, json={"message": {"content": json.dumps(content)}})

    provider = RoutedAnswerProvider(Settings(_env_file=None, LLM_PROVIDER="ollama"))
    provider._client = httpx.Client(transport=httpx.MockTransport(handler))

    provider.generate_for_model("What is this?", [_chunk("text", "a:1"), _chunk("b", "b:2")], "m")
    provider.generate_for_model("What is this?", [_chunk("word " * 12_000, "a:1")], "m")

    citations = requests[0]["format"]["properties"]["source_chunk_ids"]
    assert citations["items"]["enum"] == ["a:1", "b:2"]
    assert citations["maxItems"] == 2
    assert requests[0]["options"] == {"temperature": 0, "num_ctx": 8192, "num_predict": 2048}
    assert requests[1]["options"]["num_ctx"] == 32768


def test_evaluation_retention_keeps_the_newest_runs_when_timestamps_tie(
    tmp_path, monkeypatch
) -> None:
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 1, 1, tzinfo=tz)

    monkeypatch.setattr("backend.app.services.evaluation_store.datetime", FrozenDatetime)
    store = EvaluationStore(tmp_path / "evaluation.sqlite3", retention_runs=2)
    try:
        for index in range(4):
            store.start_run(f"run-{index}", "tenant-a", "dataset", "v1")
            store.complete_run(f"run-{index}", "tenant-a", {"status": "completed"})
        assert [run["run_id"] for run in store.list_runs("tenant-a", 10)] == ["run-3", "run-2"]
    finally:
        store.close()
