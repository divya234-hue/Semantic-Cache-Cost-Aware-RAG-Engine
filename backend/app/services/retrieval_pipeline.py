"""The retrieval path shared by RagService.ask() and RagService.retrieve_for_evaluation().

plan()       query rewriting, multi-query variants and adaptive depth (pure, no I/O)
candidates() dense + BM25 search per variant, RRF fusion, permission filter, and one wider
             search when evidence is weak
finalize()   reranking, the minimum-score filter, top-k and contextual compression

ask() runs plan/candidates under the tenant lock and finalize() outside it; evaluation runs all
three under the lock. Both therefore rank exactly the same way.
"""

from __future__ import annotations

import math
import time
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

from backend.app.models.domain import RetrievedChunk
from backend.app.services.optional_kwargs import accepts_keyword
from backend.app.services.retrieval import (
    Reranker,
    adaptive_retrieval_depth,
    bounded_conversation_context,
    compress_retrieved_chunks,
    generate_search_queries,
    is_follow_up,
    reciprocal_rank_fusion_many,
    rewrite_query,
)


@dataclass(frozen=True)
class RetrievalPlan:
    use_intelligence: bool
    rewritten_query: str
    search_queries: list[str]
    effective_top_k: int
    # Earlier turns the answer model needs to understand a follow-up; empty otherwise.
    # Set whether or not retrieval intelligence is on, because the answer depends on them.
    follow_up_context: tuple[dict[str, str], ...] = ()


@dataclass(frozen=True)
class CandidateSet:
    retrieved: list[RetrievedChunk]
    effective_top_k: int
    candidate_limit: int
    adaptive_expanded: bool


def permission_filter(
    retrieved: Sequence[RetrievedChunk],
    allowed_document_ids: Sequence[str] | None,
) -> list[RetrievedChunk]:
    if allowed_document_ids is None:
        return list(retrieved)
    allowed = set(allowed_document_ids)
    return [item for item in retrieved if item.chunk.document_id in allowed]


def retrieval_confidence(chunks: Sequence[RetrievedChunk]) -> float:
    scores = [
        item.dense_score if item.dense_score is not None else item.score for item in chunks[:3]
    ]
    finite_scores = [max(0.0, min(1.0, score)) for score in scores if math.isfinite(score)]
    return max(finite_scores, default=0.0)


