import hashlib
import inspect
import logging
import math
import threading
import time
import uuid
import weakref
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from typing import Protocol

from qdrant_client.http.exceptions import (
    ApiException,
    ResponseHandlingException,
    UnexpectedResponse,
)

from backend.app.models.domain import (
    AnswerResult,
    DocumentChunk,
    LoadedDocument,
    RetrievedChunk,
)
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader, NoDocumentsFoundError
from backend.app.services.retrieval import (
    Reranker,
    adaptive_retrieval_depth,
    compress_retrieved_chunks,
    generate_search_queries,
    reciprocal_rank_fusion_many,
    rewrite_query,
)

logger = logging.getLogger(__name__)
_CACHE_ERRORS = (
    ApiException,
    OSError,
    ResponseHandlingException,
    RuntimeError,
    UnexpectedResponse,
    ValueError,
)

INSUFFICIENT_EVIDENCE_ANSWER = (
    "I don't have enough evidence in the indexed documents to answer this question."
)


class Embedder(Protocol):
    @property
    def tokenizer(self): ...

    @property
    def dimension(self) -> int: ...

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class VectorStore(Protocol):
    def upsert_corpus(
        self,
        chunks: Sequence[DocumentChunk],
        vectors: Sequence[Sequence[float]],
        corpus_version: str,
    ) -> None: ...

    def search(
        self,
        vector: Sequence[float],
        limit: int,
        tenant_id: str = "tenant-default",
        corpus_version: str | None = None,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> list[RetrievedChunk]: ...

    def search_keyword(
        self,
        query: str,
        limit: int,
        tenant_id: str = "tenant-default",
        corpus_version: str | None = None,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> list[RetrievedChunk]: ...


class AnswerProvider(Protocol):
    name: str

    def generate(
        self,
        query: str,
        retrieved_chunks: Sequence[RetrievedChunk],
    ) -> AnswerResult | None: ...


class RagService:
    def __init__(
        self,
        loader: DocumentLoader,
        chunker: TextChunker,
        embedder: Embedder,
        vector_store: VectorStore,
        answer_provider: AnswerProvider,
        min_retrieval_score: float,
        semantic_cache_enabled: bool = True,
        cache_threshold: float = 0.9,
        cache_ttl_seconds: int = 86400,
        confidence_threshold: float = 0.0,
        tenant_isolation_enabled: bool = False,
        retrieval_candidate_multiplier: int = 3,
        rrf_rank_constant: int = 60,
        reranker: Reranker | None = None,
        retrieval_intelligence_enabled: bool = False,
        query_rewriting_enabled: bool = True,
        multi_query_retrieval_enabled: bool = True,
        adaptive_top_k_enabled: bool = True,
        contextual_compression_enabled: bool = True,
        multi_query_max_queries: int = 3,
        default_tenant_id: str = "tenant-default",
    ) -> None:
        self.loader = loader
        self.chunker = chunker
        self.embedder = embedder
        self.vector_store = vector_store
        self.answer_provider = answer_provider
        self.min_retrieval_score = min_retrieval_score
        self.semantic_cache_enabled = semantic_cache_enabled
        self.cache_threshold = cache_threshold
        self.cache_ttl_seconds = cache_ttl_seconds
        self.confidence_threshold = confidence_threshold
        self.tenant_isolation_enabled = tenant_isolation_enabled
        self.retrieval_candidate_multiplier = retrieval_candidate_multiplier
        self.rrf_rank_constant = rrf_rank_constant
        self.reranker = reranker
        self.retrieval_intelligence_enabled = retrieval_intelligence_enabled
        self.query_rewriting_enabled = query_rewriting_enabled
        self.multi_query_retrieval_enabled = multi_query_retrieval_enabled
        self.adaptive_top_k_enabled = adaptive_top_k_enabled
        self.contextual_compression_enabled = contextual_compression_enabled
        self.multi_query_max_queries = multi_query_max_queries
        self.default_tenant_id = default_tenant_id
        self._tenant_locks: weakref.WeakValueDictionary[str, threading.RLock] = (
            weakref.WeakValueDictionary()
        )
        self._tenant_locks_guard = threading.Lock()
        self._invalidated_tenants: set[str] = set()
        self._indexed_document_counts: dict[str, tuple[str, int]] = {}

    @staticmethod
    def _accepts_keyword(function, keyword: str) -> bool:
        parameters = inspect.signature(function).parameters.values()
        return any(
            parameter.name == keyword or parameter.kind is inspect.Parameter.VAR_KEYWORD
            for parameter in parameters
        )

    @contextmanager
    def tenant_corpus_lock(self, tenant_id: str) -> Iterator[None]:
        with self._tenant_locks_guard:
            lock = self._tenant_locks.get(tenant_id)
            if lock is None:
                lock = threading.RLock()
                self._tenant_locks[tenant_id] = lock
        with lock:
            yield

    def tenant_documents_dir(self, tenant_id: str):
        if not self.tenant_isolation_enabled and tenant_id == self.default_tenant_id:
            return self.loader.documents_dir
        tenant_key = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:32]
        return self.loader.documents_dir / "_tenants" / tenant_key

    def ingest(
        self,
        tenant_id: str = "tenant-default",
        progress_callback: Callable[[int], None] | None = None,
    ) -> tuple[int, int, str]:
        with self.tenant_corpus_lock(tenant_id):
            self._invalidated_tenants.add(tenant_id)
            self.invalidate_cache(tenant_id)
            if progress_callback is not None:
                progress_callback(5)
            loader = DocumentLoader(
                self.tenant_documents_dir(tenant_id),
                self.loader.max_document_bytes,
            )
            documents = loader.load_all()
            if not documents:
                invalidate = getattr(self.vector_store, "invalidate_tenant", None)
                if invalidate is not None:
                    invalidate(tenant_id)
                raise NoDocumentsFoundError(
                    "No non-empty TXT, PDF, or DOCX documents were found in the configured corpus."
                )

            corpus_version = self._corpus_version(documents)
            if progress_callback is not None:
                progress_callback(20)
            chunks = self.chunker.split_documents(documents, corpus_version)
            if not chunks:
                raise NoDocumentsFoundError("The corpus did not produce any indexable text chunks.")
            if progress_callback is not None:
                progress_callback(40)
            vectors = self.embedder.embed_documents([chunk.text for chunk in chunks])
            if progress_callback is not None:
                progress_callback(85)
            self.vector_store.upsert_corpus(chunks, vectors, corpus_version, tenant_id=tenant_id)
            self._invalidated_tenants.discard(tenant_id)
            self._indexed_document_counts[tenant_id] = (corpus_version, len(documents))
            if progress_callback is not None:
                progress_callback(100)
            return len(documents), len(chunks), corpus_version

    def ask(
        self,
        query: str,
        top_k: int,
        tenant_id: str = "tenant-default",
        *,
        allowed_document_ids: Sequence[str] | None = None,
        permission_scope: str = "tenant-default",
        bypass_cache: bool = False,
        task_type: str = "rag",
        request_id: str | None = None,
        include_evaluation_trace: bool = False,
        conversation_context: Sequence[dict[str, str]] | None = None,
        retrieval_intelligence_override: bool | None = None,
    ) -> dict[str, object]:
        request_id = request_id or uuid.uuid4().hex
        with self.tenant_corpus_lock(tenant_id):
            stage_timings: dict[str, float] = {}
            result = self._ask_locked(
                query,
                top_k,
                tenant_id,
                allowed_document_ids,
                permission_scope,
                bypass_cache,
                task_type,
                request_id,
                stage_timings,
                include_evaluation_trace,
                conversation_context or (),
                retrieval_intelligence_override,
            )
            if include_evaluation_trace:
                stage_timings["total_ms"] = (
                    time.perf_counter() - stage_timings.pop("_started")
                ) * 1000
                trace = result.get("_evaluation_trace")
                if not isinstance(trace, dict):
                    trace = {"retrieved_chunks": []}
                trace["stage_timings_ms"] = dict(stage_timings)
                result["_evaluation_trace"] = trace
            return result

    def _ask_locked(
        self,
        query: str,
        top_k: int,
        tenant_id: str,
        allowed_document_ids: Sequence[str] | None,
        permission_scope: str,
        bypass_cache: bool,
        task_type: str,
        request_id: str,
        stage_timings: dict[str, float],
        include_evaluation_trace: bool,
        conversation_context: Sequence[dict[str, str]],
        retrieval_intelligence_override: bool | None,
    ) -> dict[str, object]:
        stage_timings["_started"] = time.perf_counter()
        cache_lookup_started = time.perf_counter()
        corpus_invalidated = tenant_id in self._invalidated_tenants
        if corpus_invalidated:
            result = {
                "status": "insufficient_evidence",
                "answer": INSUFFICIENT_EVIDENCE_ANSWER,
                "citations": [],
                "provider": self.answer_provider.name,
                "cache_hit": False,
                "cache_status": "invalidated",
                "cache_reason": "corpus_changed",
                "cache_similarity": None,
                "estimated_savings_usd": 0.0,
                **self._not_required_routing_metadata(request_id, "corpus_changed"),
                "route": "cheap",
                "escalated": False,
                "cost_usd": 0.0,
                "input_tokens": 0,
                "output_tokens": 0,
            }
            stage_timings["cache_lookup_ms"] = (time.perf_counter() - cache_lookup_started) * 1000
            self._log_cache_decision("invalidated", "corpus_changed", tenant_id)
            return result
        current_version = getattr(
            self.vector_store, "current_corpus_version", lambda _tenant: None
        )(tenant_id)
        semantic_lookup = getattr(self.vector_store, "search_cache", None)
        exact_lookup = getattr(self.vector_store, "search_exact_cache", None)
        cache_write = getattr(self.vector_store, "upsert_cache", None)
        exact_write = getattr(self.vector_store, "upsert_exact_cache", None)
        use_intelligence = (
            self.retrieval_intelligence_enabled
            if retrieval_intelligence_override is None
            else retrieval_intelligence_override
        )
        rewritten_query = (
            rewrite_query(query, conversation_context)
            if use_intelligence and self.query_rewriting_enabled
            else query
        )
        cache_reason = "cache_disabled" if not self.semantic_cache_enabled else "not_found"
        if bypass_cache:
            cache_reason = "request_bypass"
        elif rewritten_query != query:
            # The answer depends on this conversation, so its wording alone is not a safe cache key.
            bypass_cache = True
            cache_reason = "conversation_context"
        cache_status = "bypassed" if bypass_cache else "miss"
        if not bypass_cache and self.semantic_cache_enabled and current_version:
            cache_allowed = not (
                any(
                    function is not None and not self._accepts_keyword(function, "permission_scope")
                    for function in (exact_lookup, semantic_lookup)
                )
                or (
                    allowed_document_ids is not None
                    and any(
                        function is not None
                        and not self._accepts_keyword(function, "allowed_document_ids")
                        for function in (exact_lookup, semantic_lookup)
                    )
                )
            )
            if not cache_allowed:
                cache_reason = "permission_validation_unavailable"
            if exact_lookup is not None and cache_allowed:
                try:
                    exact_kwargs = {
                        key: value
                        for key, value in {
                            "permission_scope": permission_scope,
                            "top_k": top_k,
                            "allowed_document_ids": allowed_document_ids,
                        }.items()
                        if self._accepts_keyword(exact_lookup, key)
                    }
                    exact_cached = exact_lookup(
                        query,
                        tenant_id,
                        current_version,
                        **exact_kwargs,
                    )
                except _CACHE_ERRORS as exc:
                    cache_reason = "lookup_unavailable"
                    logger.warning(
                        "Exact cache lookup unavailable (%s); continuing without cache.",
                        type(exc).__name__,
                    )
                else:
                    if exact_cached is not None:
                        response, _score = exact_cached
                        result = self._cached_result(response, "exact_hit", tenant_id, None)
                        result["request_id"] = request_id
                        stage_timings["cache_lookup_ms"] = (
                            time.perf_counter() - cache_lookup_started
                        ) * 1000
                        return result

        embedding_started = time.perf_counter()
        query_vector = self.embedder.embed_query(query)
        stage_timings["query_embedding_ms"] = (time.perf_counter() - embedding_started) * 1000
        if (
            not bypass_cache
            and self.semantic_cache_enabled
            and current_version
            and semantic_lookup is not None
            and cache_allowed
        ):
            try:
                semantic_kwargs = {
                    key: value
                    for key, value in {
                        "permission_scope": permission_scope,
                        "top_k": top_k,
                        "allowed_document_ids": allowed_document_ids,
                    }.items()
                    if self._accepts_keyword(semantic_lookup, key)
                }
                cached = semantic_lookup(
                    query_vector,
                    tenant_id,
                    current_version,
                    self.cache_threshold,
                    **semantic_kwargs,
                )
            except _CACHE_ERRORS as exc:
                cache_reason = "lookup_unavailable"
                logger.warning("Semantic cache lookup unavailable (%s).", type(exc).__name__)
            else:
                if cached is not None:
                    response, similarity = cached
                    result = self._cached_result(response, "semantic_hit", tenant_id, similarity)
                    result["request_id"] = request_id
                    stage_timings["cache_lookup_ms"] = (
                        time.perf_counter() - cache_lookup_started
                    ) * 1000
                    return result
        elif not bypass_cache and not self.semantic_cache_enabled:
            cache_reason = "cache_disabled"

        stage_timings["cache_lookup_ms"] = (time.perf_counter() - cache_lookup_started) * 1000
        self._log_cache_decision(cache_status, cache_reason, tenant_id)

        search_queries = (
            generate_search_queries(
                rewritten_query,
                max_queries=self.multi_query_max_queries,
            )
            if use_intelligence and self.multi_query_retrieval_enabled
            else [rewritten_query]
        )
        effective_top_k = (
            adaptive_retrieval_depth(rewritten_query, top_k)
            if use_intelligence and self.adaptive_top_k_enabled
            else top_k
        )
        candidate_limit = effective_top_k * self.retrieval_candidate_multiplier
        search_kwargs = {
            "tenant_id": tenant_id,
            "corpus_version": current_version,
        }
        dense_supports_document_scope = self._accepts_keyword(
            self.vector_store.search, "allowed_document_ids"
        )
        if allowed_document_ids is not None and not dense_supports_document_scope:
            raise RuntimeError(
                "The configured vector store cannot enforce document-level retrieval permissions."
            )
        if dense_supports_document_scope:
            search_kwargs["allowed_document_ids"] = allowed_document_ids
        dense_result_lists: list[list[RetrievedChunk]] = []
        query_vectors: list[Sequence[float]] = []
        dense_started = time.perf_counter()
        for search_query in search_queries:
            search_vector = (
                query_vector if search_query == query else self.embedder.embed_query(search_query)
            )
            query_vectors.append(search_vector)
            dense_result_lists.append(
                self.vector_store.search(
                    search_vector,
                    candidate_limit,
                    **search_kwargs,
                )
            )
        stage_timings["dense_retrieval_ms"] = (time.perf_counter() - dense_started) * 1000
        keyword_search = getattr(self.vector_store, "search_keyword", None)
        if (
            keyword_search is not None
            and allowed_document_ids is not None
            and not self._accepts_keyword(keyword_search, "allowed_document_ids")
        ):
            raise RuntimeError(
                "The configured keyword retriever cannot enforce document-level permissions."
            )
        keyword_kwargs = {
            "tenant_id": tenant_id,
            "corpus_version": current_version,
        }
        if keyword_search is not None and self._accepts_keyword(
            keyword_search, "allowed_document_ids"
        ):
            keyword_kwargs["allowed_document_ids"] = allowed_document_ids
        keyword_started = time.perf_counter()
        keyword_result_lists = (
            [
                keyword_search(search_query, candidate_limit, **keyword_kwargs)
                for search_query in search_queries
            ]
            if keyword_search is not None
            else []
        )
        if keyword_search is not None:
            stage_timings["bm25_retrieval_ms"] = (time.perf_counter() - keyword_started) * 1000
        fusion_started = time.perf_counter()
        retrieved = reciprocal_rank_fusion_many(
            [*dense_result_lists, *keyword_result_lists],
            limit=candidate_limit,
            rank_constant=self.rrf_rank_constant,
        )
        stage_timings["fusion_ms"] = (time.perf_counter() - fusion_started) * 1000
        retrieved = self._permission_filter(retrieved, allowed_document_ids)
        eligible = self._eligible_chunks(retrieved)
        best_dense_score = max((item.dense_score or 0.0 for item in retrieved), default=0.0)
        has_keyword_match = any((item.keyword_score or 0.0) > 0 for item in retrieved)
        weak_evidence = (
            best_dense_score < max(self.min_retrieval_score, 0.35) and not has_keyword_match
        )
        adaptive_expanded = bool(
            use_intelligence
            and self.adaptive_top_k_enabled
            and weak_evidence
            and effective_top_k < top_k
        )
        if adaptive_expanded:
            effective_top_k = top_k
            candidate_limit = effective_top_k * self.retrieval_candidate_multiplier
            dense_started = time.perf_counter()
            dense_result_lists = [
                self.vector_store.search(
                    search_vector,
                    candidate_limit,
                    **search_kwargs,
                )
                for search_vector in query_vectors
            ]
            stage_timings["dense_retrieval_ms"] += (time.perf_counter() - dense_started) * 1000
            if keyword_search is not None:
                keyword_started = time.perf_counter()
                keyword_result_lists = [
                    keyword_search(search_query, candidate_limit, **keyword_kwargs)
                    for search_query in search_queries
                ]
                stage_timings["bm25_retrieval_ms"] += (time.perf_counter() - keyword_started) * 1000
            fusion_started = time.perf_counter()
            retrieved = reciprocal_rank_fusion_many(
                [*dense_result_lists, *keyword_result_lists],
                limit=candidate_limit,
                rank_constant=self.rrf_rank_constant,
            )
            stage_timings["fusion_ms"] += (time.perf_counter() - fusion_started) * 1000
            retrieved = self._permission_filter(retrieved, allowed_document_ids)
        if self.reranker is not None:
            rerank_started = time.perf_counter()
            retrieved = self.reranker.rerank(query, retrieved)
            stage_timings["reranking_ms"] = (time.perf_counter() - rerank_started) * 1000
        eligible = self._eligible_chunks(retrieved)[:effective_top_k]
        compression_input_count = len(eligible)
        if use_intelligence and self.contextual_compression_enabled:
            compression_started = time.perf_counter()
            eligible = compress_retrieved_chunks(rewritten_query, eligible)
            stage_timings["contextual_compression_ms"] = (
                time.perf_counter() - compression_started
            ) * 1000
        stage_timings["retrieval_pipeline_ms"] = (
            stage_timings.get("dense_retrieval_ms", 0.0)
            + stage_timings.get("bm25_retrieval_ms", 0.0)
            + stage_timings.get("fusion_ms", 0.0)
            + stage_timings.get("reranking_ms", 0.0)
            + stage_timings.get("contextual_compression_ms", 0.0)
        )
        retrieval_metadata = {
            "retrieval_query_count": len(search_queries),
            "retrieval_query_token_count": self._query_token_count(query)
            + sum(self._query_token_count(item) for item in search_queries if item != query),
            "selected_top_k": effective_top_k,
            "candidate_depth": candidate_limit,
            "retrieval_intelligence_enabled": use_intelligence,
            "adaptive_expanded_for_weak_evidence": adaptive_expanded,
            "compression_input_chunks": compression_input_count,
            "compression_output_chunks": len(eligible),
        }
        generation = self.answer_provider.generate
        generation_kwargs = {
            key: value
            for key, value in {
                "retrieval_confidence": self._retrieval_confidence(eligible),
                "task_type": task_type,
                "tenant_id": tenant_id,
                "request_id": request_id,
            }.items()
            if self._accepts_keyword(generation, key)
        }
        generation_started = time.perf_counter()
        answer_result = generation(query, eligible, **generation_kwargs) if eligible else None
        generation_elapsed_ms = (time.perf_counter() - generation_started) * 1000
        if eligible:
            stage_timings["answer_generation_ms"] = (
                answer_result.latency_ms
                if answer_result is not None and answer_result.latency_ms is not None
                else generation_elapsed_ms
            )
            if answer_result is not None and answer_result.routing_latency_ms is not None:
                stage_timings["model_routing_ms"] = answer_result.routing_latency_ms
        if answer_result is None:
            result = {
                "status": "insufficient_evidence",
                "answer": INSUFFICIENT_EVIDENCE_ANSWER,
                "citations": [],
                "provider": self.answer_provider.name,
                "cache_hit": False,
                "cache_status": cache_status,
                "cache_reason": cache_reason,
                "cache_similarity": None,
                "estimated_savings_usd": 0.0,
                **self._not_required_routing_metadata(request_id, "no_answer_generated"),
                "route": "cheap",
                "escalated": False,
                "cost_usd": None,
                "input_tokens": None,
                "output_tokens": None,
            }
            return self._cache_result(
                result,
                query_vector,
                tenant_id,
                current_version,
                cache_write,
                exact_write,
                query,
                top_k,
                permission_scope,
                cache_status,
                cache_reason,
                bypass_cache,
            )

        citations = [
            {
                "document_id": item.chunk.document_id,
                "chunk_id": item.chunk.chunk_id,
                "source_path": item.chunk.source_path,
                "retrieval_score": item.score,
            }
            for item in eligible
            if item.chunk.chunk_id in answer_result.source_chunk_ids
        ]
        if not citations:
            result = {
                "status": "insufficient_evidence",
                "answer": INSUFFICIENT_EVIDENCE_ANSWER,
                "citations": [],
                "provider": answer_result.provider_name or self.answer_provider.name,
                "model": answer_result.model_name,
                "cache_hit": False,
                "cache_status": cache_status,
                "cache_reason": cache_reason,
                "cache_similarity": None,
                "estimated_savings_usd": 0.0,
                **self._generation_metadata(answer_result, request_id),
                "route": answer_result.route,
                "escalated": answer_result.escalated,
                "cost_usd": answer_result.cost_usd,
                "input_tokens": answer_result.input_tokens,
                "output_tokens": answer_result.output_tokens,
            }
        elif answer_result.confidence < self.confidence_threshold:
            result = {
                "status": "insufficient_evidence",
                "answer": INSUFFICIENT_EVIDENCE_ANSWER,
                "citations": [],
                "provider": answer_result.provider_name or self.answer_provider.name,
                "model": answer_result.model_name,
                **self._generation_metadata(answer_result, request_id),
                "cache_hit": False,
                "cache_status": cache_status,
                "cache_reason": cache_reason,
                "cache_similarity": None,
                "estimated_savings_usd": 0.0,
                "route": answer_result.route,
                "escalated": answer_result.escalated,
                "cost_usd": answer_result.cost_usd,
                "input_tokens": answer_result.input_tokens,
                "output_tokens": answer_result.output_tokens,
            }
        else:
            result = {
                "status": "supported",
                "answer": answer_result.answer,
                "citations": citations,
                "provider": answer_result.provider_name or self.answer_provider.name,
                "model": answer_result.model_name,
                **self._generation_metadata(answer_result, request_id),
                "cache_hit": False,
                "cache_status": cache_status,
                "cache_reason": cache_reason,
                "cache_similarity": None,
                "estimated_savings_usd": 0.0,
                "route": answer_result.route,
                "escalated": answer_result.escalated,
                "cost_usd": answer_result.cost_usd,
                "input_tokens": answer_result.input_tokens,
                "output_tokens": answer_result.output_tokens,
            }
        if include_evaluation_trace:
            result["_evaluation_trace"] = {
                **retrieval_metadata,
                "retrieved_chunks": [
                    {
                        "document_id": item.chunk.document_id,
                        "chunk_id": item.chunk.chunk_id,
                        "text": item.chunk.text,
                        "score": item.score,
                    }
                    for item in eligible
                ],
                "stage_timings_ms": dict(stage_timings),
            }
        return self._cache_result(
            result,
            query_vector,
            tenant_id,
            current_version,
            cache_write,
            exact_write,
            query,
            top_k,
            permission_scope,
            cache_status,
            cache_reason,
            bypass_cache,
        )

    @staticmethod
    def _permission_filter(
        retrieved: Sequence[RetrievedChunk],
        allowed_document_ids: Sequence[str] | None,
    ) -> list[RetrievedChunk]:
        if allowed_document_ids is None:
            return list(retrieved)
        allowed = set(allowed_document_ids)
        return [item for item in retrieved if item.chunk.document_id in allowed]

    def _eligible_chunks(self, retrieved: Sequence[RetrievedChunk]) -> list[RetrievedChunk]:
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

    @staticmethod
    def _cached_result(
        response: dict[str, object],
        cache_status: str,
        tenant_id: str,
        similarity: float | None,
    ) -> dict[str, object]:
        estimated_savings = response.get("estimated_cost_usd", response.get("cost_usd", 0.0))
        if (
            not isinstance(estimated_savings, (int, float))
            or not math.isfinite(estimated_savings)
            or estimated_savings < 0
        ):
            estimated_savings = 0.0
        RagService._log_cache_decision(cache_status, "validated_entry", tenant_id)
        return {
            **response,
            "cache_hit": True,
            "cache_status": cache_status,
            "cache_reason": "validated_entry",
            "cache_similarity": similarity,
            "estimated_savings_usd": float(estimated_savings),
            "cost_usd": 0.0,
            "input_tokens": 0,
            "output_tokens": 0,
            "total_tokens": 0,
            "token_usage_status": "not_required",
            "selected_provider": None,
            "selected_model": None,
            "selected_tier": "not_required",
            "routing_reason": "cache_hit",
            "fallback_applied": False,
            "original_tier": None,
            "final_tier": None,
            "generation_latency_ms": None,
            "estimated_cost_usd": None,
            "cost_status": "not_required",
            "cost_estimation_source": None,
            "routing_status": "not_required",
        }

    @staticmethod
    def _not_required_routing_metadata(request_id: str, reason: str) -> dict[str, object]:
        return {
            "request_id": request_id,
            "selected_provider": None,
            "selected_model": None,
            "selected_tier": "not_required",
            "routing_reason": reason,
            "fallback_applied": False,
            "original_tier": None,
            "final_tier": None,
            "total_tokens": None,
            "token_usage_status": "not_required",
            "generation_latency_ms": None,
            "estimated_cost_usd": None,
            "cost_status": "not_required",
            "cost_estimation_source": None,
            "routing_status": "not_required",
        }

    @staticmethod
    def _generation_metadata(
        result: AnswerResult,
        request_id: str,
    ) -> dict[str, object]:
        input_tokens = result.input_tokens
        output_tokens = result.output_tokens
        total_tokens = (
            input_tokens + output_tokens
            if input_tokens is not None and output_tokens is not None
            else None
        )
        return {
            "request_id": result.request_id or request_id,
            "selected_provider": result.provider_name,
            "selected_model": result.model_name,
            "selected_tier": result.selected_tier,
            "routing_reason": result.routing_reason,
            "fallback_applied": result.fallback_applied,
            "original_tier": result.original_tier,
            "final_tier": result.final_tier,
            "total_tokens": total_tokens,
            "token_usage_status": "actual" if total_tokens is not None else "unknown",
            "generation_latency_ms": result.latency_ms,
            "estimated_cost_usd": result.estimated_cost_usd,
            "cost_status": result.cost_status,
            "cost_estimation_source": result.cost_estimation_source,
            "routing_status": "completed" if result.selected_tier else "not_required",
        }

    @staticmethod
    def _retrieval_confidence(chunks: Sequence[RetrievedChunk]) -> float:
        scores = [
            item.dense_score if item.dense_score is not None else item.score for item in chunks[:3]
        ]
        finite_scores = [max(0.0, min(1.0, score)) for score in scores if math.isfinite(score)]
        return max(finite_scores, default=0.0)

    def retrieve_for_evaluation(
        self,
        query: str,
        top_k: int,
        tenant_id: str,
        *,
        allowed_document_ids: Sequence[str] | None = None,
        conversation_context: Sequence[dict[str, str]] = (),
        use_intelligence: bool,
    ) -> tuple[list[RetrievedChunk], dict[str, object]]:
        """Return ranked, permission-filtered context without generating an answer."""
        with self.tenant_corpus_lock(tenant_id):
            current_version = getattr(
                self.vector_store, "current_corpus_version", lambda _tenant: None
            )(tenant_id)
            started = time.perf_counter()
            query_vector = self.embedder.embed_query(query)
            stage_timings: dict[str, float] = {
                "query_embedding_ms": (time.perf_counter() - started) * 1000
            }
            effective_top_k = (
                adaptive_retrieval_depth(query, top_k)
                if use_intelligence and self.adaptive_top_k_enabled
                else top_k
            )
            rewritten_query = (
                rewrite_query(query, conversation_context)
                if use_intelligence and self.query_rewriting_enabled
                else query
            )
            search_queries = (
                generate_search_queries(
                    rewritten_query,
                    max_queries=self.multi_query_max_queries,
                )
                if use_intelligence and self.multi_query_retrieval_enabled
                else [rewritten_query]
            )
            candidate_limit = effective_top_k * self.retrieval_candidate_multiplier
            dense_search = self.vector_store.search
            supports_document_scope = self._accepts_keyword(dense_search, "allowed_document_ids")
            if allowed_document_ids is not None and not supports_document_scope:
                raise RuntimeError(
                    "The configured vector store cannot enforce document-level retrieval permissions."
                )
            keyword_search = getattr(self.vector_store, "search_keyword", None)
            if (
                keyword_search is not None
                and allowed_document_ids is not None
                and not self._accepts_keyword(keyword_search, "allowed_document_ids")
            ):
                raise RuntimeError(
                    "The configured keyword retriever cannot enforce document-level retrieval permissions."
                )
            search_kwargs: dict[str, object] = {
                "tenant_id": tenant_id,
                "corpus_version": current_version,
            }
            if supports_document_scope:
                search_kwargs["allowed_document_ids"] = allowed_document_ids
            keyword_kwargs: dict[str, object] = {
                "tenant_id": tenant_id,
                "corpus_version": current_version,
            }
            if keyword_search is not None and self._accepts_keyword(
                keyword_search, "allowed_document_ids"
            ):
                keyword_kwargs["allowed_document_ids"] = allowed_document_ids

            def retrieve_lists(depth: int):
                dense_lists = []
                keyword_lists = []
                for search_query in search_queries:
                    vector = (
                        query_vector
                        if search_query == query
                        else self.embedder.embed_query(search_query)
                    )
                    started = time.perf_counter()
                    dense_lists.append(dense_search(vector, depth, **search_kwargs))
                    stage_timings["dense_retrieval_ms"] = (
                        stage_timings.get("dense_retrieval_ms", 0.0)
                        + (time.perf_counter() - started) * 1000
                    )
                    if keyword_search is not None:
                        started = time.perf_counter()
                        keyword_lists.append(keyword_search(search_query, depth, **keyword_kwargs))
                        stage_timings["bm25_retrieval_ms"] = (
                            stage_timings.get("bm25_retrieval_ms", 0.0)
                            + (time.perf_counter() - started) * 1000
                        )
                return dense_lists, keyword_lists

            dense_lists, keyword_lists = retrieve_lists(candidate_limit)
            started = time.perf_counter()
            retrieved = reciprocal_rank_fusion_many(
                [*dense_lists, *keyword_lists],
                limit=candidate_limit,
                rank_constant=self.rrf_rank_constant,
            )
            stage_timings["fusion_ms"] = (time.perf_counter() - started) * 1000
            retrieved = self._permission_filter(retrieved, allowed_document_ids)
            eligible = self._eligible_chunks(retrieved)
            best_dense_score = max((item.dense_score or 0.0 for item in retrieved), default=0.0)
            has_keyword_match = any((item.keyword_score or 0.0) > 0 for item in retrieved)
            expanded = bool(
                use_intelligence
                and self.adaptive_top_k_enabled
                and effective_top_k < top_k
                and best_dense_score < max(self.min_retrieval_score, 0.35)
                and not has_keyword_match
            )
            if expanded:
                effective_top_k = top_k
                candidate_limit = effective_top_k * self.retrieval_candidate_multiplier
                dense_lists, keyword_lists = retrieve_lists(candidate_limit)
                started = time.perf_counter()
                retrieved = reciprocal_rank_fusion_many(
                    [*dense_lists, *keyword_lists],
                    limit=candidate_limit,
                    rank_constant=self.rrf_rank_constant,
                )
                stage_timings["fusion_ms"] += (time.perf_counter() - started) * 1000
                retrieved = self._permission_filter(retrieved, allowed_document_ids)
            if self.reranker is not None:
                started = time.perf_counter()
                retrieved = self.reranker.rerank(query, retrieved)
                stage_timings["reranking_ms"] = (time.perf_counter() - started) * 1000
            eligible = self._eligible_chunks(retrieved)[:effective_top_k]
            if use_intelligence and self.contextual_compression_enabled:
                started = time.perf_counter()
                eligible = compress_retrieved_chunks(rewritten_query, eligible)
                stage_timings["contextual_compression_ms"] = (time.perf_counter() - started) * 1000
            stage_timings["retrieval_pipeline_ms"] = (
                stage_timings.get("dense_retrieval_ms", 0.0)
                + stage_timings.get("bm25_retrieval_ms", 0.0)
                + stage_timings.get("fusion_ms", 0.0)
                + stage_timings.get("reranking_ms", 0.0)
                + stage_timings.get("contextual_compression_ms", 0.0)
            )
            return eligible, {
                "retrieval_query_count": len(search_queries),
                "retrieval_query_token_count": sum(
                    self._query_token_count(item) for item in search_queries
                ),
                "selected_top_k": effective_top_k,
                "candidate_depth": candidate_limit,
                "adaptive_expanded_for_weak_evidence": expanded,
                "stage_timings_ms": stage_timings,
            }

    def _query_token_count(self, query: str) -> int:
        return len(
            self.embedder.tokenizer.encode(
                query,
                add_special_tokens=False,
                truncation=False,
            )
        )

    @staticmethod
    def _log_cache_decision(status: str, reason: str, tenant_id: str) -> None:
        tenant_fingerprint = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:12]
        logger.info(
            "Cache decision status=%s reason=%s tenant_fingerprint=%s",
            status,
            reason,
            tenant_fingerprint,
        )

    def invalidate_tenant(self, tenant_id: str) -> None:
        with self.tenant_corpus_lock(tenant_id):
            self._invalidated_tenants.add(tenant_id)
            self._indexed_document_counts.pop(tenant_id, None)
            invalidate = getattr(self.vector_store, "invalidate_tenant", None)
            if invalidate is not None:
                invalidate(tenant_id)

    def invalidate_cache(self, tenant_id: str) -> None:
        with self.tenant_corpus_lock(tenant_id):
            invalidate = getattr(self.vector_store, "invalidate_cache", None)
            if invalidate is not None:
                invalidate(tenant_id)

    def chunk_count(self, tenant_id: str) -> int:
        # Lock-free so dashboards stay responsive while an answer is being generated.
        version = getattr(self.vector_store, "current_corpus_version", lambda _tenant: None)(
            tenant_id
        )
        count = getattr(self.vector_store, "chunk_count", None)
        return count(tenant_id, version) if count is not None else 0

    def document_count(self, tenant_id: str) -> int:
        version = getattr(self.vector_store, "current_corpus_version", lambda _tenant: None)(
            tenant_id
        )
        if not version:
            return 0
        cached = self._indexed_document_counts.get(tenant_id)
        if cached and cached[0] == version:
            return cached[1]
        count = getattr(self.vector_store, "document_count", None)
        return count(tenant_id, version) if count is not None else 0

    def _cache_result(
        self,
        result: dict[str, object],
        vector: Sequence[float],
        tenant_id: str,
        corpus_version: str | None,
        cache_write,
        exact_write,
        query: str,
        top_k: int,
        permission_scope: str,
        cache_status: str,
        cache_reason: str,
        bypass_cache: bool,
    ) -> dict[str, object]:
        result.update(
            {
                "cache_status": cache_status,
                "cache_reason": cache_reason,
                "cache_similarity": None,
                "estimated_savings_usd": 0.0,
            }
        )
        if (
            bypass_cache
            or not self.semantic_cache_enabled
            or not corpus_version
            or result.get("status") != "supported"
        ):
            return result
        cache_kwargs = (
            {
                key: value
                for key, value in {
                    "permission_scope": permission_scope,
                    "top_k": top_k,
                }.items()
                if self._accepts_keyword(cache_write, key)
            }
            if cache_write is not None
            else {}
        )
        if cache_write is not None:
            try:
                cache_write(
                    vector,
                    result,
                    tenant_id,
                    corpus_version,
                    self.cache_ttl_seconds,
                    **cache_kwargs,
                )
            except _CACHE_ERRORS as exc:
                logger.warning("Semantic cache write unavailable (%s).", type(exc).__name__)
        if exact_write is not None:
            exact_kwargs = {
                key: value
                for key, value in {
                    "permission_scope": permission_scope,
                    "top_k": top_k,
                }.items()
                if self._accepts_keyword(exact_write, key)
            }
            try:
                exact_write(
                    query,
                    vector,
                    result,
                    tenant_id,
                    corpus_version,
                    self.cache_ttl_seconds,
                    **exact_kwargs,
                )
            except _CACHE_ERRORS as exc:
                logger.warning("Exact cache write unavailable (%s).", type(exc).__name__)
        return result

    @staticmethod
    def _corpus_version(documents: Sequence[LoadedDocument]) -> str:
        digest = hashlib.sha256()
        for document in sorted(documents, key=lambda item: item.source_path):
            digest.update(document.source_path.encode("utf-8"))
            digest.update(b"\0")
            digest.update(document.text.encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()
