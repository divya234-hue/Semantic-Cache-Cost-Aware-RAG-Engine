"""RAG orchestration: ingestion, cached question answering and tenant-level consistency.

The pieces live in their own modules:
  rag_cache.py           exact + semantic cache lookups and writes
  retrieval_pipeline.py  the one retrieval path used by ask() and retrieve_for_evaluation()
  rag_responses.py       the response dictionaries (API field names)
This module owns the tenant locks, the cache-generation counter and the re-validation that lets
answers be generated without holding a lock.
"""

import hashlib
import logging
import threading
import time
import uuid
import weakref
from collections.abc import Callable, Iterator, Sequence
from contextlib import contextmanager
from dataclasses import dataclass
from typing import Protocol

from backend.app.models.domain import (
    AnswerResult,
    DocumentChunk,
    LoadedDocument,
    RetrievedChunk,
)
from backend.app.services.answerability import missing_terms
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader, NoDocumentsFoundError
from backend.app.services.optional_kwargs import accepts_keyword, supported_kwargs
from backend.app.services.rag_cache import AnswerCache, log_cache_decision
from backend.app.services.rag_responses import (
    INSUFFICIENT_EVIDENCE_ANSWER,
    cached_result,
    corpus_changed_result,
    evaluation_trace,
    generated_result,
    no_answer_result,
)
from backend.app.services.retrieval import Reranker
from backend.app.services.retrieval_pipeline import (
    CandidateSet,
    RetrievalPipeline,
    RetrievalPlan,
    retrieval_confidence,
)

__all__ = [
    "INSUFFICIENT_EVIDENCE_ANSWER",
    "ConcurrentUpdateError",
    "PermissionRefresher",
    "RagService",
]

logger = logging.getLogger(__name__)

# One retry when the corpus or permissions change while an answer is being generated.
_MAX_ASK_ATTEMPTS = 2

# Returns the caller's current (allowed_document_ids, permission_scope).
PermissionRefresher = Callable[[], tuple[Sequence[str] | None, str]]


class ConcurrentUpdateError(RuntimeError):
    """The documents or permissions kept changing while an answer was generated; retry later."""


