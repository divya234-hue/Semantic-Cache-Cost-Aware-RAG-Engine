import math
import sqlite3
import threading
from pathlib import Path
from typing import TypedDict


class MetricsSnapshot(TypedDict):
    total_requests: int
    cache_hits: int
    cache_misses: int
    exact_cache_hits: int
    semantic_cache_hits: int
    cache_invalidations: int
    cache_bypasses: int
    estimated_cache_savings_usd: float
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    total_cost_usd: float
    cheap_routes: int
    strong_routes: int
    escalated: int
    input_tokens: int
    output_tokens: int


class MetricsStore:
    def __init__(self, database_path: Path, max_records: int) -> None:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(database_path, check_same_thread=False, timeout=30)
        self._connection.row_factory = sqlite3.Row
        self._lock = threading.RLock()
        self.max_records = max_records
        with self._lock:
            self._connection.execute("PRAGMA busy_timeout = 30000")
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS request_metrics (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    latency_ms REAL NOT NULL,
                    cache_hit INTEGER NOT NULL,
                    route TEXT NOT NULL,
                    escalated INTEGER NOT NULL,
                    cost_usd REAL NOT NULL,
                    input_tokens INTEGER NOT NULL DEFAULT 0,
                    output_tokens INTEGER NOT NULL DEFAULT 0,
                    cache_status TEXT NOT NULL DEFAULT 'miss',
                    estimated_savings_usd REAL NOT NULL DEFAULT 0
                )
                """
            )
            columns = {
                row["name"]
                for row in self._connection.execute("PRAGMA table_info(request_metrics)")
            }
            for column, definition in (
                ("input_tokens", "INTEGER NOT NULL DEFAULT 0"),
                ("output_tokens", "INTEGER NOT NULL DEFAULT 0"),
                ("cache_status", "TEXT NOT NULL DEFAULT 'miss'"),
                ("estimated_savings_usd", "REAL NOT NULL DEFAULT 0"),
            ):
                if column not in columns:
                    self._connection.execute(
                        f"ALTER TABLE request_metrics ADD COLUMN {column} {definition}"
                    )
            self._connection.execute(
                """
                UPDATE request_metrics SET cache_status = 'semantic_hit'
                WHERE cache_hit = 1 AND cache_status = 'miss'
                """
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS cache_invalidation_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    reason TEXT NOT NULL,
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS cache_invalidation_tenant_id "
                "ON cache_invalidation_events(tenant_id, id)"
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS request_metrics_tenant_id ON request_metrics(tenant_id, id)"
            )
            self._connection.commit()

    def record(
        self,
        tenant_id: str,
        latency_ms: float,
        cache_hit: bool,
        route: str,
        escalated: bool,
        cost_usd: float,
        input_tokens: int,
        output_tokens: int,
        cache_status: str | None = None,
        estimated_savings_usd: float = 0.0,
    ) -> None:
        normalized_status = cache_status or ("semantic_hit" if cache_hit else "miss")
        if normalized_status not in {
            "exact_hit",
            "semantic_hit",
            "miss",
            "invalidated",
            "bypassed",
        }:
            raise ValueError(f"Unsupported cache status: {normalized_status}")
        if not math.isfinite(estimated_savings_usd) or estimated_savings_usd < 0:
            raise ValueError("estimated_savings_usd must be a finite non-negative value")
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO request_metrics
                    (tenant_id, latency_ms, cache_hit, route, escalated, cost_usd,
                     input_tokens, output_tokens, cache_status, estimated_savings_usd)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tenant_id,
                    latency_ms,
                    int(cache_hit),
                    route,
                    int(escalated),
                    cost_usd,
                    input_tokens,
                    output_tokens,
                    normalized_status,
                    estimated_savings_usd,
                ),
            )
            self._connection.execute(
                """
                DELETE FROM request_metrics
                WHERE id NOT IN (
                    SELECT id FROM request_metrics ORDER BY id DESC LIMIT ?
                )
                """,
                (self.max_records,),
            )

    def record_cache_invalidation(self, tenant_id: str, reason: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "INSERT INTO cache_invalidation_events (tenant_id, reason) VALUES (?, ?)",
                (tenant_id, reason),
            )
            self._connection.execute(
                """
                DELETE FROM cache_invalidation_events
                WHERE id NOT IN (
                    SELECT id FROM cache_invalidation_events
                    ORDER BY id DESC LIMIT ?
                )
                """,
                (self.max_records,),
            )

    def snapshot(self, tenant_id: str) -> MetricsSnapshot:
        with self._lock:
            rows = self._connection.execute(
                """SELECT latency_ms, cache_hit, cache_status, estimated_savings_usd,
                          route, escalated, cost_usd, input_tokens, output_tokens
                FROM request_metrics WHERE tenant_id = ? ORDER BY id DESC LIMIT ?
                """,
                (tenant_id, self.max_records),
            ).fetchall()
            invalidation_count = self._connection.execute(
                "SELECT COUNT(*) FROM cache_invalidation_events WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()[0]
        latencies = sorted(float(row["latency_ms"]) for row in rows)
        total = len(rows)
        hits = sum(int(row["cache_hit"]) for row in rows)
        exact_hits = sum(row["cache_status"] == "exact_hit" for row in rows)
        semantic_hits = sum(row["cache_status"] == "semantic_hit" for row in rows)
        misses = sum(row["cache_status"] == "miss" for row in rows)
        invalidated_requests = sum(row["cache_status"] == "invalidated" for row in rows)
        return {
            "total_requests": total,
            "cache_hits": hits,
            "cache_misses": misses,
            "exact_cache_hits": exact_hits,
            "semantic_cache_hits": semantic_hits,
            "cache_invalidations": int(invalidation_count) + invalidated_requests,
            "cache_bypasses": sum(row["cache_status"] == "bypassed" for row in rows),
            "estimated_cache_savings_usd": sum(float(row["estimated_savings_usd"]) for row in rows),
            "avg_latency_ms": sum(latencies) / total if total else 0.0,
            "p50_latency_ms": latencies[int((total - 1) * 0.50)] if total else 0.0,
            "p95_latency_ms": latencies[int((total - 1) * 0.95)] if total else 0.0,
            "total_cost_usd": sum(float(row["cost_usd"]) for row in rows),
            "cheap_routes": sum(row["route"] == "cheap" for row in rows),
            "strong_routes": sum(row["route"] == "strong" for row in rows),
            "escalated": sum(int(row["escalated"]) for row in rows),
            "input_tokens": sum(int(row["input_tokens"]) for row in rows),
            "output_tokens": sum(int(row["output_tokens"]) for row in rows),
        }

    def close(self) -> None:
        with self._lock:
            self._connection.close()
