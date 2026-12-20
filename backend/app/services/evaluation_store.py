import json
import math
import sqlite3
import threading
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any


class EvaluationStore:
    """Tenant-scoped evaluation history and isolated routing budget reservations."""

    def __init__(self, database_path: Path, retention_runs: int = 200) -> None:
        database_path.parent.mkdir(parents=True, exist_ok=True)
        self._connection = sqlite3.connect(
            database_path,
            check_same_thread=False,
            timeout=30,
        )
        self._connection.row_factory = sqlite3.Row
        self._connection.execute("PRAGMA busy_timeout = 30000")
        self._lock = threading.RLock()
        self.retention_runs = retention_runs
        with self._lock, self._connection:
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS evaluation_runs (
                    run_id TEXT PRIMARY KEY,
                    tenant_id TEXT NOT NULL,
                    dataset_id TEXT NOT NULL,
                    dataset_version TEXT NOT NULL,
                    status TEXT NOT NULL,
                    created_at TEXT NOT NULL,
                    completed_at TEXT,
                    summary_json TEXT,
                    error_code TEXT
                )
                """
            )
            self._connection.execute(
                "CREATE INDEX IF NOT EXISTS evaluation_runs_tenant "
                "ON evaluation_runs(tenant_id, created_at DESC)"
            )
            self._connection.execute(
                """
                CREATE TABLE IF NOT EXISTS evaluation_routing_events (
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
                """
                CREATE TABLE IF NOT EXISTS evaluation_budget_reservations (
                    tenant_id TEXT NOT NULL,
                    budget_date TEXT NOT NULL,
                    request_id TEXT NOT NULL,
                    estimated_cost_usd REAL NOT NULL,
                    PRIMARY KEY (tenant_id, budget_date, request_id)
                )
                """
            )

    def start_run(self, run_id: str, tenant_id: str, dataset_id: str, dataset_version: str) -> None:
        created_at = datetime.now(UTC).isoformat()
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO evaluation_runs
                    (run_id, tenant_id, dataset_id, dataset_version, status, created_at)
                VALUES (?, ?, ?, ?, 'running', ?)
                """,
                (run_id, tenant_id, dataset_id, dataset_version, created_at),
            )
            self._trim_runs(tenant_id)

    def complete_run(self, run_id: str, tenant_id: str, summary: dict[str, object]) -> None:
        serialized = json.dumps(summary, ensure_ascii=True, allow_nan=False, separators=(",", ":"))
        with self._lock, self._connection:
            cursor = self._connection.execute(
                """
                UPDATE evaluation_runs
                SET status = ?, completed_at = ?, summary_json = ?, error_code = NULL
                WHERE run_id = ? AND tenant_id = ?
                """,
                (
                    str(summary.get("status", "completed")),
                    datetime.now(UTC).isoformat(),
                    serialized,
                    run_id,
                    tenant_id,
                ),
            )
            if cursor.rowcount != 1:
                raise LookupError("Evaluation run is not owned by this tenant.")

    def fail_run(self, run_id: str, tenant_id: str, error_code: str) -> None:
        with self._lock, self._connection:
            self._connection.execute(
                """
                UPDATE evaluation_runs
                SET status = 'failed', completed_at = ?, error_code = ?
                WHERE run_id = ? AND tenant_id = ?
                """,
                (datetime.now(UTC).isoformat(), error_code[:80], run_id, tenant_id),
            )

    def get_run(self, run_id: str, tenant_id: str) -> dict[str, object] | None:
        with self._lock:
            row = self._connection.execute(
                """
                SELECT run_id, tenant_id, dataset_id, dataset_version, status,
                       created_at, completed_at, summary_json, error_code
                FROM evaluation_runs WHERE run_id = ? AND tenant_id = ?
                """,
                (run_id, tenant_id),
            ).fetchone()
        if row is None:
            return None
        summary = json.loads(row["summary_json"]) if row["summary_json"] else {}
        return {
            "run_id": row["run_id"],
            "dataset_id": row["dataset_id"],
            "dataset_version": row["dataset_version"],
            "status": row["status"],
            "created_at": row["created_at"],
            "completed_at": row["completed_at"],
            "error_code": row["error_code"],
            **summary,
        }

    def list_runs(self, tenant_id: str, limit: int = 50) -> list[dict[str, object]]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT run_id, dataset_id, dataset_version, status, created_at,
                       completed_at, error_code, summary_json
                FROM evaluation_runs WHERE tenant_id = ?
                ORDER BY created_at DESC, rowid DESC LIMIT ?
                """,
                (tenant_id, limit),
            ).fetchall()
        results = []
        for row in rows:
            summary = json.loads(row["summary_json"]) if row["summary_json"] else {}
            results.append(
                {
                    "run_id": row["run_id"],
                    "dataset_id": row["dataset_id"],
                    "dataset_version": row["dataset_version"],
                    "status": row["status"],
                    "created_at": row["created_at"],
                    "completed_at": row["completed_at"],
                    "error_code": row["error_code"],
                    "case_count": summary.get("case_count"),
                    "retrieval": summary.get("retrieval"),
                    "answer_quality": summary.get("answer_quality"),
                    "latency": summary.get("latency"),
                    "cost": summary.get("cost"),
                }
            )
        return results

    def aggregate(self, tenant_id: str) -> dict[str, object]:
        with self._lock:
            rows = self._connection.execute(
                """
                SELECT status, dataset_id, dataset_version, summary_json
                FROM evaluation_runs WHERE tenant_id = ?
                """,
                (tenant_id,),
            ).fetchall()
        completed = []
        for row in rows:
            if row["summary_json"]:
                completed.append(json.loads(row["summary_json"]))
        return {
            "run_count": len(rows),
            "completed_count": sum(
                row["status"] in {"completed", "completed_with_errors"} for row in rows
            ),
            "failed_count": sum(row["status"] == "failed" for row in rows),
            "dataset_count": len({row["dataset_id"] for row in rows}),
            "datasets": sorted({row["dataset_id"] for row in rows}),
            "successful_cases": sum(int(run.get("success_count", 0)) for run in completed),
            "failed_cases": sum(int(run.get("failure_count", 0)) for run in completed),
        }

    def record_model_event(self, *args: Any, **kwargs: Any) -> None:
        (
            tenant_id,
            request_id,
            event_type,
            provider,
            model,
            tier,
            reason,
        ) = args[:7]
        with self._lock, self._connection:
            self._connection.execute(
                """
                INSERT INTO evaluation_routing_events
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
                    kwargs.get("latency_ms"),
                    kwargs.get("input_tokens"),
                    kwargs.get("output_tokens"),
                    kwargs.get("estimated_cost_usd"),
                    kwargs.get("cost_status", "unknown"),
                ),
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
            raise ValueError("Daily budget values must be finite and non-negative.")
        budget_date = datetime.now(UTC).date().isoformat()
        with self._lock:
            self._connection.execute("BEGIN IMMEDIATE")
            try:
                total = self._connection.execute(
                    """
                    SELECT COALESCE(SUM(estimated_cost_usd), 0)
                    FROM evaluation_budget_reservations
                    WHERE tenant_id = ? AND budget_date = ? AND request_id != ?
                    """,
                    (tenant_id, budget_date, request_id),
                ).fetchone()[0]
                if float(total) + amount_usd > limit_usd:
                    self._connection.rollback()
                    return False
                self._connection.execute(
                    """
                    INSERT INTO evaluation_budget_reservations
                        (tenant_id, budget_date, request_id, estimated_cost_usd)
                    VALUES (?, ?, ?, ?)
                    ON CONFLICT(tenant_id, budget_date, request_id)
                    DO UPDATE SET estimated_cost_usd = excluded.estimated_cost_usd
                    """,
                    (tenant_id, budget_date, request_id, amount_usd),
                )
                cutoff = (datetime.now(UTC).date() - timedelta(days=1)).isoformat()
                self._connection.execute(
                    "DELETE FROM evaluation_budget_reservations WHERE budget_date < ?",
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
                """
                DELETE FROM evaluation_budget_reservations
                WHERE tenant_id = ? AND request_id = ?
                """,
                (tenant_id, request_id),
            )

    def _trim_runs(self, tenant_id: str) -> None:
        expired_runs = self._connection.execute(
            """
            SELECT run_id FROM evaluation_runs
            WHERE tenant_id = ?
            ORDER BY created_at DESC, rowid DESC LIMIT -1 OFFSET ?
            """,
            (tenant_id, self.retention_runs),
        ).fetchall()
        for row in expired_runs:
            request_prefix = f"{row['run_id']}:"
            for table in ("evaluation_routing_events", "evaluation_budget_reservations"):
                self._connection.execute(
                    f"""
                    DELETE FROM {table}
                    WHERE tenant_id = ? AND substr(request_id, 1, ?) = ?
                    """,
                    (tenant_id, len(request_prefix), request_prefix),
                )
        self._connection.execute(
            """
            DELETE FROM evaluation_runs
            WHERE tenant_id = ? AND run_id NOT IN (
                SELECT run_id FROM evaluation_runs
                WHERE tenant_id = ? ORDER BY created_at DESC, rowid DESC LIMIT ?
            )
            """,
            (tenant_id, tenant_id, self.retention_runs),
        )

    def close(self) -> None:
        with self._lock:
            self._connection.close()
