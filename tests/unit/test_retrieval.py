from collections.abc import Sequence

import pytest

from backend.app.models.domain import DocumentChunk, RetrievedChunk
from backend.app.services.answer_provider import ExtractiveAnswerProvider
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.rag_service import RagService
from backend.app.services.retrieval import (
    CrossEncoderReranker,
    bm25_rank,
    reciprocal_rank_fusion,
)


def _retrieved(document_id: str, text: str, score: float = 0.0) -> RetrievedChunk:
    chunk = DocumentChunk(
        document_id=document_id,
        chunk_id=f"{document_id}:0",
        source_path=f"{document_id}.txt",
        corpus_version="version-1",
        text=text,
        token_count=len(text.split()),
    )
    return RetrievedChunk(chunk=chunk, score=score)


def test_bm25_ranks_matching_documents_and_ignores_tokenless_queries() -> None:
    candidates = [
        _retrieved("unrelated", "Gardens need sunshine and water."),
        _retrieved("relevant", "Vector search retrieves relevant document chunks."),
    ]

    ranked = bm25_rank("vector search", candidates, limit=2)

    assert [item.chunk.document_id for item in ranked] == ["relevant"]
    assert ranked[0].keyword_score is not None and ranked[0].keyword_score > 0
    assert bm25_rank("!?", candidates, limit=2) == []


def test_reciprocal_rank_fusion_combines_lists_and_preserves_dense_scores() -> None:
    dense = [
        _retrieved("shared", "Dense result", 0.83),
        _retrieved("dense-only", "Another result", 0.72),
    ]
    keyword = [
        _retrieved("keyword-only", "Exact terms"),
        _retrieved("shared", "Dense result"),
    ]
    fused = reciprocal_rank_fusion(dense, keyword, limit=3, rank_constant=1)

    by_id = {item.chunk.document_id: item for item in fused}
    assert set(by_id) == {"shared", "dense-only", "keyword-only"}
    assert by_id["shared"].dense_score == 0.83
    assert by_id["shared"].keyword_score is not None
    assert by_id["shared"].fusion_score == 1 / 2 + 1 / 3
    assert by_id["keyword-only"].dense_score is None


def test_cross_encoder_reranking_preserves_retrieval_signals() -> None:
    class Model:
        def predict(self, pairs, *, show_progress_bar: bool):
            assert show_progress_bar is False
            return [0.2, 0.9]

    reranker = object.__new__(CrossEncoderReranker)
    reranker.model = Model()
    candidates = [
        RetrievedChunk(_retrieved("first", "First chunk", 0.9).chunk, 0.9, dense_score=0.9),
        RetrievedChunk(_retrieved("second", "Second chunk", 0.7).chunk, 0.7, dense_score=0.7),
    ]

    result = reranker.rerank("question", candidates)

    assert [item.chunk.document_id for item in result] == ["second", "first"]
    assert result[0].rerank_score == 0.9
    assert result[0].dense_score == 0.7


class _Tokenizer:
    def encode(
        self, text: str, *, add_special_tokens: bool = False, truncation: bool = False
    ) -> list[int]:
        del add_special_tokens, truncation
        return list(range(len(text.split())))

    def decode(
        self,
        token_ids: Sequence[int],
        *,
        skip_special_tokens: bool = True,
        clean_up_tokenization_spaces: bool = True,
    ) -> str:
        del token_ids, skip_special_tokens, clean_up_tokenization_spaces
        return ""


class _Embedder:
    tokenizer = _Tokenizer()
    dimension = 2

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        del text
        return [1.0, 0.0]


class _HybridStore:
    def __init__(self) -> None:
        self.dense = _retrieved(
            "dense-only",
            "The application is designed for daily use.",
            0.95,
        )
        self.keyword = _retrieved(
            "keyword-match",
            "Vector storage keeps document embeddings on disk.",
        )
        self.keyword = RetrievedChunk(
            chunk=self.keyword.chunk,
            score=1.0,
            keyword_score=1.0,
        )

    def current_corpus_version(self, tenant_id: str) -> str:
        del tenant_id
        return "version-1"

    def search(self, vector, limit, tenant_id="tenant-default", corpus_version=None):
        del vector, tenant_id, corpus_version
        return [self.dense][:limit]

    def search_keyword(
        self,
        query,
        limit,
        tenant_id="tenant-default",
        corpus_version=None,
        allowed_document_ids=None,
    ):
        del query, tenant_id, corpus_version
        if (
            allowed_document_ids is not None
            and self.keyword.chunk.document_id not in allowed_document_ids
        ):
            return []
        return [self.keyword][:limit]


def test_rag_service_includes_keyword_only_evidence(tmp_path) -> None:
    embedder = _Embedder()
    service = RagService(
        loader=DocumentLoader(tmp_path, 1024),
        chunker=TextChunker(embedder.tokenizer, 32, 2),
        embedder=embedder,
        vector_store=_HybridStore(),
        answer_provider=ExtractiveAnswerProvider(),
        min_retrieval_score=0.2,
        semantic_cache_enabled=False,
    )

    result = service.ask("How does vector storage work?", top_k=2)

    assert result["status"] == "supported"
    assert result["citations"][0]["source_path"] == "keyword-match.txt"


def test_rag_service_rejects_retrievers_without_permission_filters(tmp_path) -> None:
    embedder = _Embedder()
    service = RagService(
        loader=DocumentLoader(tmp_path, 1024),
        chunker=TextChunker(embedder.tokenizer, 32, 2),
        embedder=embedder,
        vector_store=_HybridStore(),
        answer_provider=ExtractiveAnswerProvider(),
        min_retrieval_score=0.2,
        semantic_cache_enabled=False,
    )

    with pytest.raises(RuntimeError, match="cannot enforce document-level"):
        service.ask(
            "How does vector storage work?",
            top_k=2,
            allowed_document_ids=["permitted-document"],
        )
