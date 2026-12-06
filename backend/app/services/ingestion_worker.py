import hashlib
import logging
import re
import threading
import time
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from sqlalchemy import case, or_, select, update
from sqlalchemy.orm import Session, sessionmaker

from backend.app.models.auth import DocumentRecord, IngestionJob
from backend.app.services.rag_service import RagService

logger = logging.getLogger(__name__)
_SAFE_ERROR_CODE = re.compile(r"^[A-Za-z0-9_.-]{1,80}$")


@dataclass(frozen=True)
class IngestionClaim:
    job_id: str
    lease_id: str
    tenant_id: str
    attempt_count: int


class IngestionLeaseLostError(RuntimeError):
    pass


def document_generation_for_tenant(session: Session, tenant_id: str) -> str:
    digest = hashlib.sha256()
    records = session.execute(
        select(
            DocumentRecord.source_path,
            DocumentRecord.content_hash,
            DocumentRecord.version,
            DocumentRecord.updated_at,
        )
        .where(DocumentRecord.tenant_id == tenant_id)
        .order_by(DocumentRecord.source_path)
    ).all()
    for source_path, content_hash, version, updated_at in records:
        digest.update(source_path.encode("utf-8"))
        digest.update(b"\0")
        digest.update((content_hash or "").encode("ascii"))
        digest.update(b"\0")
        digest.update(str(version).encode("ascii"))
        digest.update(b"\0")
        digest.update(updated_at.isoformat().encode("ascii"))
        digest.update(b"\0")
    return digest.hexdigest()