class RetrievalPipeline:
    def __init__(
        self,
        *,
        embedder: Any,
        vector_store: Any,
        reranker: Reranker | None,
        min_retrieval_score: float,
        candidate_multiplier: int,
        rrf_rank_constant: int,
        query_rewriting_enabled: bool,
        multi_query_retrieval_enabled: bool,
        adaptive_top_k_enabled: bool,
        contextual_compression_enabled: bool,
        multi_query_max_queries: int,
    ) -> None:
        self.embedder = embedder
        self.vector_store = vector_store
        self.reranker = reranker
        self.min_retrieval_score = min_retrieval_score
        self.candidate_multiplier = candidate_multiplier
        self.rrf_rank_constant = rrf_rank_constant
        self.query_rewriting_enabled = query_rewriting_enabled
        self.multi_query_retrieval_enabled = multi_query_retrieval_enabled
        self.adaptive_top_k_enabled = adaptive_top_k_enabled
        self.contextual_compression_enabled = contextual_compression_enabled
        self.multi_query_max_queries = multi_query_max_queries

    def plan(
        self,
        query: str,
        top_k: int,
        conversation_context: Sequence[dict[str, str]],
        use_intelligence: bool,
    ) -> RetrievalPlan:
        rewritten_query = (
            rewrite_query(query, conversation_context)
            if use_intelligence and self.query_rewriting_enabled
            else query
        )
        search_queries = (
            generate_search_queries(rewritten_query, max_queries=self.multi_query_max_queries)
            if use_intelligence and self.multi_query_retrieval_enabled
            else [rewritten_query]
        )
        effective_top_k = (
            adaptive_retrieval_depth(rewritten_query, top_k)
            if use_intelligence and self.adaptive_top_k_enabled
            else top_k
        )
        follow_up_context = (
            bounded_conversation_context(conversation_context)
            if is_follow_up(query, conversation_context)
            else ()
        )
        return RetrievalPlan(
            use_intelligence, rewritten_query, search_queries, effective_top_k, follow_up_context
        )

    def candidates(
        self,
        plan: RetrievalPlan,
        query: str,
        query_vector: Sequence[float],
        top_k: int,
        tenant_id: str,
        corpus_version: str | None,
        allowed_document_ids: Sequence[str] | None,
        stage_timings: dict[str, float],
    ) -> CandidateSet:
        dense_search = self.vector_store.search
        keyword_search = getattr(self.vector_store, "search_keyword", None)
        dense_scoped = accepts_keyword(dense_search, "allowed_document_ids")
        keyword_scoped = keyword_search is not None and accepts_keyword(
            keyword_search, "allowed_document_ids"
        )
        if allowed_document_ids is not None and not dense_scoped:
            raise RuntimeError(
                "The configured vector store cannot enforce document-level retrieval permissions."
            )
        if keyword_search is not None and allowed_document_ids is not None and not keyword_scoped:
            raise RuntimeError(
                "The configured keyword retriever cannot enforce document-level permissions."
            )
        scope = {"tenant_id": tenant_id, "corpus_version": corpus_version}
        dense_kwargs = (
            {**scope, "allowed_document_ids": allowed_document_ids} if dense_scoped else scope
        )
        keyword_kwargs = (
            {**scope, "allowed_document_ids": allowed_document_ids} if keyword_scoped else scope
        )

        query_vectors: list[Sequence[float]] = []
        started = time.perf_counter()
        for search_query in plan.search_queries:
            query_vectors.append(
                query_vector if search_query == query else self.embedder.embed_query(search_query)
            )

        def search(limit: int) -> list[RetrievedChunk]:
            started = time.perf_counter()
            dense_lists = [dense_search(vector, limit, **dense_kwargs) for vector in query_vectors]
            stage_timings["dense_retrieval_ms"] += (time.perf_counter() - started) * 1000
            keyword_lists = []
            if keyword_search is not None:
                started = time.perf_counter()
                keyword_lists = [
                    keyword_search(search_query, limit, **keyword_kwargs)
                    for search_query in plan.search_queries
                ]
                stage_timings["bm25_retrieval_ms"] = stage_timings.get(
                    "bm25_retrieval_ms", 0.0
                ) + ((time.perf_counter() - started) * 1000)
            started = time.perf_counter()
            fused = reciprocal_rank_fusion_many(
                [*dense_lists, *keyword_lists],
                limit=limit,
                rank_constant=self.rrf_rank_constant,
            )
            stage_timings["fusion_ms"] = stage_timings.get("fusion_ms", 0.0) + (
                (time.perf_counter() - started) * 1000
            )
            return permission_filter(fused, allowed_document_ids)

        # Variant embeddings count towards dense retrieval time, as before the split.
        stage_timings["dense_retrieval_ms"] = (time.perf_counter() - started) * 1000
        effective_top_k = plan.effective_top_k
        candidate_limit = effective_top_k * self.candidate_multiplier
        retrieved = search(candidate_limit)
        best_dense_score = max((item.dense_score or 0.0 for item in retrieved), default=0.0)
        has_keyword_match = any((item.keyword_score or 0.0) > 0 for item in retrieved)
        weak_evidence = (
            best_dense_score < max(self.min_retrieval_score, 0.35) and not has_keyword_match
        )
        adaptive_expanded = bool(
            plan.use_intelligence
            and self.adaptive_top_k_enabled
            and weak_evidence
            and effective_top_k < top_k
        )
        if adaptive_expanded:
            effective_top_k = top_k
            candidate_limit = effective_top_k * self.candidate_multiplier
            retrieved = search(candidate_limit)
        return CandidateSet(retrieved, effective_top_k, candidate_limit, adaptive_expanded)

    def finalize(
        self,
        query: str,
        plan: RetrievalPlan,
        candidates: CandidateSet,
        stage_timings: dict[str, float],
    ) -> tuple[list[RetrievedChunk], int]:
        """(context chunks for generation, number of chunks before compression)."""
        retrieved = candidates.retrieved
        if self.reranker is not None:
            started = time.perf_counter()
            retrieved = self.reranker.rerank(query, retrieved)
            stage_timings["reranking_ms"] = (time.perf_counter() - started) * 1000
        eligible = self.eligible_chunks(retrieved)[: candidates.effective_top_k]
        compression_input_count = len(eligible)
        if plan.use_intelligence and self.contextual_compression_enabled:
            started = time.perf_counter()
            eligible = compress_retrieved_chunks(plan.rewritten_query, eligible)
            stage_timings["contextual_compression_ms"] = (time.perf_counter() - started) * 1000
        stage_timings["retrieval_pipeline_ms"] = (
            stage_timings.get("dense_retrieval_ms", 0.0)
            + stage_timings.get("bm25_retrieval_ms", 0.0)
            + stage_timings.get("fusion_ms", 0.0)
            + stage_timings.get("reranking_ms", 0.0)
            + stage_timings.get("contextual_compression_ms", 0.0)
        )
        return eligible, compression_input_count

    def eligible_chunks(self, retrieved: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
        return [
            chunk
            for chunk in retrieved
            if (
                (chunk.dense_score is not None and chunk.dense_score >= self.min_retrieval_score)
                or (chunk.keyword_score is not None and chunk.keyword_score > 0)
                or (
                    chunk.dense_score is None
                    and chunk.keyword_score is None
                    and chunk.score >= self.min_retrieval_score
                )
            )
        ]

    def query_token_count(self, query: str, search_queries: Sequence[str]) -> int:
        """Tokens embedded for retrieval: the original query plus every distinct variant."""
        return self._token_count(query) + sum(
            self._token_count(item) for item in search_queries if item != query
        )

    def _token_count(self, text: str) -> int:
        return len(
            self.embedder.tokenizer.encode(text, add_special_tokens=False, truncation=False)
        )
