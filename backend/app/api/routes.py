import dataclasses
import datetime
import hashlib
import io
import logging
import os
import uuid
from pathlib import Path, PureWindowsPath
from time import perf_counter
from typing import Annotated
from zipfile import BadZipFile, ZipFile

from docx import Document as WordDocument
from docx.opc.exceptions import PackageNotFoundError
from docx.oxml.exceptions import InvalidXmlError
from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from lxml.etree import XMLSyntaxError
from pypdf import PdfReader
from pypdf.errors import PyPdfError
from qdrant_client.http.exceptions import (
    ApiException,
    ResponseHandlingException,
    UnexpectedResponse,
)
from sqlalchemy import case, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session
from starlette.concurrency import run_in_threadpool
from starlette.datastructures import UploadFile

from backend.app.api.dependencies import AuthContext, CurrentUser, DatabaseSession
from backend.app.core.config import Settings
from backend.app.models.auth import (
    DocumentPermission,
    DocumentRecord,
    IngestionJob,
    User,
    UserRole,
)
from backend.app.schemas.api import (
    AskRequest,
    AskResponse,
    CacheStatsResponse,
    DocumentDeleteResponse,
    DocumentInfo,
    DocumentListResponse,
    DocumentUploadResponse,
    EvaluationDatasetsResponse,
    EvaluationHealthResponse,
    EvaluationMetricsResponse,
    EvaluationRunRequest,
    EvaluationRunsResponse,
    HealthResponse,
    IngestionJobResponse,
    IngestResponse,
    MetricsSummaryResponse,
    RoutingStatusResponse,
    SystemSettingsResponse,
)
from backend.app.schemas.auth import (
    DocumentPermissionInput,
    DocumentPermissionsRequest,
    DocumentPermissionsResponse,
)
from backend.app.services.answer_provider import (
    ProviderBudgetExceededError,
    ProviderError,
    ProviderOutputTruncatedError,
)
from backend.app.services.auth_service import record_audit
from backend.app.services.document_loader import (
    DocumentLoader,
    DocumentLoadError,
    NoDocumentsFoundError,
)
from backend.app.services.document_permissions import (
    can_edit_document,
    get_document_record,
    permission_scope,
    permitted_document_ids,
    permitted_document_paths,
    record_document_owner,
    replace_document_permissions,
)
from backend.app.services.evaluation import DatasetRegistry, EvaluationRunner
from backend.app.services.evaluation_store import EvaluationStore
from backend.app.services.ingestion_worker import (
    document_generation_for_tenant,
    new_ingestion_job,
)
from backend.app.services.metrics_store import MetricsStore
from backend.app.services.rag_service import ConcurrentUpdateError, RagService

logger = logging.getLogger(__name__)
router = APIRouter()
_WINDOWS_RESERVED_NAMES = {
    "AUX",
    "CON",
    "NUL",
    "PRN",
    *(f"COM{number}" for number in range(1, 10)),
    *(f"LPT{number}" for number in range(1, 10)),
}


def _is_safe_filename(filename: str) -> bool:
    if (
        not filename
        or len(filename) > 255
        or filename in {".", ".."}
        or "/" in filename
        or "\\" in filename
        or any(ord(character) < 32 or character in '<>:"|?*' for character in filename)
        or filename.endswith((" ", "."))
        or PureWindowsPath(filename).name != filename
    ):
        return False
    return PureWindowsPath(filename).stem.upper() not in _WINDOWS_RESERVED_NAMES


def _display_path(path: Path) -> str:
    """Describe a storage location without disclosing the server's directory layout."""
    if not path.is_absolute():
        return path.as_posix()
    if path.is_relative_to(Path.cwd()):
        return path.relative_to(Path.cwd()).as_posix()
    return path.name


def get_rag_service(request: Request) -> RagService:
    service = getattr(request.app.state, "rag_service", None)
    if service is None:
        raise HTTPException(status_code=503, detail="RAG service is not ready.")
    return service


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_metrics_store(request: Request) -> MetricsStore:
    store = getattr(request.app.state, "metrics_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Metrics service is not ready.")
    return store


def get_tenant(
    request: Request,
    context: CurrentUser,
) -> AuthContext:
    request.app.state.rate_limiter.check(context.tenant_id)
    return context


def _require_role(context: AuthContext, *roles: UserRole) -> None:
    if context.role not in roles:
        raise HTTPException(status_code=403, detail="This account does not have permission.")


