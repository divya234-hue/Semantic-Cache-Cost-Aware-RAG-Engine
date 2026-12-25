import logging
import threading
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy import inspect
from starlette.types import ASGIApp, Message, Receive, Scope, Send

from backend.app.api.auth_routes import router as auth_router
from backend.app.api.routes import router
from backend.app.core.config import Settings
from backend.app.core.database import Base, create_database_engine, create_session_factory
from backend.app.core.security import TenantRateLimiter
from backend.app.models import auth as auth_models  # noqa: F401
from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.embeddings import SentenceTransformerEmbedder
from backend.app.services.evaluation_store import EvaluationStore
from backend.app.services.ingestion_worker import IngestionWorker
from backend.app.services.metrics_store import MetricsStore
from backend.app.services.model_router import ModelRouter
from backend.app.services.rag_service import RagService
from backend.app.services.retrieval import CrossEncoderReranker

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s %(message)s",
)


# Every request other than a document upload is a small JSON or form payload.
_MAX_REQUEST_BODY_BYTES = 1024 * 1024


class RequestSizeExceeded(Exception):
    pass


class RequestSizeLimitMiddleware:
    def __init__(self, app: ASGIApp, max_file_bytes: int) -> None:
        self.app = app
        self.max_upload_bytes = max_file_bytes + 1024 * 1024

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        is_upload = scope["method"] == "POST" and scope["path"] == "/api/v1/documents/upload"
        max_request_bytes = self.max_upload_bytes if is_upload else _MAX_REQUEST_BODY_BYTES

        content_length = next(
            (
                value
                for name, value in scope.get("headers", [])
                if name.lower() == b"content-length"
            ),
            None,
        )
        if content_length is not None:
            try:
                if int(content_length) > max_request_bytes:
                    await self._reject(send)
                    return
            except ValueError:
                await self._reject(send, 400, b'{"detail":"Invalid Content-Length."}')
                return

        total_bytes = 0

        async def limited_receive() -> Message:
            nonlocal total_bytes
            message = await receive()
            total_bytes += len(message.get("body", b""))
            if total_bytes > max_request_bytes:
                raise RequestSizeExceeded
            return message

        try:
            await self.app(scope, limited_receive, send)
        except RequestSizeExceeded:
            await self._reject(send)

    @staticmethod
    async def _reject(
        send: Send,
        status_code: int = 413,
        body: bytes = b'{"detail":"The request exceeds the configured size limit."}',
    ) -> None:
        await send(
            {
                "type": "http.response.start",
                "status": status_code,
                "headers": [(b"content-type", b"application/json")],
            }
        )
        await send({"type": "http.response.body", "body": body})


class LazyASGIApplication:
    def __init__(self) -> None:
        self._application: ASGIApp | None = None
        self._lock = threading.Lock()

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if self._application is None:
            with self._lock:
                if self._application is None:
                    self._application = create_app()
        await self._application(scope, receive, send)


def build_rag_service(
    settings: Settings,
    metrics_store: MetricsStore | None = None,
) -> RagService:
    embedder = SentenceTransformerEmbedder(settings.embedding_model, settings.EMBEDDING_DEVICE)
    qdrant_path: str | None = None
    qdrant_url: str | None = None
    if settings.QDRANT_USE_LOCAL_STORAGE:
        settings.qdrant_path.parent.mkdir(parents=True, exist_ok=True)
        qdrant_path = str(settings.qdrant_path)
    else:
        qdrant_url = settings.qdrant_url
    vector_store = QdrantVectorStore(
        path=qdrant_path,
        collection_name=settings.qdrant_collection,
        vector_size=embedder.dimension,
        url=qdrant_url,
        api_key=settings.QDRANT_API_KEY,
        cache_collection_name=settings.QDRANT_COLLECTION_CACHE,
    )
    answer_provider = ModelRouter(
        settings,
        metrics_store,
    )
    return RagService(
        loader=DocumentLoader(settings.documents_dir, settings.max_document_bytes),
        chunker=TextChunker(
            tokenizer=embedder.tokenizer,
            chunk_size_tokens=settings.chunk_size_tokens,
            overlap_tokens=settings.chunk_overlap_tokens,
        ),
        embedder=embedder,
        vector_store=vector_store,
        answer_provider=answer_provider,
        min_retrieval_score=settings.min_retrieval_score,
        semantic_cache_enabled=settings.SEMANTIC_CACHE_ENABLED,
        cache_threshold=settings.SEMANTIC_CACHE_THRESHOLD,
        cache_ttl_seconds=settings.SEMANTIC_CACHE_TTL_SECONDS,
        confidence_threshold=settings.CONFIDENCE_THRESHOLD,
        tenant_isolation_enabled=settings.REQUIRE_TENANT_AUTH,
        retrieval_candidate_multiplier=settings.RETRIEVAL_CANDIDATE_MULTIPLIER,
        rrf_rank_constant=settings.RRF_RANK_CONSTANT,
        reranker=(
            CrossEncoderReranker(settings.RERANKER_MODEL_NAME)
            if settings.RERANKER_ENABLED
            else None
        ),
        retrieval_intelligence_enabled=settings.RETRIEVAL_INTELLIGENCE_ENABLED,
        query_rewriting_enabled=settings.QUERY_REWRITING_ENABLED,
        multi_query_retrieval_enabled=settings.MULTI_QUERY_RETRIEVAL_ENABLED,
        adaptive_top_k_enabled=settings.ADAPTIVE_TOP_K_ENABLED,
        contextual_compression_enabled=settings.CONTEXTUAL_COMPRESSION_ENABLED,
        multi_query_max_queries=settings.RETRIEVAL_MULTI_QUERY_MAX_QUERIES,
        answerability_check_enabled=settings.ANSWERABILITY_CHECK_ENABLED,
        default_tenant_id=settings.DEFAULT_TENANT_ID,
    )


