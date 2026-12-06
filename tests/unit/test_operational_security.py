import sqlite3
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi import HTTPException

from backend.app.core.security import TenantRateLimiter
from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from backend.app.services.metrics_store import MetricsStore


def test_rate_limit_is_bounded_by_tenant_window() -> None:
    limiter = TenantRateLimiter(requests_per_minute=1)
    limiter.check("tenant-a")
    with pytest.raises(HTTPException) as error:
        limiter.check("tenant-a")
    assert error.value.status_code == 429
    limiter.check("tenant-b")


def test_metrics_store_is_thread_safe_tenant_scoped_and_bounded(tmp_path) -> None:
    store = MetricsStore(tmp_path / "metrics.sqlite3", max_records=100)
    try:

        def write(index: int) -> None:
            store.record(
                "tenant-a" if index % 2 == 0 else "tenant-b",
                float(index),
                index % 3 == 0,
                "cheap",
                False,
                0.001,
                3,
                2,
            )

        with ThreadPoolExecutor(max_workers=8) as executor:
            list(executor.map(write, range(140)))

        tenant_a = store.snapshot("tenant-a")
        tenant_b = store.snapshot("tenant-b")
        assert tenant_a["total_requests"] + tenant_b["total_requests"] == 100
        assert tenant_a["input_tokens"] == tenant_a["total_requests"] * 3
        assert tenant_b["output_tokens"] == tenant_b["total_requests"] * 2
    finally:
        store.close()


def test_metrics_store_migrates_legacy_schema_without_losing_rows(tmp_path) -> None:
    database_path = tmp_path / "legacy-metrics.sqlite3"
    connection = sqlite3.connect(database_path)
    connection.execute(
        """
        CREATE TABLE request_metrics (
            id INTEGER PRIMARY KEY AUTOINCREMENT,
            tenant_id TEXT NOT NULL,
            latency_ms REAL NOT NULL,
            cache_hit INTEGER NOT NULL,
            route TEXT NOT NULL,
            escalated INTEGER NOT NULL,
            cost_usd REAL NOT NULL
        )
        """
    )
    connection.execute(
        """INSERT INTO request_metrics
           (tenant_id, latency_ms, cache_hit, route, escalated, cost_usd)
           VALUES (?, ?, ?, ?, ?, ?)""",
        ("tenant-a", 12.5, 0, "cheap", 0, 0.001),
    )
    connection.commit()
    connection.close()

    store = MetricsStore(database_path, max_records=100)
    try:
        legacy_snapshot = store.snapshot("tenant-a")
        assert legacy_snapshot["total_requests"] == 1
        assert legacy_snapshot["input_tokens"] == 0
        assert legacy_snapshot["output_tokens"] == 0

        store.record("tenant-a", 4.0, True, "cache", False, 0.0, 0, 0)
        updated_snapshot = store.snapshot("tenant-a")
        assert updated_snapshot["total_requests"] == 2
        assert updated_snapshot["cache_hits"] == 1
    finally:
        store.close()


def test_metrics_store_persists_cache_decisions_and_estimated_savings(tmp_path) -> None:
    store = MetricsStore(tmp_path / "cache-decisions.sqlite3", max_records=100)
    try:
        store.record(
            "tenant-a",
            4.0,
            True,
            "cache",
            False,
            0.0,
            0,
            0,
            "exact_hit",
            0.012,
        )
        store.record("tenant-a", 5.0, True, "cache", False, 0.0, 0, 0, "semantic_hit", 0.003)
        store.record("tenant-a", 7.0, False, "cheap", False, 0.001, 10, 5, "miss")
        store.record("tenant-a", 3.0, False, "cheap", False, 0.0, 0, 0, "bypassed")
        store.record("tenant-a", 2.0, False, "cheap", False, 0.0, 0, 0, "invalidated")
        store.record_cache_invalidation("tenant-a", "permissions_changed")

        snapshot = store.snapshot("tenant-a")
        assert snapshot["cache_hits"] == 2
        assert snapshot["cache_misses"] == 1
        assert snapshot["exact_cache_hits"] == 1
        assert snapshot["semantic_cache_hits"] == 1
        assert snapshot["cache_invalidations"] == 2
        assert snapshot["cache_bypasses"] == 1
        assert snapshot["estimated_cache_savings_usd"] == pytest.approx(0.015)
    finally:
        store.close()