class IngestionWorker:
    def __init__(
        self,
        session_factory: sessionmaker,
        service: RagService,
        *,
        poll_interval_seconds: float = 0.5,
        retry_base_seconds: float = 1.0,
        retry_max_seconds: float = 60.0,
        recovery_stale_seconds: float = 60.0,
        heartbeat_interval_seconds: float = 10.0,
    ) -> None:
        self.session_factory = session_factory
        self.service = service
        self.poll_interval_seconds = poll_interval_seconds
        self.retry_base_seconds = retry_base_seconds
        self.retry_max_seconds = retry_max_seconds
        self.recovery_stale_seconds = recovery_stale_seconds
        self.heartbeat_interval_seconds = heartbeat_interval_seconds
        self.worker_id = uuid.uuid4().hex
        self._stop_event = threading.Event()
        self._thread: threading.Thread | None = None
        self._last_recovery_sweep = 0.0
        self._recovery_sweep_interval = max(1.0, min(30.0, recovery_stale_seconds / 2))

    @property
    def is_running(self) -> bool:
        return self._thread is not None and self._thread.is_alive()

    def start(self) -> None:
        if self._thread is not None:
            raise RuntimeError("The ingestion worker has already been started.")
        self._recover_interrupted_jobs()
        self._thread = threading.Thread(target=self._run, name="ingestion-worker", daemon=True)
        self._thread.start()

    def stop(self) -> None:
        self._stop_event.set()
        if self._thread is not None:
            self._thread.join()
            self._thread = None

    def _run(self) -> None:
        while not self._stop_event.is_set():
            try:
                now = time.monotonic()
                if now - self._last_recovery_sweep >= self._recovery_sweep_interval:
                    self._recover_interrupted_jobs()
                    self._last_recovery_sweep = now
                claim = self._claim_next_job()
            except Exception as exc:
                logger.error(
                    "event=ingestion.worker.poll_failed worker_id=%s error_type=%s",
                    self.worker_id,
                    type(exc).__name__,
                    extra={
                        "ingestion_event": "ingestion.worker.poll_failed",
                        "ingestion_worker_id": self.worker_id,
                        "ingestion_error_type": type(exc).__name__,
                    },
                )
                self._stop_event.wait(self.poll_interval_seconds)
                continue
            if claim is None:
                self._stop_event.wait(self.poll_interval_seconds)
                continue
            try:
                self._process(claim)
            except Exception as exc:
                self._log_event(
                    logging.ERROR,
                    "ingestion.job.state_persist_failed",
                    claim.job_id,
                    claim.tenant_id,
                    error_type=type(exc).__name__,
                )

    def _claim_next_job(self) -> IngestionClaim | None:
        now = datetime.now(UTC)
        with self.session_factory() as session:
            row = session.execute(
                select(IngestionJob.id, IngestionJob.tenant_id, IngestionJob.attempt_count)
                .where(
                    IngestionJob.status == "pending",
                    or_(
                        IngestionJob.next_attempt_at.is_(None),
                        IngestionJob.next_attempt_at <= now,
                    ),
                )
                .order_by(IngestionJob.created_at, IngestionJob.id)
                .limit(1)
            ).first()
            if row is None:
                return None

            job_id, tenant_id, attempt_count = row
            lease_id = uuid.uuid4().hex
            result = session.execute(
                update(IngestionJob)
                .where(
                    IngestionJob.id == job_id,
                    IngestionJob.status == "pending",
                    or_(
                        IngestionJob.next_attempt_at.is_(None),
                        IngestionJob.next_attempt_at <= now,
                    ),
                )
                .values(
                    status="processing",
                    progress=0,
                    attempt_count=IngestionJob.attempt_count + 1,
                    lease_id=lease_id,
                    started_at=now,
                    updated_at=now,
                    next_attempt_at=None,
                    error_code=None,
                    completed_at=None,
                    rerun_requested=False,
                )
            )
            if result.rowcount != 1:
                session.rollback()
                return None
            session.commit()

        claim = IngestionClaim(job_id, lease_id, tenant_id, attempt_count + 1)
        self._log_event(
            logging.INFO,
            "ingestion.job.claimed",
            job_id,
            tenant_id,
            attempt_count=claim.attempt_count,
        )
        return claim

    def _process(self, claim: IngestionClaim) -> None:
        lease_lost = threading.Event()
        heartbeat_stop = threading.Event()
        heartbeat = threading.Thread(
            target=self._heartbeat,
            args=(claim, heartbeat_stop, lease_lost),
            name=f"ingestion-heartbeat-{claim.job_id}",
            daemon=True,
        )
        heartbeat.start()

        def update_progress(progress: int) -> None:
            if lease_lost.is_set() or not self._update_progress(claim, progress):
                lease_lost.set()
                raise IngestionLeaseLostError("Ingestion worker no longer owns this job.")

        try:
            documents, chunks, corpus_version = self.service.ingest(
                claim.tenant_id,
                progress_callback=update_progress,
            )
        except Exception as exc:
            if isinstance(exc, IngestionLeaseLostError) or lease_lost.is_set():
                self._log_event(
                    logging.WARNING,
                    "ingestion.job.lease_lost",
                    claim.job_id,
                    claim.tenant_id,
                    attempt_count=claim.attempt_count,
                )
                return

            error_code = self._safe_error_code(exc)
            outcome = self._record_failure(claim, error_code)
            if outcome is None:
                self._log_event(
                    logging.WARNING,
                    "ingestion.job.lease_lost",
                    claim.job_id,
                    claim.tenant_id,
                    attempt_count=claim.attempt_count,
                )
            else:
                status, attempt_count, delay = outcome
                event = (
                    "ingestion.job.failed"
                    if status == "failed"
                    else "ingestion.job.retry_scheduled"
                )
                level = logging.WARNING if status == "failed" else logging.INFO
                self._log_event(
                    level,
                    event,
                    claim.job_id,
                    claim.tenant_id,
                    attempt_count=attempt_count,
                    error_code=error_code,
                    retry_delay_seconds=delay,
                )
            return
        finally:
            heartbeat_stop.set()
            heartbeat.join()

        now = datetime.now(UTC)
        rerun = IngestionJob.rerun_requested.is_(True)
        with self.session_factory() as session:
            current_generation = document_generation_for_tenant(session, claim.tenant_id)
            rerun = or_(
                rerun,
                IngestionJob.requested_generation.is_distinct_from(current_generation),
            )
            result = session.execute(
                update(IngestionJob)
                .where(
                    IngestionJob.id == claim.job_id,
                    IngestionJob.status == "processing",
                    IngestionJob.lease_id == claim.lease_id,
                )
                .values(
                    status=case((rerun, "pending"), else_="completed"),
                    progress=case((rerun, 0), else_=100),
                    attempt_count=case((rerun, 0), else_=IngestionJob.attempt_count),
                    lease_id=None,
                    documents_ingested=case((rerun, None), else_=documents),
                    chunks_indexed=case((rerun, None), else_=chunks),
                    corpus_version=case((rerun, None), else_=corpus_version),
                    requested_generation=current_generation,
                    error_code=None,
                    next_attempt_at=None,
                    started_at=case((rerun, None), else_=IngestionJob.started_at),
                    completed_at=case((rerun, None), else_=now),
                    rerun_requested=False,
                    updated_at=now,
                )
            )
            resulting_status = (
                session.scalar(select(IngestionJob.status).where(IngestionJob.id == claim.job_id))
                if result.rowcount == 1
                else None
            )
            session.commit()

        if result.rowcount == 1:
            status = "pending" if resulting_status == "pending" else "completed"
            event = (
                "ingestion.job.requeued_for_generation"
                if status == "pending"
                else "ingestion.job.completed"
            )
            self._log_event(
                logging.INFO,
                event,
                claim.job_id,
                claim.tenant_id,
                attempt_count=claim.attempt_count,
                corpus_version=corpus_version,
                documents_ingested=documents,
                chunks_indexed=chunks,
            )
        else:
            self._log_event(
                logging.WARNING,
                "ingestion.job.lease_lost",
                claim.job_id,
                claim.tenant_id,
                attempt_count=claim.attempt_count,
            )

    def _update_progress(self, claim: IngestionClaim, progress: int) -> bool:
        now = datetime.now(UTC)
        with self.session_factory() as session:
            result = session.execute(
                update(IngestionJob)
                .where(
                    IngestionJob.id == claim.job_id,
                    IngestionJob.status == "processing",
                    IngestionJob.lease_id == claim.lease_id,
                )
                .values(progress=max(0, min(progress, 100)), updated_at=now)
            )
            session.commit()
        return result.rowcount == 1

    def _heartbeat(
        self,
        claim: IngestionClaim,
        stop_event: threading.Event,
        lease_lost: threading.Event,
    ) -> None:
        while not stop_event.wait(self.heartbeat_interval_seconds):
            now = datetime.now(UTC)
            try:
                with self.session_factory() as session:
                    result = session.execute(
                        update(IngestionJob)
                        .where(
                            IngestionJob.id == claim.job_id,
                            IngestionJob.status == "processing",
                            IngestionJob.lease_id == claim.lease_id,
                        )
                        .values(updated_at=now)
                    )
                    session.commit()
                if result.rowcount != 1:
                    lease_lost.set()
                    self._log_event(
                        logging.WARNING,
                        "ingestion.job.heartbeat_lease_lost",
                        claim.job_id,
                        claim.tenant_id,
                    )
                    return
            except Exception as exc:
                lease_lost.set()
                self._log_event(
                    logging.ERROR,
                    "ingestion.job.heartbeat_failed",
                    claim.job_id,
                    claim.tenant_id,
                    error_type=type(exc).__name__,
                )
                return

    def _record_failure(
        self,
        claim: IngestionClaim,
        error_code: str,
    ) -> tuple[str, int, float | None] | None:
        now = datetime.now(UTC)
        with self.session_factory() as session:
            job = session.execute(
                select(IngestionJob.attempt_count, IngestionJob.max_attempts).where(
                    IngestionJob.id == claim.job_id,
                    IngestionJob.status == "processing",
                    IngestionJob.lease_id == claim.lease_id,
                )
            ).first()
            if job is None:
                return None

            attempt_count, max_attempts = job
            failed = attempt_count >= max_attempts
            delay = None if failed else self._retry_delay(attempt_count)
            result = session.execute(
                update(IngestionJob)
                .where(
                    IngestionJob.id == claim.job_id,
                    IngestionJob.status == "processing",
                    IngestionJob.lease_id == claim.lease_id,
                )
                .values(
                    status="failed" if failed else "pending",
                    progress=0,
                    lease_id=None,
                    error_code=error_code,
                    next_attempt_at=None if failed else now + timedelta(seconds=delay),
                    completed_at=now if failed else None,
                    updated_at=now,
                )
            )
            session.commit()
            if result.rowcount != 1:
                return None
        return ("failed" if failed else "pending", attempt_count, delay)

    def _recover_interrupted_jobs(self) -> None:
        now = datetime.now(UTC)
        stale_before = now - timedelta(seconds=self.recovery_stale_seconds)
        recovered: list[tuple[str, str, str, int, float | None]] = []
        with self.session_factory() as session:
            jobs = session.execute(
                select(
                    IngestionJob.id,
                    IngestionJob.tenant_id,
                    IngestionJob.attempt_count,
                    IngestionJob.max_attempts,
                    IngestionJob.lease_id,
                ).where(
                    IngestionJob.status == "processing",
                    IngestionJob.updated_at < stale_before,
                )
            ).all()
            for job_id, tenant_id, attempt_count, max_attempts, lease_id in jobs:
                failed = attempt_count >= max_attempts
                delay = None if failed else self._retry_delay(attempt_count)
                lease_condition = (
                    IngestionJob.lease_id.is_(None)
                    if lease_id is None
                    else IngestionJob.lease_id == lease_id
                )
                result = session.execute(
                    update(IngestionJob)
                    .where(
                        IngestionJob.id == job_id,
                        IngestionJob.status == "processing",
                        IngestionJob.updated_at < stale_before,
                        lease_condition,
                    )
                    .values(
                        status="failed" if failed else "pending",
                        progress=0,
                        lease_id=None,
                        error_code="worker_interrupted",
                        next_attempt_at=None if failed else now + timedelta(seconds=delay),
                        completed_at=now if failed else None,
                        updated_at=now,
                    )
                )
                if result.rowcount == 1:
                    recovered.append(
                        (
                            job_id,
                            tenant_id,
                            "failed" if failed else "pending",
                            attempt_count,
                            delay,
                        )
                    )
            session.commit()

        for job_id, tenant_id, status, attempt_count, delay in recovered:
            self._log_event(
                logging.WARNING if status == "failed" else logging.INFO,
                "ingestion.job.interrupted_failed"
                if status == "failed"
                else "ingestion.job.interrupted_recovered",
                job_id,
                tenant_id,
                attempt_count=attempt_count,
                retry_delay_seconds=delay,
            )

    def _retry_delay(self, attempt_count: int) -> float:
        exponent = max(0, attempt_count - 1)
        return min(self.retry_base_seconds * (2**exponent), self.retry_max_seconds)

    def _log_event(
        self,
        level: int,
        event: str,
        job_id: str,
        tenant_id: str,
        **fields: object,
    ) -> None:
        tenant_fingerprint = hashlib.sha256(tenant_id.encode("utf-8")).hexdigest()[:12]
        log_fields: dict[str, object] = {
            "event": event,
            "job_id": job_id,
            "tenant_fingerprint": tenant_fingerprint,
            "worker_id": self.worker_id,
            **fields,
        }
        message = " ".join(f"{key}={value}" for key, value in log_fields.items())
        logger.log(
            level,
            message,
            extra={f"ingestion_{key}": value for key, value in log_fields.items()},
        )

    @staticmethod
    def _safe_error_code(exc: Exception) -> str:
        raw_error_code = getattr(exc, "error_code", type(exc).__name__)
        if isinstance(raw_error_code, str) and _SAFE_ERROR_CODE.fullmatch(raw_error_code):
            return raw_error_code
        return type(exc).__name__[:80]


def new_ingestion_job(
    tenant_id: str,
    requested_by_user_id: str | None,
    *,
    requested_generation: str | None = None,
    max_attempts: int = 3,
) -> IngestionJob:
    now = datetime.now(UTC)
    if requested_generation is None:
        requested_generation = hashlib.sha256().hexdigest()
    return IngestionJob(
        id=str(uuid.uuid4()),
        tenant_id=tenant_id,
        requested_by_user_id=requested_by_user_id,
        status="pending",
        progress=0,
        attempt_count=0,
        max_attempts=max_attempts,
        requested_generation=requested_generation,
        rerun_requested=False,
        created_at=now,
        updated_at=now,
    )