def create_app(
    settings: Settings | None = None,
    service: RagService | None = None,
) -> FastAPI:
    app_settings = settings or Settings()
    logging.getLogger().setLevel(app_settings.LOG_LEVEL)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        app.state.settings = app_settings
        try:
            metrics_store = MetricsStore(
                app_settings.metrics_db_path,
                app_settings.MAX_METRIC_RECORDS,
            )
            app.state.metrics_store = metrics_store
            evaluation_store = EvaluationStore(
                app_settings.evaluation_db_path,
                app_settings.EVALUATION_RETENTION_RUNS,
            )
            app.state.evaluation_store = evaluation_store
            app.state.evaluation_semaphore = threading.BoundedSemaphore(1)
            engine = create_database_engine(app_settings.DATABASE_URL)
            app.state.db_engine = engine
            app.state.db_session_factory = create_session_factory(engine)
            if app_settings.APP_ENV == "testing":
                Base.metadata.create_all(engine)
            else:
                required_auth_tables = {
                    "auth_tenants",
                    "auth_users",
                    "auth_sessions",
                    "auth_documents",
                    "auth_document_permissions",
                    "auth_audit_events",
                    "ingestion_jobs",
                }
                missing_tables = required_auth_tables - set(inspect(engine).get_table_names())
                if missing_tables:
                    raise RuntimeError(
                        "Authentication database tables are missing; run `alembic upgrade head`."
                    )
            app.state.rate_limiter = TenantRateLimiter(app_settings.RATE_LIMIT_REQUESTS_PER_MINUTE)
            app.state.auth_rate_limiter = TenantRateLimiter(10)
            app.state.rag_service = service or build_rag_service(app_settings, metrics_store)
            ingestion_worker = IngestionWorker(
                app.state.db_session_factory,
                app.state.rag_service,
            )
            app.state.ingestion_worker = ingestion_worker
            ingestion_worker.start()
            yield
        finally:
            ingestion_worker = getattr(app.state, "ingestion_worker", None)
            if ingestion_worker is not None:
                ingestion_worker.stop()
            evaluation_store = getattr(app.state, "evaluation_store", None)
            if evaluation_store is not None:
                evaluation_store.close()
            metrics_store = getattr(app.state, "metrics_store", None)
            if metrics_store is not None:
                metrics_store.close()
            engine = getattr(app.state, "db_engine", None)
            if engine is not None:
                engine.dispose()
            rag_service = getattr(app.state, "rag_service", None)
            vector_store = getattr(rag_service, "vector_store", None)
            client = getattr(vector_store, "client", None)
            if client is not None:
                client.close()
            provider = getattr(rag_service, "answer_provider", None)
            close_provider = getattr(provider, "close", None)
            if close_provider is not None:
                close_provider()

    app = FastAPI(
        title="Semantic Cache & Cost-Aware RAG Engine",
        version="0.1.0",
        description="A local, citation-grounded baseline RAG API.",
        lifespan=lifespan,
    )
    app.add_middleware(
        RequestSizeLimitMiddleware,
        max_file_bytes=app_settings.max_document_bytes,
    )
    app.add_middleware(
        CORSMiddleware,
        allow_origins=app_settings.CORS_ALLOWED_ORIGINS,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["Authorization", "Content-Type", "X-CSRF-Token"],
    )
    app.include_router(auth_router)
    app.include_router(router)
    return app


app = LazyASGIApplication()