@dataclass
class _PreparedAsk:
    """State captured under the tenant lock and carried into generation."""

    query: str
    top_k: int
    allowed_document_ids: Sequence[str] | None
    permission_scope: str
    bypass_cache: bool
    cache_status: str
    cache_reason: str
    current_version: str | None
    cache_generation: int
    query_vector: Sequence[float]
    plan: RetrievalPlan
    candidates: CandidateSet
    compression_input_count: int = 0
    missing_terms: tuple[str, ...] = ()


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
        answerability_check_enabled: bool = False,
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
        # Refuse before any model call when the question names a year or identifier that
        # no retrieved chunk mentions (see answerability.py).
        self.answerability_check_enabled = answerability_check_enabled
        self._tenant_locks: weakref.WeakValueDictionary[str, threading.RLock] = (
            weakref.WeakValueDictionary()
        )
        self._tenant_locks_guard = threading.Lock()
        self._invalidated_tenants: set[str] = set()
        # Bumped whenever cached answers stop being valid, including permission changes and
        # manual invalidation that leave the corpus version unchanged.
        self._cache_generations: dict[str, int] = {}
        self._indexed_document_counts: dict[str, tuple[str, int]] = {}

    # Built per call from the current attributes, which callers may change after construction.
    def _pipeline(self) -> RetrievalPipeline:
        return RetrievalPipeline(
            embedder=self.embedder,
            vector_store=self.vector_store,
            reranker=self.reranker,
            min_retrieval_score=self.min_retrieval_score,
            candidate_multiplier=self.retrieval_candidate_multiplier,
            rrf_rank_constant=self.rrf_rank_constant,
            query_rewriting_enabled=self.query_rewriting_enabled,
            multi_query_retrieval_enabled=self.multi_query_retrieval_enabled,
            adaptive_top_k_enabled=self.adaptive_top_k_enabled,
            contextual_compression_enabled=self.contextual_compression_enabled,
            multi_query_max_queries=self.multi_query_max_queries,
        )

    def _cache(self) -> AnswerCache:
        return AnswerCache(
            self.vector_store,
            enabled=self.semantic_cache_enabled,
            threshold=self.cache_threshold,
            ttl_seconds=self.cache_ttl_seconds,
        )

    def _use_intelligence(self, override: bool | None) -> bool:
        return self.retrieval_intelligence_enabled if override is None else override

    def _current_version(self, tenant_id: str) -> str | None:
        return getattr(self.vector_store, "current_corpus_version", lambda _tenant: None)(
            tenant_id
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

    def _bump_cache_generation(self, tenant_id: str) -> None:
        """Call with the tenant lock held."""
        self._cache_generations[tenant_id] = self._cache_generations.get(tenant_id, 0) + 1

    def cache_generation(self, tenant_id: str) -> int:
        return self._cache_generations.get(tenant_id, 0)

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
            self._bump_cache_generation(tenant_id)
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
        refresh_permissions: PermissionRefresher | None = None,
    ) -> dict[str, object]:
        """Answer a question without holding the tenant lock while the model generates.

        Cache lookup and retrieval run under the tenant lock. Reranking and generation run
        outside it, so one tenant's questions do not queue behind each other's model calls.
        The lock is then taken again to check that neither the corpus nor the cache generation
        changed before the answer is returned or cached. `refresh_permissions` re-reads the
        caller's document permissions when they may have changed in the meantime.
        """
        request_id = request_id or uuid.uuid4().hex
        for attempt in range(_MAX_ASK_ATTEMPTS):
            stage_timings: dict[str, float] = {}
            result = self._ask_once(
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
                refresh_permissions,
            )
            if result is not None:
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
            logger.info(
                "Corpus or permissions changed during generation (attempt %d); retrying.",
                attempt + 1,
            )
            if refresh_permissions is not None:
                allowed_document_ids, permission_scope = refresh_permissions()
        raise ConcurrentUpdateError(
            "The documents or permissions changed while the answer was being generated."
        )

    def _ask_once(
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
        refresh_permissions: PermissionRefresher | None,
    ) -> dict[str, object] | None:
        """One attempt. Returns None when the answer must be regenerated."""
        with self.tenant_corpus_lock(tenant_id):
            prepared = self._prepare_locked(
                query,
                top_k,
                tenant_id,
                allowed_document_ids,
                permission_scope,
                bypass_cache,
                request_id,
                stage_timings,
                conversation_context,
                retrieval_intelligence_override,
            )
        if isinstance(prepared, dict):
            return prepared
        eligible, answer_result = self._rank_and_generate(
            prepared, task_type, tenant_id, request_id, stage_timings
        )
        with self.tenant_corpus_lock(tenant_id):
            decision = self._revalidate_locked(
                prepared,
                tenant_id,
                eligible,
                answer_result,
                refresh_permissions,
            )
            if decision == "retry":
                return None
            if decision == "skip_cache":
                prepared.bypass_cache = True
                prepared.cache_reason = "invalidated_during_generation"
                log_cache_decision(prepared.cache_status, prepared.cache_reason, tenant_id)
            return self._build_result_locked(
                prepared,
                eligible,
                answer_result,
                tenant_id,
                request_id,
                stage_timings,
                include_evaluation_trace,
            )

    def _prepare_locked(
        self,
        query: str,
        top_k: int,
        tenant_id: str,
        allowed_document_ids: Sequence[str] | None,
        permission_scope: str,
        bypass_cache: bool,
        request_id: str,
        stage_timings: dict[str, float],
        conversation_context: Sequence[dict[str, str]],
        retrieval_intelligence_override: bool | None,
    ) -> "dict[str, object] | _PreparedAsk":
        """Cache lookup and retrieval. Returns a final result or the state for generation."""
        stage_timings["_started"] = time.perf_counter()
        cache_lookup_started = time.perf_counter()

        def lookup_finished() -> None:
            stage_timings["cache_lookup_ms"] = (time.perf_counter() - cache_lookup_started) * 1000

        if tenant_id in self._invalidated_tenants:
            result = corpus_changed_result(self.answer_provider.name, request_id)
            lookup_finished()
            log_cache_decision("invalidated", "corpus_changed", tenant_id)
            return result
        current_version = self._current_version(tenant_id)
        cache = self._cache()
        pipeline = self._pipeline()
        plan = pipeline.plan(
            query, top_k, conversation_context, self._use_intelligence(retrieval_intelligence_override)
        )
        cache_reason = "cache_disabled" if not self.semantic_cache_enabled else "not_found"
        if bypass_cache:
            cache_reason = "request_bypass"
        elif plan.follow_up_context or plan.rewritten_query != query:
            # The answer depends on this conversation, so its wording alone is not a safe cache
            # key, and an answer built from one user's conversation must not reach another's.
            bypass_cache = True
            cache_reason = "conversation_context"
        cache_status = "bypassed" if bypass_cache else "miss"
        lookups_enabled = not bypass_cache and self.semantic_cache_enabled and current_version
        cache_allowed = bool(lookups_enabled) and cache.permissions_enforceable(
            allowed_document_ids
        )
        if lookups_enabled and not cache_allowed:
            cache_reason = "permission_validation_unavailable"
        lookup_scope = {
            "permission_scope": permission_scope,
            "top_k": top_k,
            "allowed_document_ids": allowed_document_ids,
        }
        if cache_allowed:
            response, reason = cache.lookup_exact(query, tenant_id, current_version, **lookup_scope)
            cache_reason = reason or cache_reason
            if response is not None:
                result = cached_result(response, "exact_hit", tenant_id, None)
                result["request_id"] = request_id
                lookup_finished()
                return result

        embedding_started = time.perf_counter()
        query_vector = self.embedder.embed_query(query)
        stage_timings["query_embedding_ms"] = (time.perf_counter() - embedding_started) * 1000
        if cache_allowed and cache.has_semantic_lookup:
            cached, reason = cache.lookup_semantic(
                query_vector, query, tenant_id, current_version, **lookup_scope
            )
            cache_reason = reason or cache_reason
            if cached is not None:
                response, similarity = cached
                result = cached_result(response, "semantic_hit", tenant_id, similarity)
                result["request_id"] = request_id
                lookup_finished()
                return result
        elif not bypass_cache and not self.semantic_cache_enabled:
            cache_reason = "cache_disabled"
        lookup_finished()
        log_cache_decision(cache_status, cache_reason, tenant_id)

        candidates = pipeline.candidates(
            plan,
            query,
            query_vector,
            top_k,
            tenant_id,
            current_version,
            allowed_document_ids,
            stage_timings,
        )
        return _PreparedAsk(
            query=query,
            top_k=top_k,
            allowed_document_ids=allowed_document_ids,
            permission_scope=permission_scope,
            bypass_cache=bypass_cache,
            cache_status=cache_status,
            cache_reason=cache_reason,
            current_version=current_version,
            cache_generation=self._cache_generations.get(tenant_id, 0),
            query_vector=query_vector,
            plan=plan,
            candidates=candidates,
        )

    def _rank_and_generate(
        self,
        prepared: "_PreparedAsk",
        task_type: str,
        tenant_id: str,
        request_id: str,
        stage_timings: dict[str, float],
    ) -> tuple[list[RetrievedChunk], AnswerResult | None]:
        """Rerank, compress and generate. Runs without the tenant lock."""
        eligible, prepared.compression_input_count = self._pipeline().finalize(
            prepared.query, prepared.plan, prepared.candidates, stage_timings
        )
        if eligible and self.answerability_check_enabled:
            # Check the uncompressed chunks: compression may drop the sentence with the year.
            original_text = {
                item.chunk.chunk_id: item.chunk.text for item in prepared.candidates.retrieved
            }
            prepared.missing_terms = missing_terms(
                prepared.query,
                (original_text.get(item.chunk.chunk_id, item.chunk.text) for item in eligible),
            )
            if prepared.missing_terms:
                return eligible, None
        generation = self.answer_provider.generate
        generation_kwargs = supported_kwargs(
            generation,
            retrieval_confidence=retrieval_confidence(eligible),
            task_type=task_type,
            tenant_id=tenant_id,
            request_id=request_id,
        )
        if prepared.plan.follow_up_context:
            generation_kwargs.update(
                supported_kwargs(
                    generation, conversation_context=prepared.plan.follow_up_context
                )
            )
        generation_started = time.perf_counter()
        answer_result = (
            generation(prepared.query, eligible, **generation_kwargs) if eligible else None
        )
        generation_elapsed_ms = (time.perf_counter() - generation_started) * 1000
        if eligible:
            stage_timings["answer_generation_ms"] = (
                answer_result.latency_ms
                if answer_result is not None and answer_result.latency_ms is not None
                else generation_elapsed_ms
            )
            if answer_result is not None and answer_result.routing_latency_ms is not None:
                stage_timings["model_routing_ms"] = answer_result.routing_latency_ms
        return eligible, answer_result

    def _revalidate_locked(
        self,
        prepared: "_PreparedAsk",
        tenant_id: str,
        eligible: Sequence[RetrievedChunk],
        answer_result: AnswerResult | None,
        refresh_permissions: PermissionRefresher | None,
    ) -> str:
        """Decide whether a generated answer may still be returned and cached.

        Returns "valid", "skip_cache" (return it but do not cache it) or "retry".
        """
        if answer_result is None:
            # Nothing from the documents reaches the caller, so there is nothing to protect.
            return "valid"
        current_version = self._current_version(tenant_id)
        if tenant_id in self._invalidated_tenants or current_version != prepared.current_version:
            return "retry"
        if self._cache_generations.get(tenant_id, 0) == prepared.cache_generation:
            return "valid"
        if refresh_permissions is None:
            # The caller's permission set is authoritative; only the cache entry is unsafe.
            return "skip_cache"
        refreshed_document_ids, _scope = refresh_permissions()
        if refreshed_document_ids is not None and not {
            item.chunk.document_id for item in eligible
        }.issubset(refreshed_document_ids):
            return "retry"
        return "skip_cache"

    def _build_result_locked(
        self,
        prepared: "_PreparedAsk",
        eligible: list[RetrievedChunk],
        answer_result: AnswerResult | None,
        tenant_id: str,
        request_id: str,
        stage_timings: dict[str, float],
        include_evaluation_trace: bool,
    ) -> dict[str, object]:
        if answer_result is None:
            result = no_answer_result(
                self.answer_provider.name,
                prepared.cache_status,
                prepared.cache_reason,
                request_id,
                reason=(
                    "question_terms_not_in_evidence"
                    if prepared.missing_terms
                    else "no_answer_generated"
                ),
            )
            return self._finish(result, prepared, tenant_id)
        result = generated_result(
            answer_result,
            eligible,
            default_provider=self.answer_provider.name,
            confidence_threshold=self.confidence_threshold,
            cache_status=prepared.cache_status,
            cache_reason=prepared.cache_reason,
            request_id=request_id,
        )
        if include_evaluation_trace:
            plan, candidates = prepared.plan, prepared.candidates
            retrieval_metadata = {
                "retrieval_query_count": len(plan.search_queries),
                "retrieval_query_token_count": self._pipeline().query_token_count(
                    prepared.query, plan.search_queries
                ),
                "selected_top_k": candidates.effective_top_k,
                "candidate_depth": candidates.candidate_limit,
                "retrieval_intelligence_enabled": plan.use_intelligence,
                "adaptive_expanded_for_weak_evidence": candidates.adaptive_expanded,
                "compression_input_chunks": prepared.compression_input_count,
                "compression_output_chunks": len(eligible),
            }
            result["_evaluation_trace"] = evaluation_trace(
                retrieval_metadata, eligible, stage_timings
            )
        return self._finish(result, prepared, tenant_id)

    def _finish(
        self, result: dict[str, object], prepared: "_PreparedAsk", tenant_id: str
    ) -> dict[str, object]:
        """Set the final cache fields and store supported answers unless caching is off."""
        result.update(
            {
                "cache_status": prepared.cache_status,
                "cache_reason": prepared.cache_reason,
                "cache_similarity": None,
                "estimated_savings_usd": 0.0,
            }
        )
        if (
            not prepared.bypass_cache
            and self.semantic_cache_enabled
            and prepared.current_version
            and result.get("status") == "supported"
        ):
            self._cache().store(
                result,
                prepared.query_vector,
                tenant_id,
                prepared.current_version,
                query=prepared.query,
                top_k=prepared.top_k,
                permission_scope=prepared.permission_scope,
            )
        return result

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
        """Return ranked, permission-filtered context without generating an answer.

        Uses the same RetrievalPipeline as ask(), entirely under the tenant lock.
        """
        with self.tenant_corpus_lock(tenant_id):
            current_version = self._current_version(tenant_id)
            pipeline = self._pipeline()
            started = time.perf_counter()
            query_vector = self.embedder.embed_query(query)
            stage_timings: dict[str, float] = {
                "query_embedding_ms": (time.perf_counter() - started) * 1000
            }
            plan = pipeline.plan(query, top_k, conversation_context, use_intelligence)
            candidates = pipeline.candidates(
                plan,
                query,
                query_vector,
                top_k,
                tenant_id,
                current_version,
                allowed_document_ids,
                stage_timings,
            )
            eligible, _compression_input = pipeline.finalize(
                query, plan, candidates, stage_timings
            )
            return eligible, {
                "retrieval_query_count": len(plan.search_queries),
                "retrieval_query_token_count": pipeline.query_token_count(
                    query, plan.search_queries
                ),
                "selected_top_k": candidates.effective_top_k,
                "candidate_depth": candidates.candidate_limit,
                "adaptive_expanded_for_weak_evidence": candidates.adaptive_expanded,
                "stage_timings_ms": stage_timings,
            }

    # Kept for callers that used these helpers before the split.
    _accepts_keyword = staticmethod(accepts_keyword)
    _log_cache_decision = staticmethod(log_cache_decision)

    def invalidate_tenant(self, tenant_id: str) -> None:
        with self.tenant_corpus_lock(tenant_id):
            self._bump_cache_generation(tenant_id)
            self._invalidated_tenants.add(tenant_id)
            self._indexed_document_counts.pop(tenant_id, None)
            invalidate = getattr(self.vector_store, "invalidate_tenant", None)
            if invalidate is not None:
                invalidate(tenant_id)

    def invalidate_cache(self, tenant_id: str) -> None:
        with self.tenant_corpus_lock(tenant_id):
            self._bump_cache_generation(tenant_id)
            invalidate = getattr(self.vector_store, "invalidate_cache", None)
            if invalidate is not None:
                invalidate(tenant_id)

    def chunk_count(self, tenant_id: str) -> int:
        # Lock-free so dashboards stay responsive while an answer is being generated.
        version = self._current_version(tenant_id)
        count = getattr(self.vector_store, "chunk_count", None)
        return count(tenant_id, version) if count is not None else 0

    def document_count(self, tenant_id: str) -> int:
        version = self._current_version(tenant_id)
        if not version:
            return 0
        cached = self._indexed_document_counts.get(tenant_id)
        if cached and cached[0] == version:
            return cached[1]
        count = getattr(self.vector_store, "document_count", None)
        return count(tenant_id, version) if count is not None else 0

    @staticmethod
    def _corpus_version(documents: Sequence[LoadedDocument]) -> str:
        digest = hashlib.sha256()
        for document in sorted(documents, key=lambda item: item.source_path):
            digest.update(document.source_path.encode("utf-8"))
            digest.update(b"\0")
            digest.update(document.text.encode("utf-8"))
            digest.update(b"\0")
        return digest.hexdigest()
