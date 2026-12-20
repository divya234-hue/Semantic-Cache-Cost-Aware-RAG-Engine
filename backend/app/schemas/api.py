from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator


class ConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=600)


class AskRequest(BaseModel):
    model_config = ConfigDict(str_strip_whitespace=True)

    query: str = Field(min_length=4, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)
    bypass_cache: bool = Field(
        default=False,
        description="Skip both cache lookup and cache writes for this request.",
    )
    task_type: Literal["rag", "lookup", "summary", "compare", "reasoning"] = Field(
        default="rag",
        description="Optional task hint used by the deterministic model-routing policy.",
    )
    conversation_context: list[ConversationTurn] = Field(default_factory=list, max_length=8)

    @model_validator(mode="after")
    def validate_context_length(self) -> AskRequest:
        if sum(len(turn.content) for turn in self.conversation_context) > 3600:
            raise ValueError("conversation_context exceeds the maximum total length.")
        return self

    @field_validator("query")
    @classmethod
    def query_must_contain_non_whitespace(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("query must not be blank")
        return value


class Citation(BaseModel):
    document_id: str
    chunk_id: str
    source_path: str
    retrieval_score: float


class AskResponse(BaseModel):
    status: Literal["supported", "insufficient_evidence"]
    answer: str
    citations: list[Citation]
    provider: str
    model: str | None = None
    cache_hit: bool = False
    cache_status: Literal["exact_hit", "semantic_hit", "miss", "invalidated", "bypassed"] = "miss"
    cache_reason: str = "not_found"
    cache_similarity: float | None = None
    estimated_savings_usd: float = Field(
        default=0.0,
        ge=0,
        description="Estimated provider cost avoided using the cached response's recorded cost.",
    )
    request_id: str | None = None
    routing_status: Literal["completed", "not_required"] = "not_required"
    selected_provider: str | None = None
    selected_model: str | None = None
    selected_tier: Literal["economy", "standard", "premium", "not_required"] | None = None
    routing_reason: str | None = None
    fallback_applied: bool = False
    original_tier: str | None = None
    final_tier: str | None = None
    response_latency_ms: float | None = Field(default=None, ge=0)
    generation_latency_ms: float | None = Field(default=None, ge=0)
    stage_timings_ms: dict[str, float] = Field(default_factory=dict)
    estimated_cost_usd: float | None = Field(default=None, ge=0)
    cost_status: Literal["estimated", "actual", "unknown", "not_required"] = "unknown"
    cost_estimation_source: str | None = None
    total_tokens: int | None = Field(default=None, ge=0)
    token_usage_status: Literal["actual", "unknown", "not_required"] = "unknown"
    route: Literal["cheap", "strong"] = "cheap"
    escalated: bool = False
    cost_usd: float | None = Field(default=None, ge=0)
    input_tokens: int | None = Field(default=None, ge=0)
    output_tokens: int | None = Field(default=None, ge=0)


class IngestResponse(BaseModel):
    documents_ingested: int
    chunks_indexed: int
    corpus_version: str


class IngestionJobResponse(BaseModel):
    id: str
    status: Literal["pending", "processing", "completed", "failed"]
    progress: int = Field(ge=0, le=100)
    attempt_count: int
    max_attempts: int
    next_attempt_at: str | None = None
    documents_ingested: int | None = None
    chunks_indexed: int | None = None
    corpus_version: str | None = None
    error_code: str | None = None
    created_at: str
    updated_at: str
    completed_at: str | None = None


class HealthResponse(BaseModel):
    status: Literal["ok", "ready"]


class DocumentInfo(BaseModel):
    name: str
    path: str
    size_bytes: int
    extension: str
    modified_at: str
    can_edit: bool = True
    version: int = 1


class DocumentListResponse(BaseModel):
    documents: list[DocumentInfo]
    total_count: int
    corpus_dir: str


class DocumentUploadResponse(BaseModel):
    filename: str
    size_bytes: int
    message: str


class DocumentDeleteResponse(BaseModel):
    filename: str
    message: str
    reindex_required: bool = False


class SystemSettingsResponse(BaseModel):
    app_name: str
    app_env: str
    log_level: str
    corpus_dir: str
    corpus_version: str
    embedding_model: str
    embedding_dimension: int
    qdrant_local_path: str
    qdrant_collection: str
    semantic_cache_enabled: bool
    cache_threshold: float
    cache_ttl_seconds: int
    llm_provider: str
    cheap_model: str
    strong_model: str
    escalation_enabled: bool
    cheap_input_price: float | None
    cheap_output_price: float | None
    strong_input_price: float | None
    strong_output_price: float | None
    routing_enabled: bool = True
    maximum_model_tier: Literal["economy", "standard", "premium"] = "premium"
    tenant_auth_enabled: bool


class MetricsSummaryResponse(BaseModel):
    total_requests: int
    cache_hit_count: int
    cache_miss_count: int
    cache_hit_rate: float
    avg_latency_ms: float
    p50_latency_ms: float
    p95_latency_ms: float
    total_cost_usd: float | None
    estimated_cost_usd: float | None = None
    actual_cost_usd: float | None = None
    cost_unknown_requests: int = 0
    token_usage_unknown_requests: int = 0
    model_usage: list[dict[str, str | int]] = Field(default_factory=list)
    cheap_route_count: int
    strong_route_count: int
    escalated_count: int
    total_input_tokens: int
    total_output_tokens: int
    indexed_documents: int
    indexed_chunks: int


class CacheStatsResponse(BaseModel):
    enabled: bool
    threshold: float
    ttl_seconds: int
    total_entries: int
    hits: int
    misses: int
    exact_hits: int
    semantic_hits: int
    invalidations: int
    bypasses: int
    hit_rate: float
    estimated_savings_usd: float = Field(
        description="Estimated savings from recorded cached-response cost metadata; not actual billing."
    )
    corpus_version: str


class ModelTierStatus(BaseModel):
    provider: str
    model: str
    enabled: bool
    available: bool


class RoutingStatusResponse(BaseModel):
    enabled: bool
    maximum_tier: Literal["economy", "standard", "premium"]
    tiers: dict[str, ModelTierStatus]
    fallback_configured: bool


class EvaluationRunRequest(BaseModel):
    dataset_id: str = Field(min_length=1, max_length=64)
    k_values: list[int] = Field(default_factory=lambda: [1, 3, 5], min_length=1, max_length=10)
    compare_cache: bool = True
    compare_retrieval: bool = False

    @field_validator("k_values")
    @classmethod
    def validate_k_values(cls, values: list[int]) -> list[int]:
        if any(value < 1 or value > 20 for value in values):
            raise ValueError("Evaluation K values must be in the range 1..20.")
        if len(set(values)) != len(values):
            raise ValueError("Evaluation K values must be unique.")
        return values


class EvaluationDatasetsResponse(BaseModel):
    datasets: list[dict[str, object]]


class EvaluationRunsResponse(BaseModel):
    runs: list[dict[str, object]]


class EvaluationMetricsResponse(BaseModel):
    run_count: int
    completed_count: int
    failed_count: int
    dataset_count: int
    datasets: list[str]
    successful_cases: int
    failed_cases: int


class EvaluationHealthResponse(BaseModel):
    status: Literal["ready", "unavailable"]
    dataset_count: int
    provider_calls_enabled: bool
    maximum_cases_per_run: int
