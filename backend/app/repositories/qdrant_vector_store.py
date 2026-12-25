import hashlib
import math
import threading
import time
import uuid
from collections.abc import Iterator, Sequence
from typing import Any

from qdrant_client import QdrantClient, models

from backend.app.models.domain import DocumentChunk, RetrievedChunk
from backend.app.services.retrieval import bm25_rank
from backend.app.services.semantic_guard import (
    SemanticCacheLookup,
    compare_queries,
    normalize_query,
)


class _SynchronizedClient:
    """Serialize calls to embedded Qdrant, whose in-process storage is not thread-safe.

    Tenants only lock their own corpus, so without this a write by one tenant can corrupt a
    concurrent read or write by another.
    """

    def __init__(self, client: QdrantClient) -> None:
        self._client = client
        self._lock = threading.RLock()

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._client, name)
        if not callable(attribute):
            return attribute

        def synchronized(*args: Any, **kwargs: Any) -> Any:
            with self._lock:
                return attribute(*args, **kwargs)

        return synchronized


class QdrantVectorStore:
    def __init__(
        self,
        path: str | None,
        collection_name: str,
        vector_size: int,
        url: str | None = None,
        api_key: str | None = None,
        cache_collection_name: str | None = None,
    ) -> None:
        if url:
            self.client = QdrantClient(url=url, api_key=api_key)
        elif path:
            self.client = _SynchronizedClient(QdrantClient(path=path))
        else:
            raise ValueError("Either a local Qdrant path or a remote Qdrant URL is required.")
        self.collection_name = collection_name
        self.vector_size = vector_size
        self.cache_collection_name = cache_collection_name or f"{collection_name}_cache"
        self._current_corpus_versions: dict[str, str] = {}
        self._collection_creation_lock = threading.Lock()

    def _ensure_collection(self, collection_name: str) -> None:
        with self._collection_creation_lock:
            if not self.client.collection_exists(collection_name):
                self.client.create_collection(
                    collection_name=collection_name,
                    vectors_config=models.VectorParams(
                        size=self.vector_size,
                        distance=models.Distance.COSINE,
                    ),
                )

    @property
    def _current_corpus_version(self) -> str | None:
        return self.current_corpus_version("tenant-default")

    def upsert_corpus(
        self,
        chunks: Sequence[DocumentChunk],
        vectors: Sequence[Sequence[float]],
        corpus_version: str,
        tenant_id: str = "tenant-default",
    ) -> None:
        if len(chunks) != len(vectors):
            raise ValueError("Each document chunk must have exactly one embedding.")
        self._ensure_collection(self.collection_name)

        indexed_at = time.time_ns()
        points = [
            models.PointStruct(
                id=str(uuid.uuid5(uuid.NAMESPACE_URL, f"{tenant_id}:{chunk.chunk_id}")),
                vector=list(vector),
                payload={
                    "document_id": chunk.document_id,
                    "chunk_id": chunk.chunk_id,
                    "source_path": chunk.source_path,
                    "corpus_version": chunk.corpus_version,
                    "text": chunk.text,
                    "token_count": chunk.token_count,
                    "tenant_id": tenant_id,
                    "indexed_at": indexed_at,
                },
            )
            for chunk, vector in zip(chunks, vectors, strict=True)
        ]
        self.client.upsert(
            collection_name=self.collection_name,
            points=points,
            wait=True,
        )
        self.client.delete(
            collection_name=self.collection_name,
            points_selector=models.Filter(
                must=[
                    models.FieldCondition(
                        key="tenant_id",
                        match=models.MatchValue(value=tenant_id),
                    )
                ],
                must_not=[
                    models.FieldCondition(
                        key="corpus_version",
                        match=models.MatchValue(value=corpus_version),
                    )
                ],
            ),
            wait=True,
        )
        self._current_corpus_versions[tenant_id] = corpus_version
        self.invalidate_cache(tenant_id)

    def search(
        self,
        vector: Sequence[float],
        limit: int,
        tenant_id: str = "tenant-default",
        corpus_version: str | None = None,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> list[RetrievedChunk]:
        version = corpus_version or self.current_corpus_version(tenant_id)
        if (
            not version
            or not self.client.collection_exists(self.collection_name)
            or allowed_document_ids == []
        ):
            return []
        conditions = [
            models.FieldCondition(
                key="corpus_version",
                match=models.MatchValue(value=version),
            ),
            models.FieldCondition(
                key="tenant_id",
                match=models.MatchValue(value=tenant_id),
            ),
        ]
        if allowed_document_ids is not None:
            conditions.append(
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchAny(any=list(allowed_document_ids)),
                )
            )
        result = self.client.query_points(
            collection_name=self.collection_name,
            query=list(vector),
            query_filter=models.Filter(must=conditions),
            limit=limit,
            with_payload=True,
        )
        retrieved: list[RetrievedChunk] = []
        for point in result.points:
            payload = point.payload
            if not payload:
                continue
            score = float(point.score)
            retrieved.append(
                RetrievedChunk(
                    chunk=DocumentChunk(
                        document_id=str(payload["document_id"]),
                        chunk_id=str(payload["chunk_id"]),
                        source_path=str(payload["source_path"]),
                        corpus_version=str(payload["corpus_version"]),
                        text=str(payload["text"]),
                        token_count=int(payload["token_count"]),
                    ),
                    score=score,
                    dense_score=score,
                )
            )
        return retrieved

    def search_keyword(
        self,
        query: str,
        limit: int,
        tenant_id: str = "tenant-default",
        corpus_version: str | None = None,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> list[RetrievedChunk]:
        version = corpus_version or self.current_corpus_version(tenant_id)
        if (
            limit <= 0
            or not version
            or not self.client.collection_exists(self.collection_name)
            or allowed_document_ids == []
        ):
            return []

        conditions = [
            models.FieldCondition(
                key="corpus_version",
                match=models.MatchValue(value=version),
            ),
            models.FieldCondition(
                key="tenant_id",
                match=models.MatchValue(value=tenant_id),
            ),
        ]
        if allowed_document_ids is not None:
            conditions.append(
                models.FieldCondition(
                    key="document_id",
                    match=models.MatchAny(any=list(allowed_document_ids)),
                )
            )

        candidates: list[RetrievedChunk] = []
        offset = None
        while True:
            records, offset = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=models.Filter(must=conditions),
                offset=offset,
                limit=256,
                with_payload=True,
                with_vectors=False,
            )
            for record in records:
                payload = record.payload
                if not payload:
                    continue
                candidates.append(
                    RetrievedChunk(
                        chunk=DocumentChunk(
                            document_id=str(payload["document_id"]),
                            chunk_id=str(payload["chunk_id"]),
                            source_path=str(payload["source_path"]),
                            corpus_version=str(payload["corpus_version"]),
                            text=str(payload["text"]),
                            token_count=int(payload["token_count"]),
                        ),
                        score=0.0,
                    )
                )
            if offset is None:
                break
        return bm25_rank(query, candidates, limit=limit)

    def current_corpus_version(self, tenant_id: str) -> str | None:
        version = self._current_corpus_versions.get(tenant_id)
        if version or not self.client.collection_exists(self.collection_name):
            return version
        latest_indexed_at = -1
        offset = None
        while True:
            records, offset = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="tenant_id",
                            match=models.MatchValue(value=tenant_id),
                        )
                    ]
                ),
                limit=256,
                offset=offset,
                with_payload=["corpus_version", "indexed_at"],
            )
            for record in records:
                payload = record.payload
                if not payload or not payload.get("corpus_version"):
                    continue
                indexed_at = payload.get("indexed_at", 0)
                if not isinstance(indexed_at, int):
                    indexed_at = 0
                if indexed_at > latest_indexed_at:
                    latest_indexed_at = indexed_at
                    version = str(payload["corpus_version"])
            if offset is None:
                break
        if version:
            self._current_corpus_versions[tenant_id] = version
        return version

    def search_cache(
        self,
        vector: Sequence[float],
        tenant_id: str,
        corpus_version: str,
        threshold: float,
        *,
        permission_scope: str = "tenant-default",
        top_k: int = 5,
        allowed_document_ids: Sequence[str] | None = None,
        query: str | None = None,
    ) -> tuple[dict[str, Any], float] | None:
        """Best valid semantic entry. With `query`, the entry must also pass the query guard."""
        if query is not None:
            lookup = self.search_cache_guarded(
                vector,
                tenant_id,
                corpus_version,
                threshold,
                query=query,
                permission_scope=permission_scope,
                top_k=top_k,
                allowed_document_ids=allowed_document_ids,
            )
            if lookup.response is None or lookup.similarity is None:
                return None
            return lookup.response, lookup.similarity
        for _payload, response, score in self._semantic_candidates(
            vector,
            tenant_id,
            corpus_version,
            threshold,
            permission_scope=permission_scope,
            top_k=top_k,
            allowed_document_ids=allowed_document_ids,
        ):
            return response, score
        return None

    def search_cache_guarded(
        self,
        vector: Sequence[float],
        tenant_id: str,
        corpus_version: str,
        threshold: float,
        *,
        query: str,
        permission_scope: str = "tenant-default",
        top_k: int = 5,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> SemanticCacheLookup:
        """Walk the candidates above the threshold; use the first whose question is compatible.

        Entries written without their question cannot be checked, so they are a miss.
        """
        lookup = SemanticCacheLookup()
        for payload, response, score in self._semantic_candidates(
            vector,
            tenant_id,
            corpus_version,
            threshold,
            permission_scope=permission_scope,
            top_k=top_k,
            allowed_document_ids=allowed_document_ids,
        ):
            cached_query = payload.get("normalized_query")
            if not isinstance(cached_query, str) or not cached_query:
                lookup.missing_query_entries += 1
                continue
            decision = compare_queries(cached_query, query)
            if not decision.compatible:
                lookup.guard_rejections += 1
                lookup.rejection_reasons.extend(decision.reasons)
                continue
            lookup.response = response
            lookup.similarity = score
            return lookup
        return lookup

    def _semantic_candidates(
        self,
        vector: Sequence[float],
        tenant_id: str,
        corpus_version: str,
        threshold: float,
        *,
        permission_scope: str,
        top_k: int,
        allowed_document_ids: Sequence[str] | None,
    ) -> Iterator[tuple[dict[str, Any], dict[str, Any], float]]:
        if allowed_document_ids == [] or not self.client.collection_exists(
            self.cache_collection_name
        ):
            return
        result = self.client.query_points(
            collection_name=self.cache_collection_name,
            query=list(vector),
            query_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="tenant_id", match=models.MatchValue(value=tenant_id)
                    ),
                    models.FieldCondition(
                        key="corpus_version",
                        match=models.MatchValue(value=corpus_version),
                    ),
                    models.FieldCondition(
                        key="expires_at",
                        range=models.Range(gt=time.time()),
                    ),
                    models.FieldCondition(
                        key="permission_scope",
                        match=models.MatchValue(value=permission_scope),
                    ),
                    models.FieldCondition(
                        key="cache_type",
                        match=models.MatchValue(value="semantic"),
                    ),
                    models.FieldCondition(
                        key="top_k",
                        match=models.MatchValue(value=top_k),
                    ),
                ]
            ),
            limit=10,
            with_payload=True,
        )
        for point in result.points:
            if (
                point.score is None
                or not math.isfinite(point.score)
                or point.score < threshold
                or not isinstance(point.payload, dict)
            ):
                continue
            response = self._validated_cache_response(
                point.payload,
                tenant_id=tenant_id,
                corpus_version=corpus_version,
                permission_scope=permission_scope,
                top_k=top_k,
                cache_type="semantic",
                allowed_document_ids=allowed_document_ids,
            )
            if response is not None:
                yield point.payload, response, float(point.score)

    def search_exact_cache(
        self,
        query: str,
        tenant_id: str,
        corpus_version: str,
        *,
        permission_scope: str = "tenant-default",
        top_k: int = 5,
        allowed_document_ids: Sequence[str] | None = None,
    ) -> tuple[dict[str, Any], float] | None:
        if allowed_document_ids == [] or not self.client.collection_exists(
            self.cache_collection_name
        ):
            return None
        point_id = self._exact_cache_point_id(
            query, tenant_id, corpus_version, permission_scope, top_k
        )
        records = self.client.retrieve(
            collection_name=self.cache_collection_name,
            ids=[point_id],
            with_payload=True,
            with_vectors=False,
        )
        if not records or not isinstance(records[0].payload, dict):
            return None
        response = self._validated_cache_response(
            records[0].payload,
            tenant_id=tenant_id,
            corpus_version=corpus_version,
            permission_scope=permission_scope,
            top_k=top_k,
            cache_type="exact",
            allowed_document_ids=allowed_document_ids,
        )
        return (response, 1.0) if response is not None else None

    def upsert_cache(
        self,
        vector: Sequence[float],
        response: dict[str, Any],
        tenant_id: str,
        corpus_version: str,
        ttl_seconds: int,
        *,
        permission_scope: str = "tenant-default",
        top_k: int = 5,
        query: str | None = None,
    ) -> None:
        current_time = time.time()
        source_document_ids = self._source_document_ids(response)
        self._ensure_collection(self.cache_collection_name)
        self.client.delete(
            collection_name=self.cache_collection_name,
            points_selector=models.Filter(
                must=[
                    models.FieldCondition(
                        key="tenant_id",
                        match=models.MatchValue(value=tenant_id),
                    ),
                    models.FieldCondition(
                        key="expires_at",
                        range=models.Range(lt=current_time),
                    ),
                ]
            ),
            wait=True,
        )
        vector_fingerprint = hashlib.sha256(
            ",".join(format(value, ".9g") for value in vector).encode("ascii")
        ).hexdigest()
        if query:
            # Two questions with the same vector are still separate entries for the guard.
            vector_fingerprint += ":" + hashlib.sha256(
                normalize_query(query).encode("utf-8")
            ).hexdigest()
        self.client.upsert(
            collection_name=self.cache_collection_name,
            points=[
                models.PointStruct(
                    id=str(
                        uuid.uuid5(
                            uuid.NAMESPACE_URL,
                            (
                                f"semantic:{tenant_id}:{corpus_version}:{permission_scope}:"
                                f"{top_k}:{vector_fingerprint}"
                            ),
                        )
                    ),
                    vector=list(vector),
                    payload={
                        "cache_type": "semantic",
                        "tenant_id": tenant_id,
                        "corpus_version": corpus_version,
                        "permission_scope": permission_scope,
                        "top_k": top_k,
                        "source_document_ids": source_document_ids,
                        "created_at": current_time,
                        "expires_at": current_time + ttl_seconds,
                        "response": response,
                        # Needed by the query guard; entries without it are never served.
                        **({"normalized_query": normalize_query(query)} if query else {}),
                    },
                )
            ],
            wait=True,
        )

    def upsert_exact_cache(
        self,
        query: str,
        vector: Sequence[float],
        response: dict[str, Any],
        tenant_id: str,
        corpus_version: str,
        ttl_seconds: int,
        *,
        permission_scope: str = "tenant-default",
        top_k: int = 5,
    ) -> None:
        current_time = time.time()
        source_document_ids = self._source_document_ids(response)
        self._ensure_collection(self.cache_collection_name)
        normalized_query = " ".join(query.casefold().split())
        query_hash = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()
        self.client.upsert(
            collection_name=self.cache_collection_name,
            points=[
                models.PointStruct(
                    id=self._exact_cache_point_id(
                        query, tenant_id, corpus_version, permission_scope, top_k
                    ),
                    vector=list(vector),
                    payload={
                        "cache_type": "exact",
                        "tenant_id": tenant_id,
                        "corpus_version": corpus_version,
                        "permission_scope": permission_scope,
                        "top_k": top_k,
                        "exact_query_hash": query_hash,
                        "source_document_ids": source_document_ids,
                        "created_at": current_time,
                        "expires_at": current_time + ttl_seconds,
                        "response": response,
                    },
                )
            ],
            wait=True,
        )

    @staticmethod
    def _exact_cache_point_id(
        query: str,
        tenant_id: str,
        corpus_version: str,
        permission_scope: str,
        top_k: int,
    ) -> str:
        normalized_query = " ".join(query.casefold().split())
        query_hash = hashlib.sha256(normalized_query.encode("utf-8")).hexdigest()
        return str(
            uuid.uuid5(
                uuid.NAMESPACE_URL,
                f"exact:{tenant_id}:{corpus_version}:{permission_scope}:{top_k}:{query_hash}",
            )
        )

    @staticmethod
    def _source_document_ids(response: dict[str, Any]) -> list[str]:
        citations = response.get("citations")
        if not isinstance(citations, list):
            return []
        return sorted(
            {
                citation["document_id"]
                for citation in citations
                if isinstance(citation, dict)
                and isinstance(citation.get("document_id"), str)
                and citation["document_id"]
            }
        )

    @classmethod
    def _validated_cache_response(
        cls,
        payload: dict[str, Any],
        *,
        tenant_id: str,
        corpus_version: str,
        permission_scope: str,
        top_k: int,
        cache_type: str,
        allowed_document_ids: Sequence[str] | None,
    ) -> dict[str, Any] | None:
        expires_at = payload.get("expires_at")
        response = payload.get("response")
        citations = response.get("citations") if isinstance(response, dict) else None
        source_document_ids = payload.get("source_document_ids")
        if (
            payload.get("cache_type") != cache_type
            or payload.get("tenant_id") != tenant_id
            or payload.get("corpus_version") != corpus_version
            or payload.get("permission_scope") != permission_scope
            or payload.get("top_k") != top_k
            or isinstance(expires_at, bool)
            or not isinstance(expires_at, (int, float))
            or not math.isfinite(expires_at)
            or not expires_at > time.time()
            or not isinstance(response, dict)
            or response.get("status") != "supported"
            or not isinstance(citations, list)
            or not citations
            or any(
                not isinstance(citation, dict)
                or not isinstance(citation.get("document_id"), str)
                or not citation["document_id"]
                for citation in citations
            )
            or not isinstance(source_document_ids, list)
            or any(not isinstance(document_id, str) for document_id in source_document_ids)
        ):
            return None
        cited_document_ids = cls._source_document_ids(response)
        if not cited_document_ids or sorted(set(source_document_ids)) != cited_document_ids:
            return None
        if allowed_document_ids is not None and not set(cited_document_ids).issubset(
            allowed_document_ids
        ):
            return None
        return response

    def invalidate_cache(self, tenant_id: str, corpus_version: str | None = None) -> None:
        if not self.client.collection_exists(self.cache_collection_name):
            return
        conditions = [
            models.FieldCondition(key="tenant_id", match=models.MatchValue(value=tenant_id))
        ]
        if corpus_version is not None:
            conditions.append(
                models.FieldCondition(
                    key="corpus_version",
                    match=models.MatchValue(value=corpus_version),
                )
            )
        self.client.delete(
            collection_name=self.cache_collection_name,
            points_selector=models.Filter(must=conditions),
            wait=True,
        )

    def invalidate_tenant(self, tenant_id: str) -> None:
        if self.client.collection_exists(self.collection_name):
            self.client.delete(
                collection_name=self.collection_name,
                points_selector=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="tenant_id",
                            match=models.MatchValue(value=tenant_id),
                        )
                    ]
                ),
                wait=True,
            )
        self.invalidate_cache(tenant_id)
        self._current_corpus_versions.pop(tenant_id, None)

    def cache_entry_count(
        self,
        tenant_id: str,
        corpus_version: str,
        permission_scope: str | None = None,
    ) -> int:
        if not self.client.collection_exists(self.cache_collection_name):
            return 0
        conditions = [
            models.FieldCondition(
                key="tenant_id",
                match=models.MatchValue(value=tenant_id),
            ),
            models.FieldCondition(
                key="corpus_version",
                match=models.MatchValue(value=corpus_version),
            ),
            models.FieldCondition(
                key="expires_at",
                range=models.Range(gt=time.time()),
            ),
        ]
        if permission_scope is not None:
            conditions.append(
                models.FieldCondition(
                    key="permission_scope",
                    match=models.MatchValue(value=permission_scope),
                )
            )
        return self.client.count(
            collection_name=self.cache_collection_name,
            count_filter=models.Filter(must=conditions),
            exact=True,
        ).count

    def chunk_count(self, tenant_id: str, corpus_version: str | None) -> int:
        if not corpus_version or not self.client.collection_exists(self.collection_name):
            return 0
        return self.client.count(
            collection_name=self.collection_name,
            count_filter=models.Filter(
                must=[
                    models.FieldCondition(
                        key="tenant_id", match=models.MatchValue(value=tenant_id)
                    ),
                    models.FieldCondition(
                        key="corpus_version",
                        match=models.MatchValue(value=corpus_version),
                    ),
                ]
            ),
            exact=True,
        ).count

    def document_count(self, tenant_id: str, corpus_version: str | None) -> int:
        if not corpus_version or not self.client.collection_exists(self.collection_name):
            return 0
        document_ids: set[str] = set()
        offset = None
        while True:
            records, offset = self.client.scroll(
                collection_name=self.collection_name,
                scroll_filter=models.Filter(
                    must=[
                        models.FieldCondition(
                            key="tenant_id",
                            match=models.MatchValue(value=tenant_id),
                        ),
                        models.FieldCondition(
                            key="corpus_version",
                            match=models.MatchValue(value=corpus_version),
                        ),
                    ]
                ),
                offset=offset,
                limit=1000,
                with_payload=["document_id"],
                with_vectors=False,
            )
            for record in records:
                document_id = (record.payload or {}).get("document_id")
                if isinstance(document_id, str):
                    document_ids.add(document_id)
            if offset is None:
                break
        return len(document_ids)
