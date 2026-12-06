import logging
import threading
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from pathlib import Path

from backend.app.core.database import Base, create_database_engine, create_session_factory
from backend.app.models.auth import IngestionJob
from backend.app.services.ingestion_worker import IngestionWorker, new_ingestion_job


class FlakyIngestionService:
    def __init__(self, failures: int) -> None:
        self.failures = failures
        self.calls = 0

    def ingest(
        self,
        tenant_id: str,
        progress_callback: Callable[[int], None] | None = None,
    ) -> tuple[int, int, str]:
        del tenant_id
        self.calls += 1
        if progress_callback is not None:
            progress_callback(25)
        if self.calls <= self.failures:
            raise RuntimeError("transient ingestion failure")
        if progress_callback is not None:
            progress_callback(75)
        return 2, 8, "version-1"


def _session_factory(path: Path):
    engine = create_database_engine(f"sqlite:///{path}")
    Base.metadata.create_all(engine)
    return engine, create_session_factory(engine)


def _wait_for_status(session_factory, job_id: str, expected: str) -> IngestionJob:
    deadline = time.monotonic() + 3
    while time.monotonic() < deadline:
        with session_factory() as session:
            job = session.get(IngestionJob, job_id)
            if job is not None and job.status == expected:
                return job
        time.sleep(0.005)
    raise AssertionError(f"Ingestion job did not reach status {expected!r}.")


def test_ingestion_worker_retries_with_backoff_and_completes(tmp_path: Path, caplog) -> None:
    caplog.set_level(logging.INFO)
    engine, session_factory = _session_factory(tmp_path / "jobs.sqlite3")
    service = FlakyIngestionService(failures=2)
    job = new_ingestion_job("tenant-a", None)
    with session_factory() as session:
        session.add(job)
        session.commit()

    worker = IngestionWorker(
        session_factory,
        service,
        poll_interval_seconds=0.005,
        retry_base_seconds=0.01,
        retry_max_seconds=0.02,
    )
    try:
        worker.start()
        completed = _wait_for_status(session_factory, job.id, "completed")
        assert service.calls == 3
        assert completed.attempt_count == 3
        assert completed.progress == 100
        assert completed.documents_ingested == 2
        assert completed.chunks_indexed == 8
        assert completed.error_code is None
        assert "event=ingestion.job.retry_scheduled" in caplog.text
        assert "event=ingestion.job.completed" in caplog.text
        assert any(
            getattr(record, "ingestion_event", None) == "ingestion.job.completed"
            for record in caplog.records
        )
    finally:
        worker.stop()
        engine.dispose()


def test_retry_delay_is_exponential_and_capped() -> None:
    worker = IngestionWorker(
        None,
        FlakyIngestionService(failures=0),
        retry_base_seconds=1,
        retry_max_seconds=3,
    )
    assert [worker._retry_delay(attempt) for attempt in range(1, 6)] == [1, 2, 3, 3, 3]


def test_concurrent_workers_claim_one_job_once(tmp_path: Path) -> None:
    engine, session_factory = _session_factory(tmp_path / "concurrent.sqlite3")
    started = threading.Event()
    release = threading.Event()

    class BlockingIngestionService:
        def __init__(self) -> None:
            self.calls = 0
            self.lock = threading.Lock()

        def ingest(
            self,
            tenant_id: str,
            progress_callback: Callable[[int], None] | None = None,
        ) -> tuple[int, int, str]:
            del tenant_id
            with self.lock:
                self.calls += 1
            started.set()
            if not release.wait(timeout=3):
                raise TimeoutError("test release was not signalled")
            if progress_callback is not None:
                progress_callback(75)
            return 1, 1, "version-concurrent"

    service = BlockingIngestionService()
    job = new_ingestion_job("tenant-a", None)
    with session_factory() as session:
        session.add(job)
        session.commit()

    workers = [
        IngestionWorker(
            session_factory,
            service,
            poll_interval_seconds=0.005,
            recovery_stale_seconds=10,
            heartbeat_interval_seconds=0.01,
        )
        for _ in range(2)
    ]
    try:
        for worker in workers:
            worker.start()
        assert started.wait(timeout=2)
        time.sleep(0.05)
        with session_factory() as session:
            processing = session.get(IngestionJob, job.id)
            assert processing is not None
            assert processing.status == "processing"
            assert processing.attempt_count == 1
        assert service.calls == 1
        release.set()
        completed = _wait_for_status(session_factory, job.id, "completed")
        assert completed.attempt_count == 1
        assert service.calls == 1
    finally:
        release.set()
        for worker in workers:
            worker.stop()
        engine.dispose()


def test_ingestion_worker_stops_after_retry_limit(tmp_path: Path) -> None:
    engine, session_factory = _session_factory(tmp_path / "retry-limit.sqlite3")
    service = FlakyIngestionService(failures=10)
    job = new_ingestion_job("tenant-a", None, max_attempts=2)
    with session_factory() as session:
        session.add(job)
        session.commit()

    worker = IngestionWorker(
        session_factory,
        service,
        poll_interval_seconds=0.005,
        retry_base_seconds=0.001,
        retry_max_seconds=0.002,
    )
    try:
        worker.start()
        failed = _wait_for_status(session_factory, job.id, "failed")
        assert service.calls == 2
        assert failed.attempt_count == failed.max_attempts == 2
        assert failed.lease_id is None
        assert failed.next_attempt_at is None
        assert failed.error_code == "RuntimeError"
    finally:
        worker.stop()
        engine.dispose()


def test_ingestion_worker_recovers_stale_processing_jobs(tmp_path: Path) -> None:
    engine, session_factory = _session_factory(tmp_path / "recovery.sqlite3")
    service = FlakyIngestionService(failures=0)
    job = new_ingestion_job("tenant-a", None)
    job.status = "processing"
    job.attempt_count = 1
    job.updated_at = datetime.now(UTC) - timedelta(seconds=30)
    with session_factory() as session:
        session.add(job)
        session.commit()

    worker = IngestionWorker(
        session_factory,
        service,
        poll_interval_seconds=0.005,
        retry_base_seconds=0.001,
        retry_max_seconds=0.002,
        recovery_stale_seconds=0.01,
    )
    try:
        worker.start()
        completed = _wait_for_status(session_factory, job.id, "completed")
        assert service.calls == 1
        assert completed.attempt_count == 2
        assert completed.error_code is None
    finally:
        worker.stop()
        engine.dispose()


def test_stale_job_at_retry_limit_is_failed_without_reprocessing(tmp_path: Path) -> None:
    engine, session_factory = _session_factory(tmp_path / "stale-limit.sqlite3")
    service = FlakyIngestionService(failures=0)
    job = new_ingestion_job("tenant-a", None, max_attempts=1)
    job.status = "processing"
    job.attempt_count = 1
    job.lease_id = "abandoned-lease"
    job.updated_at = datetime.now(UTC) - timedelta(seconds=30)
    with session_factory() as session:
        session.add(job)
        session.commit()

    worker = IngestionWorker(
        session_factory,
        service,
        recovery_stale_seconds=0.01,
    )
    try:
        worker.start()
        failed = _wait_for_status(session_factory, job.id, "failed")
        assert failed.error_code == "worker_interrupted"
        assert failed.attempt_count == 1
        assert failed.lease_id is None
        assert service.calls == 0
    finally:
        worker.stop()
        engine.dispose()
