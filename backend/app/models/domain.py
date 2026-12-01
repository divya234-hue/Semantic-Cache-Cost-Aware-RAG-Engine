from dataclasses import dataclass


@dataclass(frozen=True)
class LoadedDocument:
    document_id: str
    source_path: str
    text: str


@dataclass(frozen=True)
class DocumentChunk:
    document_id: str
    chunk_id: str
    source_path: str
    corpus_version: str
    text: str
    token_count: int


@dataclass(frozen=True)
class RetrievedChunk:
    chunk: DocumentChunk
    score: float
    dense_score: float | None = None
    keyword_score: float | None = None
    fusion_score: float | None = None
    rerank_score: float | None = None


@dataclass(frozen=True)
class AnswerResult:
    answer: str
    source_chunk_ids: tuple[str, ...]
    confidence: float = 1.0
    input_tokens: int | None = None
    output_tokens: int | None = None
    model_name: str | None = None
    provider_name: str | None = None
    route: str = "cheap"
    escalated: bool = False
    cost_usd: float | None = None
    selected_tier: str | None = None
    routing_reason: str | None = None
    original_tier: str | None = None
    final_tier: str | None = None
    fallback_applied: bool = False
    latency_ms: float | None = None
    estimated_cost_usd: float | None = None
    cost_status: str = "unknown"
    cost_estimation_source: str | None = None
    request_id: str | None = None
    routing_latency_ms: float | None = None
