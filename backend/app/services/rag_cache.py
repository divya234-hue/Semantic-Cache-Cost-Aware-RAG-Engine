"""Exact and semantic answer cache for RagService: lookups, writes and decision logging."""

from __future__ import annotations

import hashlib
import logging
from collections.abc import Sequence
from typing import Any

from qdrant_client.http.exceptions import (
    ApiException,
    ResponseHandlingException,
    UnexpectedResponse,
)

from backend.app.services.optional_kwargs import accepts_keyword, supported_kwargs

# Same logger name as before the split, so existing log configuration keeps applying.
logger = logging.getLogger("backend.app.services.rag_service")

CACHE_ERRORS = (
    ApiException,
    OSError,
    ResponseHandlingException,
    RuntimeError,
    UnexpectedResponse,
    ValueError,
)


def log_cache_decision(status: str, reason: str, tenant_id: str) -> None:
    tenant_fingerprint = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:12]
    logger.info(
        "Cache decision status=%s reason=%s tenant_fingerprint=%s",
        status,
        reason,
        tenant_fingerprint,
    )


class AnswerCache:
    """Wraps the vector store's optional cache methods; a store may implement any subset."""

    def __init__(
        self,
        vector_store: Any,
        *,
        enabled: bool,
        threshold: float,
        ttl_seconds: int,
    ) -> None:
        self.enabled = enabled
        self.threshold = threshold
        self.ttl_seconds = ttl_seconds
        self._semantic_lookup = getattr(vector_store, "search_cache", None)
        self._guarded_lookup = getattr(vector_store, "search_cache_guarded", None)
        self._exact_lookup = getattr(vector_store, "search_exact_cache", None)
        self._semantic_write = getattr(vector_store, "upsert_cache", None)
        self._exact_write = getattr(vector_store, "upsert_exact_cache", None)

    @property
    def has_semantic_lookup(self) -> bool:
        return self._semantic_lookup is not None

    def permissions_enforceable(self, allowed_document_ids: Sequence[str] | None) -> bool:
        """A lookup is only safe if the store can filter by permission scope and documents."""
        lookups = [f for f in (self._exact_lookup, self._semantic_lookup) if f is not None]
        if any(not accepts_keyword(f, "permission_scope") for f in lookups):
            return False
        return allowed_document_ids is None or all(
            accepts_keyword(f, "allowed_document_ids") for f in lookups
        )

    def lookup_exact(
        self,
        query: str,
        tenant_id: str,
        corpus_version: str,
        *,
        permission_scope: str,
        top_k: int,
        allowed_document_ids: Sequence[str] | None,
    ) -> tuple[dict[str, object] | None, str | None]:
        """(cached response or None, cache reason override or None)."""
        if self._exact_lookup is None:
            return None, None
        try:
            cached = self._exact_lookup(
                query,
                tenant_id,
                corpus_version,
                **supported_kwargs(
                    self._exact_lookup,
                    permission_scope=permission_scope,
                    top_k=top_k,
                    allowed_document_ids=allowed_document_ids,
                ),
            )
        except CACHE_ERRORS as exc:
            logger.warning(
                "Exact cache lookup unavailable (%s); continuing without cache.",
                type(exc).__name__,
            )
            return None, "lookup_unavailable"
        if cached is None:
            return None, None
        response, _score = cached
        return response, None

    def lookup_semantic(
        self,
        vector: Sequence[float],
        query: str,
        tenant_id: str,
        corpus_version: str,
        *,
        permission_scope: str,
        top_k: int,
        allowed_document_ids: Sequence[str] | None,
    ) -> tuple[tuple[dict[str, object], float] | None, str | None]:
        """((response, similarity) or None, cache reason override or None)."""
        if self._semantic_lookup is None:
            return None, None
        kwargs = supported_kwargs(
            self._semantic_lookup,
            permission_scope=permission_scope,
            top_k=top_k,
            allowed_document_ids=allowed_document_ids,
        )
        try:
            if self._guarded_lookup is not None:
                lookup = self._guarded_lookup(
                    vector, tenant_id, corpus_version, self.threshold, query=query, **kwargs
                )
                if lookup.response is not None:
                    return (lookup.response, lookup.similarity), None
                return None, "semantic_guard_rejected" if lookup.guard_rejections else None
            cached = self._semantic_lookup(
                vector, tenant_id, corpus_version, self.threshold, **kwargs
            )
        except CACHE_ERRORS as exc:
            logger.warning("Semantic cache lookup unavailable (%s).", type(exc).__name__)
            return None, "lookup_unavailable"
        return cached, None

    def store(
        self,
        result: dict[str, object],
        vector: Sequence[float],
        tenant_id: str,
        corpus_version: str,
        *,
        query: str,
        top_k: int,
        permission_scope: str,
    ) -> None:
        """Write a supported answer to both caches; a failing write never fails the request."""
        if self._semantic_write is not None:
            try:
                self._semantic_write(
                    vector,
                    result,
                    tenant_id,
                    corpus_version,
                    self.ttl_seconds,
                    **supported_kwargs(
                        self._semantic_write,
                        permission_scope=permission_scope,
                        top_k=top_k,
                        query=query,
                    ),
                )
            except CACHE_ERRORS as exc:
                logger.warning("Semantic cache write unavailable (%s).", type(exc).__name__)
        if self._exact_write is not None:
            try:
                self._exact_write(
                    query,
                    vector,
                    result,
                    tenant_id,
                    corpus_version,
                    self.ttl_seconds,
                    **supported_kwargs(
                        self._exact_write, permission_scope=permission_scope, top_k=top_k
                    ),
                )
            except CACHE_ERRORS as exc:
                logger.warning("Exact cache write unavailable (%s).", type(exc).__name__)