def test_metrics_store_distinguishes_not_required_token_usage(tmp_path) -> None:
    store = MetricsStore(tmp_path / "not-required-usage.sqlite3", max_records=100)
    try:
        store.record(
            "tenant-a",
            4.0,
            False,
            "cheap",
            False,
            None,
            None,
            None,
            cost_status="not_required",
            token_usage_status="not_required",
        )
        snapshot = store.snapshot("tenant-a")
        assert snapshot["cost_unknown_requests"] == 0
        assert snapshot["token_usage_unknown_requests"] == 0
        assert snapshot["total_cost_usd"] is None
    finally:
        store.close()


def test_qdrant_semantic_cache_enforces_scope_permissions_version_and_threshold(tmp_path) -> None:
    store = QdrantVectorStore(
        path=str(tmp_path / "qdrant"),
        collection_name="cache_expiry_test",
        vector_size=2,
    )
    try:
        response = {
            "status": "supported",
            "answer": "The answer.",
            "citations": [{"document_id": "doc-a", "chunk_id": "chunk-a", "source_path": "a.txt"}],
            "provider": "local-extractive",
            "cost_usd": 0.001,
        }
        store.upsert_cache(
            [1.0, 0.0],
            response,
            "tenant-a",
            "version-a",
            ttl_seconds=60,
            permission_scope="user-a-scope",
            top_k=3,
        )
        assert (
            store.search_cache(
                [1.0, 0.0],
                "tenant-a",
                "version-a",
                0.9,
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is not None
        )
        assert (
            store.search_cache(
                [1.0, 0.0],
                "tenant-b",
                "version-a",
                0.9,
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is None
        )
        assert (
            store.search_cache(
                [1.0, 0.0],
                "tenant-a",
                "version-a",
                0.9,
                permission_scope="changed-permission-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is None
        )
        assert (
            store.search_cache(
                [1.0, 0.0],
                "tenant-a",
                "version-a",
                0.9,
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-b"],
            )
            is None
        )
        assert (
            store.search_cache(
                [1.0, 0.0],
                "tenant-a",
                "version-b",
                0.9,
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is None
        )
        assert (
            store.search_cache(
                [1.0, 0.0],
                "tenant-a",
                "version-a",
                1.01,
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is None
        )

        store.upsert_cache(
            [1.0, 0.0],
            response,
            "tenant-a",
            "version-a",
            ttl_seconds=0,
            permission_scope="user-a-scope",
            top_k=3,
        )
        assert (
            store.search_cache(
                [1.0, 0.0],
                "tenant-a",
                "version-a",
                0.9,
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is None
        )
        store.invalidate_cache("tenant-a")
        assert store.cache_entry_count("tenant-a", "version-a") == 0
    finally:
        store.client.close()


def test_qdrant_exact_cache_is_separate_and_permission_checked(tmp_path) -> None:
    store = QdrantVectorStore(
        path=str(tmp_path / "qdrant-exact"),
        collection_name="exact_cache_test",
        vector_size=2,
    )
    response = {
        "status": "supported",
        "answer": "The exact answer.",
        "citations": [{"document_id": "doc-a", "chunk_id": "chunk-a", "source_path": "a.txt"}],
        "provider": "local-extractive",
    }
    try:
        store.upsert_exact_cache(
            "  What   is RAG? ",
            [1.0, 0.0],
            response,
            "tenant-a",
            "version-a",
            ttl_seconds=60,
            permission_scope="user-a-scope",
            top_k=3,
        )
        exact_hit = store.search_exact_cache(
            "what is rag?",
            "tenant-a",
            "version-a",
            permission_scope="user-a-scope",
            top_k=3,
            allowed_document_ids=["doc-a"],
        )
        assert exact_hit is not None
        assert exact_hit[0]["answer"] == "The exact answer."
        assert (
            store.search_exact_cache(
                "what is rag?",
                "tenant-a",
                "version-a",
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-b"],
            )
            is None
        )
        store.upsert_exact_cache(
            "expired exact query",
            [1.0, 0.0],
            response,
            "tenant-a",
            "version-a",
            ttl_seconds=0,
            permission_scope="user-a-scope",
            top_k=3,
        )
        assert (
            store.search_exact_cache(
                "expired exact query",
                "tenant-a",
                "version-a",
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is None
        )
        assert (
            store.search_exact_cache(
                "what is rag?",
                "tenant-a",
                "version-a",
                permission_scope="user-a-scope",
                top_k=4,
                allowed_document_ids=["doc-a"],
            )
            is None
        )
        assert (
            store.search_exact_cache(
                "what is rag?",
                "tenant-a",
                "version-b",
                permission_scope="user-a-scope",
                top_k=3,
                allowed_document_ids=["doc-a"],
            )
            is None
        )
    finally:
        store.client.close()


def test_qdrant_keyword_search_enforces_tenant_and_document_scope(tmp_path) -> None:
    from backend.app.models.domain import DocumentChunk

    store = QdrantVectorStore(
        path=str(tmp_path / "qdrant-keyword"),
        collection_name="keyword_scope_test",
        vector_size=2,
    )
    chunks = [
        DocumentChunk(
            "allowed", "allowed:0", "allowed.txt", "version-a", "Private orchard notes.", 3
        ),
        DocumentChunk(
            "blocked", "blocked:0", "blocked.txt", "version-a", "Private orchard records.", 3
        ),
    ]
    try:
        store.upsert_corpus(chunks, [[1.0, 0.0], [1.0, 0.0]], "version-a", tenant_id="tenant-a")
        store.upsert_corpus(
            [
                DocumentChunk(
                    "other", "other:0", "other.txt", "version-b", "Private orchard data.", 3
                )
            ],
            [[1.0, 0.0]],
            "version-b",
            tenant_id="tenant-b",
        )

        authorized = store.search_keyword(
            "private orchard",
            5,
            tenant_id="tenant-a",
            corpus_version="version-a",
            allowed_document_ids=["allowed"],
        )
        unauthorized = store.search_keyword(
            "private orchard",
            5,
            tenant_id="tenant-a",
            corpus_version="version-a",
            allowed_document_ids=[],
        )
        other_tenant = store.search_keyword(
            "private orchard",
            5,
            tenant_id="tenant-b",
            corpus_version="version-b",
            allowed_document_ids=["allowed"],
        )

        assert [item.chunk.document_id for item in authorized] == ["allowed"]
        assert unauthorized == []
        assert other_tenant == []
    finally:
        store.client.close()


def test_corpus_replacement_recovers_latest_version_and_removes_stale_vectors(
    tmp_path,
    monkeypatch,
) -> None:
    from backend.app.models.domain import DocumentChunk

    qdrant_path = str(tmp_path / "qdrant-version-recovery")
    collection_name = "version_recovery_test"
    store = QdrantVectorStore(
        path=qdrant_path,
        collection_name=collection_name,
        vector_size=2,
    )
    old_chunks = [
        DocumentChunk("doc-a", "doc-a:0", "doc.txt", "version-a", "old first passage", 3),
        DocumentChunk("doc-a", "doc-a:1", "doc.txt", "version-a", "old second passage", 3),
    ]
    new_chunks = [
        DocumentChunk("doc-a", "doc-a:0", "doc.txt", "version-b", "new passage only", 3),
    ]
    store.upsert_corpus(old_chunks, [[1.0, 0.0], [1.0, 0.0]], "version-a", tenant_id="tenant-a")
    original_delete = store.client.delete

    def fail_corpus_cleanup(*args, **kwargs):
        if kwargs.get("collection_name") == collection_name:
            raise RuntimeError("simulated cleanup interruption")
        return original_delete(*args, **kwargs)

    monkeypatch.setattr(store.client, "delete", fail_corpus_cleanup)
    with pytest.raises(RuntimeError, match="simulated cleanup interruption"):
        store.upsert_corpus(
            new_chunks,
            [[0.0, 1.0]],
            "version-b",
            tenant_id="tenant-a",
        )

    monkeypatch.undo()
    store.client.close()
    recovered_store = QdrantVectorStore(
        path=qdrant_path,
        collection_name=collection_name,
        vector_size=2,
    )
    try:
        assert recovered_store.current_corpus_version("tenant-a") == "version-b"
        visible = recovered_store.search_keyword(
            "new passage",
            5,
            tenant_id="tenant-a",
            corpus_version="version-b",
        )
        assert [item.chunk.text for item in visible] == ["new passage only"]

        recovered_store.upsert_corpus(
            new_chunks,
            [[0.0, 1.0]],
            "version-b",
            tenant_id="tenant-a",
        )
        recovered_store.upsert_corpus(
            new_chunks,
            [[0.0, 1.0]],
            "version-b",
            tenant_id="tenant-a",
        )
        assert recovered_store.chunk_count("tenant-a", "version-a") == 0
        assert recovered_store.chunk_count("tenant-a", "version-b") == 1
    finally:
        recovered_store.client.close()