def _optional_float(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _optional_int(value: object) -> int | None:
    if isinstance(value, bool) or not isinstance(value, int):
        return None
    return value


def _optional_str(value: object) -> str | None:
    return value if isinstance(value, str) else None


def _ingestion_job_response(job: IngestionJob) -> IngestionJobResponse:
    return IngestionJobResponse(
        id=job.id,
        status=job.status,
        progress=job.progress,
        attempt_count=job.attempt_count,
        max_attempts=job.max_attempts,
        next_attempt_at=job.next_attempt_at.isoformat() if job.next_attempt_at else None,
        documents_ingested=job.documents_ingested,
        chunks_indexed=job.chunks_indexed,
        corpus_version=job.corpus_version,
        error_code=job.error_code,
        created_at=job.created_at.isoformat(),
        updated_at=job.updated_at.isoformat(),
        completed_at=job.completed_at.isoformat() if job.completed_at else None,
    )


def _active_ingestion_job(db: Session, tenant_id: str) -> IngestionJob | None:
    return db.scalar(
        select(IngestionJob)
        .where(
            IngestionJob.tenant_id == tenant_id,
            IngestionJob.status.in_(("pending", "processing")),
        )
        .order_by(IngestionJob.created_at, IngestionJob.id)
        .limit(1)
    )


def _coalesce_active_ingestion_job(
    db: Session,
    tenant_id: str,
    requested_generation: str,
) -> IngestionJob | None:
    for _ in range(3):
        job = _active_ingestion_job(db, tenant_id)
        if job is None or job.requested_generation == requested_generation:
            return job

        now = datetime.datetime.now(datetime.UTC)
        result = db.execute(
            update(IngestionJob)
            .where(
                IngestionJob.id == job.id,
                IngestionJob.tenant_id == tenant_id,
                IngestionJob.status.in_(("pending", "processing")),
            )
            .values(
                requested_generation=requested_generation,
                rerun_requested=case(
                    (IngestionJob.status == "processing", True),
                    else_=False,
                ),
                updated_at=now,
            )
        )
        if result.rowcount == 1:
            db.commit()
            db.refresh(job)
            return job

        db.rollback()
    raise HTTPException(status_code=409, detail="The ingestion queue changed; retry the request.")


def _log_ingestion_request(event: str, job: IngestionJob) -> None:
    tenant_fingerprint = hashlib.sha256(job.tenant_id.encode("utf-8")).hexdigest()[:12]
    logger.info(
        "event=%s job_id=%s tenant_fingerprint=%s status=%s",
        event,
        job.id,
        tenant_fingerprint,
        job.status,
        extra={
            "ingestion_event": event,
            "ingestion_job_id": job.id,
            "ingestion_tenant_fingerprint": tenant_fingerprint,
            "ingestion_status": job.status,
        },
    )


@router.get("/health", response_model=HealthResponse)
def health() -> HealthResponse:
    return HealthResponse(status="ok")


@router.get("/ready", response_model=HealthResponse)
def readiness(
    service: Annotated[RagService, Depends(get_rag_service)],
    settings: Annotated[Settings, Depends(get_settings)],
) -> HealthResponse:
    qdrant_client = getattr(service.vector_store, "client", None)
    if qdrant_client is not None:
        try:
            qdrant_client.get_collections()
        except (
            ApiException,
            OSError,
            ResponseHandlingException,
            RuntimeError,
            UnexpectedResponse,
        ) as exc:
            logger.warning("Qdrant readiness check failed (%s).", type(exc).__name__)
            raise HTTPException(status_code=503, detail="Vector storage is unavailable.") from exc
    routing_status = getattr(service.answer_provider, "status", None)
    if routing_status is not None:
        status = routing_status()
        tier_level = {"economy": 0, "standard": 1, "premium": 2}
        maximum_level = tier_level[status["maximum_tier"]]
        available = any(
            tier["enabled"] and tier["available"] and tier_level[tier_name] <= maximum_level
            for tier_name, tier in status["tiers"].items()
            if isinstance(tier, dict)
        )
        if not available:
            raise HTTPException(
                status_code=503,
                detail="No configured model tier is available.",
            )
    elif settings.LLM_PROVIDER != "mock" and settings.LLM_PROVIDER != "ollama":
        configured_key = {
            "openai": settings.OPENAI_API_KEY,
            "groq": settings.GROQ_API_KEY,
            "gemini": settings.GEMINI_API_KEY,
        }.get(settings.LLM_PROVIDER)
        if not configured_key:
            raise HTTPException(
                status_code=503, detail="Answer provider configuration is incomplete."
            )
    del service
    return HealthResponse(status="ready")


@router.post("/api/v1/ingest", response_model=IngestResponse)
def ingest_documents(
    service: Annotated[RagService, Depends(get_rag_service)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
) -> IngestResponse:
    _require_role(tenant, UserRole.ADMIN, UserRole.EDITOR)
    try:
        document_count, chunk_count, corpus_version = service.ingest(tenant.tenant_id)
    except NoDocumentsFoundError as exc:
        logger.info("Document ingestion was rejected for a tenant.")
        raise HTTPException(status_code=409, detail=str(exc)) from exc
    except DocumentLoadError as exc:
        logger.warning("Document ingestion could not read a corpus document.")
        raise HTTPException(
            status_code=422,
            detail="One or more corpus documents could not be read.",
        ) from exc
    metrics.record_cache_invalidation(tenant.tenant_id, "corpus_reindexed")
    return IngestResponse(
        documents_ingested=document_count,
        chunks_indexed=chunk_count,
        corpus_version=corpus_version,
    )


@router.post(
    "/api/v1/ingestion-jobs",
    response_model=IngestionJobResponse,
    status_code=202,
)
def create_ingestion_job(
    request: Request,
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    db: DatabaseSession,
) -> IngestionJobResponse:
    _require_role(tenant, UserRole.ADMIN, UserRole.EDITOR)
    ingestion_worker = getattr(request.app.state, "ingestion_worker", None)
    if ingestion_worker is None or not ingestion_worker.is_running:
        raise HTTPException(status_code=503, detail="Document processing is not ready.")
    requested_generation = document_generation_for_tenant(db, tenant.tenant_id)
    existing = _coalesce_active_ingestion_job(db, tenant.tenant_id, requested_generation)
    if existing is not None:
        _log_ingestion_request("ingestion.job.coalesced", existing)
        return _ingestion_job_response(existing)

    for attempt in range(2):
        job = new_ingestion_job(
            tenant.tenant_id,
            None if tenant.legacy else tenant.user_id,
            requested_generation=requested_generation,
        )
        db.add(job)
        record_audit(
            db,
            "document.ingestion_queued",
            actor_user_id=None if tenant.legacy else tenant.user_id,
            tenant_id=tenant.tenant_id,
            resource_type="ingestion_job",
            resource_id=job.id,
        )
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            existing = _coalesce_active_ingestion_job(db, tenant.tenant_id, requested_generation)
            if existing is not None:
                _log_ingestion_request("ingestion.job.coalesced", existing)
                return _ingestion_job_response(existing)
            if attempt == 1:
                raise
        else:
            db.refresh(job)
            _log_ingestion_request("ingestion.job.queued", job)
            return _ingestion_job_response(job)

    raise HTTPException(status_code=409, detail="The ingestion queue changed; retry the request.")


@router.get(
    "/api/v1/ingestion-jobs",
    response_model=list[IngestionJobResponse],
)
def list_ingestion_jobs(
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    db: DatabaseSession,
    limit: int = Query(default=20, ge=1, le=100),
) -> list[IngestionJobResponse]:
    jobs = db.scalars(
        select(IngestionJob)
        .where(IngestionJob.tenant_id == tenant.tenant_id)
        .order_by(IngestionJob.created_at.desc(), IngestionJob.id.desc())
        .limit(limit)
    ).all()
    return [_ingestion_job_response(job) for job in jobs]


@router.get(
    "/api/v1/ingestion-jobs/{job_id}",
    response_model=IngestionJobResponse,
)
def get_ingestion_job(
    job_id: str,
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    db: DatabaseSession,
) -> IngestionJobResponse:
    job = db.scalar(
        select(IngestionJob).where(
            IngestionJob.id == job_id,
            IngestionJob.tenant_id == tenant.tenant_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Ingestion job was not found.")
    return _ingestion_job_response(job)


@router.post(
    "/api/v1/ingestion-jobs/{job_id}/retry",
    response_model=IngestionJobResponse,
)
def retry_ingestion_job(
    job_id: str,
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    db: DatabaseSession,
) -> IngestionJobResponse:
    _require_role(tenant, UserRole.ADMIN, UserRole.EDITOR)
    job = db.scalar(
        select(IngestionJob).where(
            IngestionJob.id == job_id,
            IngestionJob.tenant_id == tenant.tenant_id,
        )
    )
    if job is None:
        raise HTTPException(status_code=404, detail="Ingestion job was not found.")
    now = datetime.datetime.now(datetime.UTC)
    try:
        result = db.execute(
            update(IngestionJob)
            .where(
                IngestionJob.id == job_id,
                IngestionJob.tenant_id == tenant.tenant_id,
                IngestionJob.status == "failed",
            )
            .values(
                status="pending",
                progress=0,
                attempt_count=0,
                lease_id=None,
                requested_generation=document_generation_for_tenant(db, tenant.tenant_id),
                rerun_requested=False,
                next_attempt_at=None,
                error_code=None,
                completed_at=None,
                updated_at=now,
            )
        )
        if result.rowcount != 1:
            db.rollback()
            raise HTTPException(
                status_code=409, detail="Only failed ingestion jobs can be retried."
            )
    except IntegrityError as exc:
        db.rollback()
        raise HTTPException(
            status_code=409,
            detail="Another ingestion job is already active for this tenant.",
        ) from exc
    record_audit(
        db,
        "document.ingestion_retried",
        actor_user_id=None if tenant.legacy else tenant.user_id,
        tenant_id=tenant.tenant_id,
        resource_type="ingestion_job",
        resource_id=job.id,
    )
    db.commit()
    db.refresh(job)
    _log_ingestion_request("ingestion.job.retried", job)
    return _ingestion_job_response(job)


def _permission_refresher(request: Request, tenant: AuthContext):
    """Re-read the caller's permissions in a fresh session, after a concurrent change."""

    def refresh() -> tuple[list[str] | None, str]:
        with request.app.state.db_session_factory() as session:
            context = tenant
            if not tenant.legacy:
                user = session.scalar(
                    select(User).where(
                        User.id == tenant.user_id,
                        User.tenant_id == tenant.tenant_id,
                    )
                )
                if user is None or not user.is_active:
                    return [], f"revoked:{tenant.tenant_id}:{tenant.user_id}"
                context = dataclasses.replace(tenant, role=UserRole(user.role))
            return permitted_document_ids(session, context), permission_scope(session, context)

    return refresh


@router.post("/api/v1/ask", response_model=AskResponse)
def ask(
    payload: AskRequest,
    request: Request,
    response: Response,
    service: Annotated[RagService, Depends(get_rag_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
    db: DatabaseSession,
) -> AskResponse:
    supplied_request_id = request.headers.get("X-Request-ID", "")
    try:
        request_id = str(uuid.UUID(supplied_request_id))
    except (ValueError, AttributeError):
        request_id = str(uuid.uuid4())
    response.headers["X-Request-ID"] = request_id
    started = perf_counter()
    try:
        document_ids = permitted_document_ids(db, tenant)
        result = service.ask(
            payload.query,
            payload.top_k or settings.top_k,
            tenant.tenant_id,
            allowed_document_ids=document_ids,
            permission_scope=permission_scope(db, tenant),
            bypass_cache=payload.bypass_cache,
            task_type=payload.task_type,
            request_id=request_id,
            conversation_context=[turn.model_dump() for turn in payload.conversation_context],
            refresh_permissions=_permission_refresher(request, tenant),
        )
    except ConcurrentUpdateError as exc:
        logger.info("Documents or permissions changed while answering; asking client to retry.")
        raise HTTPException(
            status_code=503,
            detail="The documents or permissions changed while answering. Please retry.",
            headers={"Retry-After": "1"},
        ) from exc
    except ProviderBudgetExceededError as exc:
        logger.warning("Model routing could not satisfy the configured cost budget.")
        raise HTTPException(
            status_code=503,
            detail="No configured model fits the current cost budget.",
        ) from exc
    except ProviderOutputTruncatedError as exc:
        logger.warning("Answer provider output reached the output-token limit.")
        raise HTTPException(
            status_code=502,
            detail=(
                "The answer was cut off at the output-token limit. Ask a narrower question, "
                "or raise PROVIDER_MAX_OUTPUT_TOKENS."
            ),
        ) from exc
    except ProviderError as exc:
        logger.warning("Configured answer provider failed (%s).", type(exc).__name__)
        raise HTTPException(
            status_code=502,
            detail="The configured answer provider is temporarily unavailable.",
        ) from exc
    elapsed_ms = (perf_counter() - started) * 1000
    result["response_latency_ms"] = elapsed_ms
    metrics.record(
        tenant.tenant_id,
        elapsed_ms,
        bool(result.get("cache_hit", False)),
        "cache" if result.get("cache_hit", False) else str(result.get("route", "cheap")),
        bool(result.get("escalated", False)),
        _optional_float(result.get("cost_usd")),
        _optional_int(result.get("input_tokens")),
        _optional_int(result.get("output_tokens")),
        str(result.get("cache_status", "miss")),
        float(result.get("estimated_savings_usd", 0.0)),
        request_id=str(result.get("request_id") or request_id),
        selected_provider=_optional_str(result.get("selected_provider")),
        selected_model=_optional_str(result.get("selected_model")),
        selected_tier=_optional_str(result.get("selected_tier")),
        routing_reason=_optional_str(result.get("routing_reason")),
        fallback_applied=bool(result.get("fallback_applied", False)),
        cost_status=str(result.get("cost_status", "unknown")),
        token_usage_status=str(result.get("token_usage_status", "unknown")),
        cost_estimation_source=_optional_str(result.get("cost_estimation_source")),
    )
    return AskResponse.model_validate(result)


@router.get("/api/v1/settings", response_model=SystemSettingsResponse)
def get_system_settings(
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[RagService, Depends(get_rag_service)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
) -> SystemSettingsResponse:
    _require_role(tenant, UserRole.ADMIN)
    return SystemSettingsResponse(
        app_name=settings.APP_NAME,
        app_env=settings.APP_ENV,
        log_level=settings.LOG_LEVEL,
        corpus_dir=_display_path(service.tenant_documents_dir(tenant.tenant_id)),
        corpus_version=(service.vector_store.current_corpus_version(tenant.tenant_id) or "none")
        if hasattr(service.vector_store, "current_corpus_version")
        else settings.CORPUS_VERSION,
        embedding_model=settings.embedding_model,
        embedding_dimension=settings.EMBEDDING_DIMENSION,
        qdrant_local_path=_display_path(settings.qdrant_path),
        qdrant_collection=settings.qdrant_collection,
        semantic_cache_enabled=settings.SEMANTIC_CACHE_ENABLED,
        cache_threshold=settings.SEMANTIC_CACHE_THRESHOLD,
        cache_ttl_seconds=settings.SEMANTIC_CACHE_TTL_SECONDS,
        llm_provider=settings.LLM_PROVIDER,
        cheap_model=settings.CHEAP_MODEL_NAME,
        strong_model=settings.STRONG_MODEL_NAME,
        escalation_enabled=settings.ESCALATION_ENABLED,
        cheap_input_price=settings.CHEAP_MODEL_INPUT_PRICE_PER_1M,
        cheap_output_price=settings.CHEAP_MODEL_OUTPUT_PRICE_PER_1M,
        strong_input_price=settings.STRONG_MODEL_INPUT_PRICE_PER_1M,
        strong_output_price=settings.STRONG_MODEL_OUTPUT_PRICE_PER_1M,
        routing_enabled=settings.ROUTING_ENABLED,
        maximum_model_tier=settings.MAX_MODEL_TIER,
        tenant_auth_enabled=settings.AUTHENTICATION_REQUIRED,
    )


@router.get("/api/v1/documents", response_model=DocumentListResponse)
def list_documents(
    settings: Annotated[Settings, Depends(get_settings)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    db: DatabaseSession,
) -> DocumentListResponse:
    doc_dir = settings.tenant_documents_dir(tenant.tenant_id)
    docs: list[DocumentInfo] = []
    allowed_paths = permitted_document_paths(db, tenant)
    if doc_dir.exists() and doc_dir.is_dir():
        for file_path in sorted(doc_dir.iterdir()):
            relative_path = file_path.relative_to(doc_dir).as_posix()
            if (
                file_path.is_file()
                and file_path.suffix.lower() in {".txt", ".pdf", ".docx"}
                and (allowed_paths is None or relative_path in allowed_paths)
            ):
                stat = file_path.stat()
                modified = datetime.datetime.fromtimestamp(stat.st_mtime, tz=datetime.UTC)
                record = get_document_record(db, tenant.tenant_id, relative_path)
                docs.append(
                    DocumentInfo(
                        name=file_path.name,
                        path=file_path.name,
                        size_bytes=stat.st_size,
                        extension=file_path.suffix.lower(),
                        modified_at=modified.strftime("%Y-%m-%d %H:%M:%S UTC"),
                        can_edit=can_edit_document(db, tenant, relative_path),
                        version=record.version if record is not None else 1,
                    )
                )
    return DocumentListResponse(
        documents=docs, total_count=len(docs), corpus_dir=_display_path(doc_dir)
    )


@router.post("/api/v1/documents/upload", response_model=DocumentUploadResponse)
async def upload_document(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[RagService, Depends(get_rag_service)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
    db: DatabaseSession,
) -> DocumentUploadResponse:
    _require_role(tenant, UserRole.ADMIN, UserRole.EDITOR)
    form = await request.form(max_files=1, max_fields=0)
    try:
        file = form.get("file")
        if len(form) != 1 or not isinstance(file, UploadFile):
            raise HTTPException(
                status_code=400,
                detail="Upload exactly one document using the multipart field 'file'.",
            )
        # Parsing and the tenant lock can block for a long time; never do that on the event loop.
        result = await run_in_threadpool(_persist_document, file, settings, service, tenant, db)
        metrics.record_cache_invalidation(tenant.tenant_id, "document_uploaded")
        return result
    finally:
        await form.close()


def _persist_document(
    file: UploadFile,
    settings: Settings,
    service: RagService,
    tenant: AuthContext,
    db: Session,
) -> DocumentUploadResponse:
    filename = file.filename or ""
    if not _is_safe_filename(filename):
        raise HTTPException(status_code=400, detail="A safe document filename is required.")
    suffix = Path(filename).suffix.lower()
    if suffix not in {".txt", ".pdf", ".docx"}:
        raise HTTPException(
            status_code=400,
            detail="Unsupported file format. Only .txt, .pdf, and .docx files are accepted.",
        )

    content = bytearray()
    while len(content) <= settings.max_document_bytes:
        block = file.file.read(min(64 * 1024, settings.max_document_bytes + 1 - len(content)))
        if not block:
            break
        content.extend(block)
    if len(content) > settings.max_document_bytes:
        raise HTTPException(
            status_code=413,
            detail=f"File exceeds maximum allowed size ({settings.max_document_bytes} bytes).",
        )

    if not content:
        raise HTTPException(status_code=400, detail="The uploaded document is empty.")
    if suffix == ".txt":
        try:
            bytes(content).decode("utf-8")
        except UnicodeDecodeError as exc:
            raise HTTPException(
                status_code=400, detail="TXT files must use UTF-8 encoding."
            ) from exc
    elif suffix == ".pdf":
        try:
            if not PdfReader(io.BytesIO(content), strict=True).pages:
                raise HTTPException(status_code=400, detail="The uploaded PDF has no pages.")
        except (PyPdfError, ValueError) as exc:
            raise HTTPException(
                status_code=400, detail="The uploaded PDF file is malformed."
            ) from exc
    else:
        try:
            with ZipFile(io.BytesIO(content)) as archive:
                expanded_size = sum(item.file_size for item in archive.infolist())
                if "word/document.xml" not in archive.namelist() or expanded_size > min(
                    settings.max_document_bytes * 20, 100 * 1024 * 1024
                ):
                    raise HTTPException(
                        status_code=400,
                        detail="The uploaded DOCX file is malformed or expands beyond the limit.",
                    )
            WordDocument(io.BytesIO(content))
        except (
            BadZipFile,
            InvalidXmlError,
            KeyError,
            PackageNotFoundError,
            XMLSyntaxError,
            ValueError,
        ) as exc:
            raise HTTPException(
                status_code=400, detail="The uploaded DOCX file is malformed."
            ) from exc

    with service.tenant_corpus_lock(tenant.tenant_id):
        doc_dir = settings.tenant_documents_dir(tenant.tenant_id)
        doc_dir.mkdir(parents=True, exist_ok=True)
        target_path = doc_dir / filename
        if target_path.is_symlink():
            raise HTTPException(
                status_code=403,
                detail="Symbolic-link documents cannot be replaced.",
            )
        replacing_existing = target_path.exists()
        if replacing_existing and not can_edit_document(db, tenant, filename):
            raise HTTPException(
                status_code=403,
                detail="You do not have edit access to this document.",
            )
        if replacing_existing and target_path.resolve().name != filename:
            raise HTTPException(
                status_code=409,
                detail="A document whose name differs only in letter case already exists.",
            )
        content_hash = hashlib.sha256(content).hexdigest()
        duplicate = db.scalar(
            select(DocumentRecord.id).where(
                DocumentRecord.tenant_id == tenant.tenant_id,
                DocumentRecord.content_hash == content_hash,
                DocumentRecord.source_path != filename,
            )
        )
        if duplicate is not None:
            raise HTTPException(
                status_code=409,
                detail="A document with identical content already exists in this tenant.",
            )
        temporary_path = doc_dir / f".upload-{uuid.uuid4().hex}.tmp"
        try:
            temporary_path.write_bytes(content)
            os.replace(temporary_path, target_path)
            service.invalidate_tenant(tenant.tenant_id)
        except OSError as exc:
            logger.error("Document upload failed (%s).", type(exc).__name__)
            raise HTTPException(status_code=500, detail="The document could not be saved.") from exc
        finally:
            if temporary_path.exists():
                temporary_path.unlink()

        record_document_owner(
            db,
            tenant.tenant_id,
            filename,
            tenant.user_id,
            content_hash=content_hash,
            replacing_existing=replacing_existing,
        )
        record_audit(
            db,
            "document.uploaded",
            actor_user_id=tenant.user_id,
            tenant_id=tenant.tenant_id,
            resource_type="document",
            resource_id=filename,
        )
        db.commit()
    return DocumentUploadResponse(
        filename=filename,
        size_bytes=len(content),
        message=f"Document '{filename}' uploaded successfully.",
    )


@router.delete("/api/v1/documents/{filename}", response_model=DocumentDeleteResponse)
def delete_document(
    filename: str,
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[RagService, Depends(get_rag_service)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
    db: DatabaseSession,
) -> DocumentDeleteResponse:
    if (
        not _is_safe_filename(filename)
        or Path(filename).suffix.lower() not in DocumentLoader.supported_suffixes
    ):
        raise HTTPException(status_code=400, detail="A safe document filename is required.")
    with service.tenant_corpus_lock(tenant.tenant_id):
        doc_dir = settings.tenant_documents_dir(tenant.tenant_id)
        raw_path = doc_dir / filename
        if raw_path.is_symlink():
            raise HTTPException(
                status_code=403, detail="Symbolic-link documents cannot be deleted."
            )
        target_path = raw_path.resolve()
        if target_path.parent != doc_dir.resolve():
            raise HTTPException(status_code=403, detail="Access denied.")
        # Case-insensitive filesystems also match other spellings, which have no document record.
        if not target_path.is_file() or target_path.name != filename:
            raise HTTPException(status_code=404, detail="Document not found.")
        if not can_edit_document(db, tenant, filename):
            raise HTTPException(
                status_code=403, detail="You do not have edit access to this document."
            )
        target_path.unlink()
        reindex_required = any(
            path.is_file() and path.suffix.lower() in DocumentLoader.supported_suffixes
            for path in doc_dir.iterdir()
        )
        service.invalidate_tenant(tenant.tenant_id)
        metrics.record_cache_invalidation(tenant.tenant_id, "document_deleted")
        record = get_document_record(db, tenant.tenant_id, filename)
        if record is not None:
            db.delete(record)
        record_audit(
            db,
            "document.deleted",
            actor_user_id=tenant.user_id,
            tenant_id=tenant.tenant_id,
            resource_type="document",
            resource_id=filename,
        )
        db.commit()
    return DocumentDeleteResponse(
        filename=filename,
        message=f"Document '{filename}' was deleted from the corpus.",
        reindex_required=reindex_required,
    )


@router.get("/api/v1/metrics", response_model=MetricsSummaryResponse)
def get_metrics_summary(
    service: Annotated[RagService, Depends(get_rag_service)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
) -> MetricsSummaryResponse:
    snapshot = metrics.snapshot(tenant.tenant_id)
    eligible_cache_requests = snapshot["cache_hits"] + snapshot["cache_misses"]
    return MetricsSummaryResponse(
        total_requests=snapshot["total_requests"],
        cache_hit_count=snapshot["cache_hits"],
        cache_miss_count=snapshot["cache_misses"],
        cache_hit_rate=round(snapshot["cache_hits"] / eligible_cache_requests * 100, 2)
        if eligible_cache_requests
        else 0.0,
        avg_latency_ms=round(snapshot["avg_latency_ms"], 2),
        p50_latency_ms=round(snapshot["p50_latency_ms"], 2),
        p95_latency_ms=round(snapshot["p95_latency_ms"], 2),
        total_cost_usd=(
            round(snapshot["total_cost_usd"], 8) if snapshot["total_cost_usd"] is not None else None
        ),
        estimated_cost_usd=(
            round(snapshot["estimated_cost_usd"], 8)
            if snapshot["estimated_cost_usd"] is not None
            else None
        ),
        actual_cost_usd=(
            round(snapshot["actual_cost_usd"], 8)
            if snapshot["actual_cost_usd"] is not None
            else None
        ),
        cost_unknown_requests=snapshot["cost_unknown_requests"],
        token_usage_unknown_requests=snapshot["token_usage_unknown_requests"],
        model_usage=snapshot["model_usage"],
        cheap_route_count=snapshot["cheap_routes"],
        strong_route_count=snapshot["strong_routes"],
        escalated_count=snapshot["escalated"],
        total_input_tokens=snapshot["input_tokens"],
        total_output_tokens=snapshot["output_tokens"],
        indexed_documents=service.document_count(tenant.tenant_id),
        indexed_chunks=service.chunk_count(tenant.tenant_id),
    )


@router.get("/api/v1/cache/stats", response_model=CacheStatsResponse)
def get_cache_stats(
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[RagService, Depends(get_rag_service)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
) -> CacheStatsResponse:
    version = getattr(service.vector_store, "current_corpus_version", lambda _tenant: None)(
        tenant.tenant_id
    )
    snapshot = metrics.snapshot(tenant.tenant_id)
    count_entries = getattr(service.vector_store, "cache_entry_count", None)
    total_entries = count_entries(tenant.tenant_id, version) if version and count_entries else 0
    return CacheStatsResponse(
        enabled=settings.SEMANTIC_CACHE_ENABLED,
        threshold=settings.SEMANTIC_CACHE_THRESHOLD,
        ttl_seconds=settings.SEMANTIC_CACHE_TTL_SECONDS,
        total_entries=total_entries,
        hits=snapshot["cache_hits"],
        misses=snapshot["cache_misses"],
        exact_hits=snapshot["exact_cache_hits"],
        semantic_hits=snapshot["semantic_cache_hits"],
        invalidations=snapshot["cache_invalidations"],
        bypasses=snapshot["cache_bypasses"],
        hit_rate=round(
            snapshot["cache_hits"] / (snapshot["cache_hits"] + snapshot["cache_misses"]) * 100,
            2,
        )
        if snapshot["cache_hits"] + snapshot["cache_misses"]
        else 0.0,
        estimated_savings_usd=round(snapshot["estimated_cache_savings_usd"], 8),
        corpus_version=version or "none",
    )


@router.post("/api/v1/cache/invalidate")
def invalidate_cache(
    service: Annotated[RagService, Depends(get_rag_service)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
) -> dict[str, str]:
    _require_role(tenant, UserRole.ADMIN, UserRole.EDITOR)
    service.invalidate_cache(tenant.tenant_id)
    metrics.record_cache_invalidation(tenant.tenant_id, "manual")
    return {"status": "success", "message": "Tenant cache invalidated."}


@router.get("/api/v1/routing/status", response_model=RoutingStatusResponse)
def get_routing_status(
    service: Annotated[RagService, Depends(get_rag_service)],
    settings: Annotated[Settings, Depends(get_settings)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
) -> RoutingStatusResponse:
    _require_role(tenant, UserRole.ADMIN)
    status = getattr(service.answer_provider, "status", None)
    if status is None:
        return RoutingStatusResponse(
            enabled=False,
            maximum_tier=settings.MAX_MODEL_TIER,
            tiers={},
            fallback_configured=False,
        )
    return RoutingStatusResponse.model_validate(status())


def _evaluation_registry(settings: Settings) -> DatasetRegistry:
    return DatasetRegistry(
        settings.EVALUATION_DATASET_DIR,
        settings.EVALUATION_MAX_DATASET_BYTES,
        settings.EVALUATION_MAX_CASES,
    )


def _evaluation_store(request: Request) -> EvaluationStore:
    store = getattr(request.app.state, "evaluation_store", None)
    if store is None:
        raise HTTPException(status_code=503, detail="Evaluation storage is not ready.")
    return store


@router.get(
    "/api/v1/evaluation/health",
    response_model=EvaluationHealthResponse,
)
def evaluation_health(
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
) -> EvaluationHealthResponse:
    _require_role(tenant, UserRole.ADMIN)
    try:
        dataset_count = len(_evaluation_registry(settings).list())
    except (ValueError, OSError):
        dataset_count = 0
    ready = dataset_count > 0 and getattr(request.app.state, "evaluation_store", None) is not None
    return EvaluationHealthResponse(
        status="ready" if ready else "unavailable",
        dataset_count=dataset_count,
        provider_calls_enabled=settings.EVALUATION_ALLOW_PROVIDER_CALLS,
        maximum_cases_per_run=settings.EVALUATION_MAX_CASES,
    )


@router.get(
    "/api/v1/evaluation/datasets",
    response_model=EvaluationDatasetsResponse,
)
def evaluation_datasets(
    settings: Annotated[Settings, Depends(get_settings)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
) -> EvaluationDatasetsResponse:
    _require_role(tenant, UserRole.ADMIN)
    try:
        return EvaluationDatasetsResponse(datasets=_evaluation_registry(settings).list())
    except (ValueError, OSError) as exc:
        raise HTTPException(status_code=503, detail="Evaluation datasets are unavailable.") from exc


@router.post("/api/v1/evaluation/run")
def run_evaluation(
    payload: EvaluationRunRequest,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[RagService, Depends(get_rag_service)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    store: Annotated[EvaluationStore, Depends(_evaluation_store)],
) -> dict[str, object]:
    _require_role(tenant, UserRole.ADMIN)
    semaphore = getattr(request.app.state, "evaluation_semaphore", None)
    if semaphore is None or not semaphore.acquire(blocking=False):
        raise HTTPException(
            status_code=409,
            detail="Another evaluation is running; retry after it completes.",
        )
    try:
        try:
            dataset = _evaluation_registry(settings).load(payload.dataset_id)
        except FileNotFoundError as exc:
            raise HTTPException(
                status_code=404, detail="Evaluation dataset was not found."
            ) from exc
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        runner = EvaluationRunner(
            settings,
            store,
            embedder=service.embedder,
            reranker=getattr(service, "reranker", None),
            allow_provider_calls=settings.EVALUATION_ALLOW_PROVIDER_CALLS,
        )
        try:
            return runner.run(
                dataset,
                tenant.tenant_id,
                k_values=payload.k_values,
                compare_cache=payload.compare_cache,
                compare_retrieval=payload.compare_retrieval,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        except Exception as exc:
            logger.error(
                "Evaluation request failed run for tenant fingerprint=%s error=%s",
                hashlib.sha256(tenant.tenant_id.encode("utf-8")).hexdigest()[:12],
                type(exc).__name__,
            )
            raise HTTPException(
                status_code=500,
                detail="Evaluation failed; consult the run history for a safe error code.",
            ) from exc
    finally:
        semaphore.release()


@router.get(
    "/api/v1/evaluation/results",
    response_model=EvaluationRunsResponse,
)
def evaluation_results(
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    store: Annotated[EvaluationStore, Depends(_evaluation_store)],
    limit: int = Query(default=50, ge=1, le=100),
) -> EvaluationRunsResponse:
    _require_role(tenant, UserRole.ADMIN)
    return EvaluationRunsResponse(runs=store.list_runs(tenant.tenant_id, limit))


@router.get("/api/v1/evaluation/results/{run_id}")
def evaluation_result_detail(
    run_id: str,
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    store: Annotated[EvaluationStore, Depends(_evaluation_store)],
) -> dict[str, object]:
    _require_role(tenant, UserRole.ADMIN)
    result = store.get_run(run_id, tenant.tenant_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Evaluation run was not found.")
    return result


@router.get(
    "/api/v1/evaluation/metrics",
    response_model=EvaluationMetricsResponse,
)
def evaluation_metrics(
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    store: Annotated[EvaluationStore, Depends(_evaluation_store)],
) -> EvaluationMetricsResponse:
    _require_role(tenant, UserRole.ADMIN)
    return EvaluationMetricsResponse.model_validate(store.aggregate(tenant.tenant_id))


@router.get("/api/v1/evaluation/compare")
def compare_evaluations(
    left_run_id: str,
    right_run_id: str,
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    store: Annotated[EvaluationStore, Depends(_evaluation_store)],
) -> dict[str, object]:
    _require_role(tenant, UserRole.ADMIN)
    left = store.get_run(left_run_id, tenant.tenant_id)
    right = store.get_run(right_run_id, tenant.tenant_id)
    if left is None or right is None:
        raise HTTPException(status_code=404, detail="Evaluation run was not found.")
    warnings = []
    for key, warning in (
        ("dataset_id", "Runs use different datasets."),
        ("dataset_version", "Runs use different dataset versions."),
        ("configuration", "Runs use different model or evaluation configurations."),
    ):
        if left.get(key) != right.get(key):
            warnings.append(warning)
    return {
        "left_run_id": left_run_id,
        "right_run_id": right_run_id,
        "comparable": not warnings,
        "warnings": warnings,
        "left": {
            key: left.get(key)
            for key in ("retrieval", "answer_quality", "latency", "cost", "cache", "routing")
        },
        "right": {
            key: right.get(key)
            for key in ("retrieval", "answer_quality", "latency", "cost", "cache", "routing")
        },
    }


@router.get(
    "/api/v1/documents/{filename}/permissions",
    response_model=DocumentPermissionsResponse,
)
def get_document_permissions(
    filename: str,
    settings: Annotated[Settings, Depends(get_settings)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    db: DatabaseSession,
) -> DocumentPermissionsResponse:
    _require_role(tenant, UserRole.ADMIN)
    if not _is_safe_filename(filename):
        raise HTTPException(status_code=400, detail="A safe document filename is required.")
    document_path = settings.tenant_documents_dir(tenant.tenant_id) / filename
    if not document_path.is_file() or document_path.is_symlink():
        raise HTTPException(status_code=404, detail="Document not found.")
    record = get_document_record(db, tenant.tenant_id, filename)
    if record is None:
        return DocumentPermissionsResponse(permissions=[])
    permissions = db.scalars(
        select(DocumentPermission).where(DocumentPermission.document_id == record.id)
    ).all()
    return DocumentPermissionsResponse(
        permissions=[
            DocumentPermissionInput(
                user_id=permission.user_id,
                can_read=permission.can_read,
                can_edit=permission.can_edit,
            )
            for permission in permissions
        ]
    )


@router.put(
    "/api/v1/documents/{filename}/permissions",
    response_model=DocumentPermissionsResponse,
)
def set_document_permissions(
    filename: str,
    payload: DocumentPermissionsRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    service: Annotated[RagService, Depends(get_rag_service)],
    tenant: Annotated[AuthContext, Depends(get_tenant)],
    metrics: Annotated[MetricsStore, Depends(get_metrics_store)],
    db: DatabaseSession,
) -> DocumentPermissionsResponse:
    _require_role(tenant, UserRole.ADMIN)
    if not _is_safe_filename(filename):
        raise HTTPException(status_code=400, detail="A safe document filename is required.")
    document_path = settings.tenant_documents_dir(tenant.tenant_id) / filename
    if not document_path.is_file() or document_path.is_symlink():
        raise HTTPException(status_code=404, detail="Document not found.")
    record = get_document_record(db, tenant.tenant_id, filename)
    if record is None:
        record = DocumentRecord(
            id=str(uuid.uuid4()),
            tenant_id=tenant.tenant_id,
            source_path=filename,
            owner_user_id=None,
            created_at=datetime.datetime.now(datetime.UTC),
            updated_at=datetime.datetime.now(datetime.UTC),
        )
        db.add(record)
        db.flush()
    replace_document_permissions(
        db,
        tenant,
        record,
        [
            (permission.user_id, permission.can_read, permission.can_edit)
            for permission in payload.permissions
        ],
    )
    service.invalidate_cache(tenant.tenant_id)
    metrics.record_cache_invalidation(tenant.tenant_id, "permissions_changed")
    return DocumentPermissionsResponse(permissions=payload.permissions)
