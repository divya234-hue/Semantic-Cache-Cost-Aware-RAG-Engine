import math
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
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
    estimated_cost_usd: float | None
    actual_cost_usd: float | None
    cost_unknown_requests: int
    token_usage_unknown_requests: int
    model_usage: list[dict[str, str | int]]
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    total_cost_usd: float | None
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
                    estimated_savings_usd REAL NOT NULL DEFAULT 0,
                    request_id TEXT,
                    selected_provider TEXT,
                    selected_model TEXT,
                    selected_tier TEXT,
                    routing_reason TEXT,
                    fallback_applied INTEGER NOT NULL DEFAULT 0,
                    actual_input_tokens INTEGER,
                    actual_output_tokens INTEGER,
                    estimated_cost_usd REAL,
                    actual_cost_usd REAL,
                    cost_status TEXT NOT NULL DEFAULT 'unknown',
                    cost_estimation_source TEXT,
                    token_usage_status TEXT NOT NULL DEFAULT 'unknown'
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
                ("request_id", "TEXT"),
                ("selected_provider", "TEXT"),
                ("selected_model", "TEXT"),
                ("selected_tier", "TEXT"),
                ("routing_reason", "TEXT"),
                ("fallback_applied", "INTEGER NOT NULL DEFAULT 0"),
                ("actual_input_tokens", "INTEGER"),
                ("actual_output_tokens", "INTEGER"),
                ("estimated_cost_usd", "REAL"),
                ("actual_cost_usd", "REAL"),
                ("cost_status", "TEXT NOT NULL DEFAULT 'unknown'"),
                ("cost_estimation_source", "TEXT"),
                ("token_usage_status", "TEXT NOT NULL DEFAULT 'unknown'"),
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
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS model_routing_events (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    tenant_id TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    event_type TEXT NOT NULL,
                    provider TEXT,
                    model TEXT,
                    tier TEXT,
                    reason TEXT NOT NULL,
                    latency_ms REAL,
                    input_tokens INTEGER,
                    output_tokens INTEGER,
                    estimated_cost_usd REAL,
                    cost_status TEXT NOT NULL DEFAULT 'unknown',
                    created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
                )
                """
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS model_routing_tenant_id "
                "ON model_routing_events(tenant_id, id)"
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS daily_budget_reservations (
                    tenant_id TEXT NOT NULL,
                    budget_date TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    estimated_cost_usd REAL NOT NULL,
                    PRIMARY KEY (tenant_id, budget_date, request_id)
                )
                """
            )
            self._connection.commit()

    def record(
        self,
        tenant_id: str,
        latency_ms: float,
        cache_hit: bool,
        route: str,
        escalated: bool,
        cost_usd: float | None,
        input_tokens: int | None,
        output_tokens: int | None,
        cache_status: str | None = None,
        estimated_savings_usd: float = 0.0,
        *,
        request_id: str | None = None,
        selected_provider: str | None = None,
        selected_model: str | None = None,
        selected_tier: str | None = None,
        routing_reason: str | None = None,
        fallback_applied: bool = False,
        cost_status: str = "unknown",
        token_usage_status: str | None = None,
        cost_estimation_source: str | None = None,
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
        if cost_status not in {"estimated", "actual", "unknown", "not_required"}:
            raise ValueError(f"Unsupported cost status: {cost_status}")
        if token_usage_status is not None and token_usage_status not in {
            "actual",
            "unknown",
            "not_required",
        }:
            raise ValueError(f"Unsupported token usage status: {token_usage_status}")
        if cost_usd is not None and (not math.isfinite(cost_usd) or cost_usd < 0):
            raise ValueError("cost_usd must be a finite non-negative value when provided")
        if (input_tokens is not None and input_tokens < 0) or (
            output_tokens is not None and output_tokens < 0
        ):
            raise ValueError("Token usage cannot be negative")
        estimated_cost = cost_usd if cost_status == "estimated" else None
        actual_cost = cost_usd if cost_status == "actual" else None
        usage_status = token_usage_status or (
            "actual" if input_tokens is not None and output_tokens is not None else "unknown"
        )
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO request_metrics
                    (tenant_id, latency_ms, cache_hit, route, escalated, cost_usd,
                     input_tokens, output_tokens, cache_status, estimated_savings_usd,
                     request_id, selected_provider, selected_model, selected_tier,
                     routing_reason, fallback_applied, actual_input_tokens,
                     actual_output_tokens, estimated_cost_usd, actual_cost_usd,
                     cost_status, cost_estimation_source, token_usage_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tenant_id,
                    latency_ms,
                    int(cache_hit),
                    route,
                    int(escalated),
                    cost_usd if cost_usd is not None else 0.0,
                    input_tokens if input_tokens is not None else 0,
                    output_tokens if output_tokens is not None else 0,
                    normalized_status,
                    estimated_savings_usd,
                    request_id,
                    selected_provider,
                    selected_model,
                    selected_tier,
                    routing_reason,
                    int(fallback_applied),
                    input_tokens,
                    output_tokens,
                    estimated_cost,
                    actual_cost,
                    cost_status,
                    cost_estimation_source,
                    usage_status,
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

    def record_model_event(
        self,
        tenant_id: str,
        request_id: str,
        event_type: str,
        provider: str | None,
        model: str | None,
        tier: str | None,
        reason: str,
        *,
        latency_ms: float | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        estimated_cost_usd: float | None = None,
        cost_status: str = "unknown",
    ) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO model_routing_events
                    (tenant_id, request_id, event_type, provider, model, tier, reason,
                     latency_ms, input_tokens, output_tokens, estimated_cost_usd, cost_status)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    tenant_id,
                    request_id,
                    event_type,
                    provider,
                    model,
                    tier,
                    reason,
                    latency_ms,
                    input_tokens,
                    output_tokens,
                    estimated_cost_usd,
                    cost_status,
                ),
            )
            self._connection.execute(
                """
                DELETE FROM model_routing_events
                WHERE id NOT IN (
                    SELECT id FROM model_routing_events ORDER BY id DESC LIMIT ?
                )
                """,
                (self.max_records * 5,),
            )

    def reserve_daily_budget(
        self,
        tenant_id: str,
        request_id: str,
        amount_usd: float,
        limit_usd: float,
    ) -> bool:
        if (
            not math.isfinite(amount_usd)
            or amount_usd < 0
            or not math.isfinite(limit_usd)
            or limit_usd <= 0
        ):
            raise ValueError("Daily budget values must be finite and non-negative")
        budget_date = datetime.now(UTC).date().isoformat()
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                total = self._connection.execute(
                    """
                    SELECT COALESCE(SUM(estimated_cost_usd), 0)
                    FROM daily_budget_reservations
                    WHERE tenant_id = ? AND budget_date = ? AND request_id != ?
                    """,
                    (tenant_id, budget_date, request_id),
                ).fetchone()[0]
                if float(total) + amount_usd > limit_usd:
                    self._connection.rollback()
                    return False
                self._connection.execute(
                    """
                    INSERT INTO daily_budget_reservations
                        (tenant_id, budget_date, request_id, estimated_cost_usd)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(tenant_id, budget_date, request_id)
                    DO UPDATE SET estimated_cost_usd = excluded.estimated_cost_usd
                    """,
                    (tenant_id, budget_date, request_id, amount_usd),
                )
                cutoff = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
                self._connection.execute(
                    "DELETE FROM daily_budget_reservations WHERE budget_date < ?",
                    (cutoff,),
                )
                self._connection.commit()
                return True
            except (sqlite3.Error, TypeError, ValueError):
                self._connection.rollback()
                raise

    def release_daily_budget(self, tenant_id: str, request_id: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                "DELETE FROM daily_budget_reservations WHERE tenant_id = ? AND request_id = ?",
                (tenant_id, request_id),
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
                          route, escalated, estimated_cost_usd, actual_cost_usd,
                          actual_input_tokens, actual_output_tokens, cost_status,
                          token_usage_status, selected_provider, selected_model
                FROM request_metrics WHERE tenant_id = ? ORDER BY id DESC LIMIT ?
                """,
                (tenant_id, self.max_records),
            ).fetchall()
            invalidation_count = self._connection.execute(
                "SELECT COUNT(*) FROM cache_invalidation_events WHERE tenant_id = ?",
                (tenant_id,),
            ).fetchone()[0]
            usage_rows = self._connection.execute(
                """
                SELECT selected_provider, selected_model, COUNT(*) AS count
                FROM request_metrics
                WHERE tenant_id = ? AND selected_provider IS NOT NULL
                GROUP BY selected_provider, selected_model
                ORDER BY count DESC
                """,
                (tenant_id,),
            ).fetchall()
        latencies = sorted(float(row["latency_ms"]) for row in rows)
        total = len(rows)
        hits = sum(int(row["cache_hit"]) for row in rows)
        exact_hits = sum(row["cache_status"] == "exact_hit" for row in rows)
        semantic_hits = sum(row["cache_status"] == "semantic_hit" for row in rows)
        misses = sum(row["cache_status"] == "miss" for row in rows)
        invalidated_requests = sum(row["cache_status"] == "invalidated" for row in rows)
        estimated_costs = [
            float(row["estimated_cost_usd"])
            for row in rows
            if row["estimated_cost_usd"] is not None
        ]
        actual_costs = [
            float(row["actual_cost_usd"]) for row in rows if row["actual_cost_usd"] is not None
        ]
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
            "total_cost_usd": (
                sum(estimated_costs) + sum(actual_costs)
                if estimated_costs or actual_costs
                else None
            ),
            "estimated_cost_usd": sum(estimated_costs) if estimated_costs else None,
            "actual_cost_usd": sum(actual_costs) if actual_costs else None,
            "cost_unknown_requests": sum(
                row["cost_status"] == "unknown" and not row["cache_hit"] for row in rows
            ),
            "token_usage_unknown_requests": sum(
                row["token_usage_status"] == "unknown" and not row["cache_hit"] for row in rows
            ),
            "model_usage": [
                {
                    "provider": str(row["selected_provider"]),
                    "model": str(row["selected_model"] or "unknown"),
                    "count": int(row["count"]),
                }
                for row in usage_rows
            ],
            "cheap_routes": sum(row["route"] == "cheap" for row in rows),
            "strong_routes": sum(row["route"] == "strong" for row in rows),
            "escalated": sum(int(row["escalated"]) for row in rows),
            "input_tokens": sum(
                int(row["actual_input_tokens"])
                for row in rows
                if row["actual_input_tokens"] is not None
            ),
            "output_tokens": sum(
                int(row["actual_output_tokens"])
                for row in rows
                if row["actual_output_tokens"] is not None
            ),
        }

    def close(self) -> None:
        with self._lock:
            self._connection.close()
