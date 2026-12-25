from __future__ import annotations

import hashlib
import json
import logging
import math
import re
import statistics
import tempfile
import time
import uuid
from collections import defaultdict
from contextlib import ExitStack
from pathlib import Path
from typing import Protocol

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

from backend.app.core.config import Settings
from backend.app.models.domain import LoadedDocument
from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from backend.app.services.answer_provider import (
    ExtractiveAnswerProvider,
    ProviderBudgetExceededError,
)
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.model_router import ModelRouter, ModelSpec
from backend.app.services.rag_service import RagService
from backend.app.services.retrieval import CrossEncoderReranker, Reranker

logger = logging.getLogger(__name__)
_DATASET_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9._-]{0,63}$")
_TOKEN = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
_COMPLEX_QUERY = re.compile(
    r"\b(compare|contrast|evaluate|analy[sz]e|reason|trade[- ]?off|design|derive|justify)\b",
    re.IGNORECASE,
)
_MAX_K_VALUES = 10
_MAX_CASES = 500
_MAX_DOCUMENTS = 100


class EvaluationDocument(BaseModel):
    model_config = ConfigDict(extra="forbid")

    document_id: str = Field(min_length=1, max_length=128)
    filename: str = Field(min_length=1, max_length=128)
    text: str = Field(min_length=1, max_length=100_000)
    source: str | None = Field(default=None, max_length=300)
    license: str | None = Field(default=None, max_length=120)

    @field_validator("filename")
    @classmethod
    def safe_filename(cls, value: str) -> str:
        if Path(value).name != value or Path(value).suffix.lower() != ".txt":
            raise ValueError("Evaluation documents must use simple .txt filenames.")
        return value


class EvaluationConversationTurn(BaseModel):
    model_config = ConfigDict(extra="forbid")

    role: str = Field(pattern=r"^(user|assistant)$")
    content: str = Field(min_length=1, max_length=600)


class EvaluationCase(BaseModel):
    model_config = ConfigDict(extra="forbid")

    case_id: str = Field(min_length=1, max_length=128)
    question: str = Field(min_length=4, max_length=2000)
    expected_answer: str | None = Field(default=None, max_length=5000)
    relevant_document_ids: list[str] = Field(default_factory=list, max_length=100)
    relevant_chunk_ids: list[str] = Field(default_factory=list, max_length=500)
    expected_keywords: list[str] = Field(default_factory=list, max_length=50)
    conversation_context: list[EvaluationConversationTurn] = Field(
        default_factory=list,
        max_length=8,
    )
    difficulty: str = Field(default="unspecified", max_length=40)
    category: str = Field(default="general", max_length=80)
    # Optional labels used by the ablation runner; older datasets omit them.
    provenance: str | None = Field(default=None, max_length=40)
    paraphrase_of: str | None = Field(default=None, max_length=128)
    answerable: bool | None = None

    @model_validator(mode="after")
    def validate_labels(self) -> EvaluationCase:
        if not self.relevant_document_ids and not self.relevant_chunk_ids:
            return self
        if len(set(self.relevant_document_ids)) != len(self.relevant_document_ids):
            raise ValueError("Relevant document IDs must be unique.")
        if len(set(self.relevant_chunk_ids)) != len(self.relevant_chunk_ids):
            raise ValueError("Relevant chunk IDs must be unique.")
        if sum(len(turn.content) for turn in self.conversation_context) > 3600:
            raise ValueError("Conversation context exceeds the maximum total length.")
        return self


class EvaluationDataset(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: str = Field(min_length=1, max_length=64)
    version: str = Field(min_length=1, max_length=64)
    name: str = Field(min_length=1, max_length=128)
    synthetic: bool
    documents: list[EvaluationDocument] = Field(min_length=1, max_length=_MAX_DOCUMENTS)
    cases: list[EvaluationCase] = Field(min_length=1, max_length=_MAX_CASES)

    @field_validator("dataset_id")
    @classmethod
    def validate_dataset_id(cls, value: str) -> str:
        if not _DATASET_ID.fullmatch(value):
            raise ValueError("dataset_id contains unsupported characters.")
        return value

    @model_validator(mode="after")
    def validate_references(self) -> EvaluationDataset:
        document_ids = [document.document_id for document in self.documents]
        filenames = [document.filename.casefold() for document in self.documents]
        case_ids = [case.case_id for case in self.cases]
        if len(document_ids) != len(set(document_ids)):
            raise ValueError("Dataset document IDs must be unique.")
        if len(filenames) != len(set(filenames)):
            raise ValueError("Dataset filenames must be unique.")
        if len(case_ids) != len(set(case_ids)):
            raise ValueError("Dataset case IDs must be unique.")
        unknown = {
            document_id
            for case in self.cases
            for document_id in case.relevant_document_ids
            if document_id not in set(document_ids)
        }
        if unknown:
            raise ValueError("Dataset cases reference unknown document IDs.")
        return self


class DatasetRegistry:
    def __init__(self, directory: Path, max_bytes: int, max_cases: int) -> None:
        self.directory = directory.resolve()
        self.max_bytes = max_bytes
        self.max_cases = min(max_cases, _MAX_CASES)

    def list(self) -> list[dict[str, object]]:
        datasets = []
        if not self.directory.is_dir():
            return datasets
        for path in sorted((*self.directory.glob("*.json"), *self.directory.glob("*.jsonl"))):
            dataset = self.load(path.stem)
            datasets.append(
                {
                    "dataset_id": dataset.dataset_id,
                    "version": dataset.version,
                    "name": dataset.name,
                    "synthetic": dataset.synthetic,
                    "case_count": len(dataset.cases),
                    "document_count": len(dataset.documents),
                }
            )
        return datasets

    def load(self, dataset_id: str) -> EvaluationDataset:
        if not _DATASET_ID.fullmatch(dataset_id):
            raise ValueError("Invalid dataset identifier.")
        candidates = [
            self.directory / f"{dataset_id}.json",
            self.directory / f"{dataset_id}.jsonl",
        ]
        path = next((candidate for candidate in candidates if candidate.is_file()), None)
        if path is None or path.resolve().parent != self.directory:
            raise FileNotFoundError("Evaluation dataset was not found.")
        if path.stat().st_size > self.max_bytes:
            raise ValueError("Evaluation dataset exceeds the configured size limit.")
        try:
            if path.suffix == ".json":
                dataset = EvaluationDataset.model_validate_json(path.read_text(encoding="utf-8"))
            else:
                dataset = self._load_jsonl(path)
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            raise ValueError("Evaluation dataset is not valid UTF-8 JSON.") from exc
        if dataset.dataset_id != dataset_id:
            raise ValueError("Dataset identifier does not match its filename.")
        if len(dataset.cases) > self.max_cases:
            raise ValueError("Evaluation dataset exceeds the configured case limit.")
        return dataset

    @staticmethod
    def _load_jsonl(path: Path) -> EvaluationDataset:
        records = [
            json.loads(line)
            for line in path.read_text(encoding="utf-8").splitlines()
            if line.strip()
        ]
        if (
            not records
            or not isinstance(records[0], dict)
            or records[0].get("record_type") != "dataset"
        ):
            raise ValueError("JSONL dataset must start with a dataset metadata record.")
        metadata = {key: value for key, value in records[0].items() if key != "record_type"}
        documents = metadata.pop("documents", [])
        cases = []
        for record in records[1:]:
            if not isinstance(record, dict):
                raise ValueError("JSONL case records must be JSON objects.")
            if record.pop("record_type", None) != "case":
                raise ValueError("JSONL dataset supports only case records after its header.")
            cases.append(record)
        return EvaluationDataset.model_validate(
            {**metadata, "documents": documents, "cases": cases}
        )


def _tokens(text: str) -> set[str]:
    return {token.casefold() for token in _TOKEN.findall(text)}


def retrieval_metrics(
    ranked_ids: list[str],
    relevant_ids: list[str],
    k_values: list[int],
) -> dict[str, dict[str, float | None]]:
    if not relevant_ids:
        return {
            str(k): {
                "precision": None,
                "recall": None,
                "hit_rate": None,
                "mrr": None,
                "ndcg": None,
            }
            for k in k_values
        }
    relevant = set(relevant_ids)
    result: dict[str, dict[str, float | None]] = {}
    for k in k_values:
        top = ranked_ids[:k]
        hits = [identifier in relevant for identifier in top]
        reciprocal_rank = next(
            (1.0 / rank for rank, hit in enumerate(hits, start=1) if hit),
            0.0,
        )
        dcg = sum(1.0 / math.log2(rank + 1) for rank, hit in enumerate(hits, 1) if hit)
        ideal_hits = min(len(relevant), k)
        ideal_dcg = sum(1.0 / math.log2(rank + 1) for rank in range(1, ideal_hits + 1))
        result[str(k)] = {
            "precision": sum(hits) / k,
            "recall": sum(hits) / len(relevant),
            "hit_rate": float(any(hits)),
            "mrr": reciprocal_rank,
            "ndcg": dcg / ideal_dcg if ideal_dcg else 0.0,
        }
    return result


def answer_quality_metrics(
    answer: str,
    expected_answer: str | None,
    expected_keywords: list[str],
    source_context: str,
    cited_ids: list[str],
    retrieved_ids: list[str],
) -> dict[str, float | None]:
    answer_tokens = _tokens(answer)
    keyword_set = {keyword.casefold() for keyword in expected_keywords if keyword.strip()}
    expected_tokens = _tokens(expected_answer or "")
    source_tokens = _tokens(source_context)
    normalized_answer = " ".join(_TOKEN.findall(answer.casefold()))
    normalized_expected = " ".join(_TOKEN.findall((expected_answer or "").casefold()))
    return {
        "heuristic_keyword_coverage": (
            sum(keyword in answer.casefold() for keyword in keyword_set) / len(keyword_set)
            if keyword_set
            else None
        ),
        "exact_match": (
            float(normalized_answer == normalized_expected) if expected_answer else None
        ),
        "heuristic_token_jaccard_similarity": (
            len(answer_tokens & expected_tokens) / len(answer_tokens | expected_tokens)
            if expected_tokens and answer_tokens
            else (0.0 if expected_tokens else None)
        ),
        "heuristic_context_token_coverage": (
            len(answer_tokens & source_tokens) / len(answer_tokens)
            if answer_tokens and source_tokens
            else None
        ),
        "citation_precision": (
            sum(identifier in set(retrieved_ids) for identifier in cited_ids) / len(cited_ids)
            if cited_ids
            else None
        ),
    }


def latency_summary(
    values: list[float], request_count: int, elapsed_seconds: float
) -> dict[str, float | int | None]:
    if not values:
        return {
            "count": 0,
            "mean_ms": None,
            "p50_ms": None,
            "p95_ms": None,
            "min_ms": None,
            "max_ms": None,
            "evaluation_cases_per_second": None,
        }
    sorted_values = sorted(values)
    return {
        "count": len(values),
        "mean_ms": statistics.fmean(values),
        "p50_ms": statistics.median(values),
        "p95_ms": sorted_values[min(len(sorted_values) - 1, math.ceil(len(values) * 0.95) - 1)],
        "min_ms": sorted_values[0],
        "max_ms": sorted_values[-1],
        "evaluation_cases_per_second": (
            request_count / elapsed_seconds if elapsed_seconds > 0 else None
        ),
    }


def _aggregate_metric_rows(
    rows: list[dict[str, float | None]],
    k_values: list[int],
) -> dict[str, dict[str, float | int | None]]:
    summary: dict[str, dict[str, float | int | None]] = {}
    for k in k_values:
        metrics_for_k = [row.get(str(k), {}) for row in rows]
        summary[str(k)] = {}
        for metric in ("precision", "recall", "hit_rate", "mrr", "ndcg"):
            observed = [value[metric] for value in metrics_for_k if value.get(metric) is not None]
            summary[str(k)][metric] = statistics.fmean(observed) if observed else None
            if metric == "precision":
                summary[str(k)]["labeled_cases"] = len(observed)
    return summary


def _retrieval_comparison_report(
    metrics: dict[str, list[dict[str, dict[str, float | None]]]],
    latency: dict[str, list[float]],
    query_tokens: dict[str, int],
    case_results: list[dict[str, object]],
    k_values: list[int],
    embedding_price_per_million: float | None,
    synthetic_dataset: bool,
) -> dict[str, object]:
    summaries = {name: _aggregate_metric_rows(rows, k_values) for name, rows in metrics.items()}
    deltas: dict[str, dict[str, float | None]] = {}
    for k in k_values:
        deltas[str(k)] = {}
        for metric in ("precision", "recall", "mrr", "ndcg"):
            baseline = summaries["baseline"][str(k)][metric]
            intelligent = summaries["intelligent"][str(k)][metric]
            deltas[str(k)][metric] = (
                float(intelligent) - float(baseline)
                if isinstance(baseline, (int, float)) and isinstance(intelligent, (int, float))
                else None
            )
    additional_tokens = query_tokens["intelligent"] - query_tokens["baseline"]
    return {
        "status": "measured",
        "methodology": (
            "Same indexed corpus, embedding model, tenant/document filter, reranker, and "
            "labeled cases; baseline uses one original query, intelligent uses configured "
            "rewrite/multi-query/adaptive/compression features. Results are retrieval-only "
            "and exclude answer generation and cache effects."
        ),
        "synthetic_dataset": synthetic_dataset,
        "metrics": summaries,
        "delta_intelligent_minus_baseline": deltas,
        "latency": {
            name: latency_summary(values, len(values), sum(values) / 1000)
            for name, values in latency.items()
        },
        "embedding_input_tokens": dict(query_tokens),
        "additional_embedding_input_tokens": additional_tokens,
        "estimated_embedding_cost_usd": (
            {
                name: tokens * embedding_price_per_million / 1_000_000
                for name, tokens in query_tokens.items()
            }
            if embedding_price_per_million is not None
            else None
        ),
        "embedding_cost_status": (
            "estimated_from_configured_price"
            if embedding_price_per_million is not None
            else "unpriced"
        ),
        "case_results": case_results,
    }


class EvaluationBudgetStore(Protocol):
    def start_run(
        self, run_id: str, tenant_id: str, dataset_id: str, dataset_version: str
    ) -> None: ...

    def complete_run(self, run_id: str, tenant_id: str, summary: dict[str, object]) -> None: ...

    def fail_run(self, run_id: str, tenant_id: str, error_code: str) -> None: ...

    def record_model_event(self, *args: object, **kwargs: object) -> None: ...

    def reserve_daily_budget(
        self, tenant_id: str, request_id: str, amount_usd: float, limit_usd: float
    ) -> bool: ...

    def release_daily_budget(self, tenant_id: str, request_id: str) -> None: ...


class _CostCappedRouter:
    def __init__(self, router: ModelRouter, max_cost_usd: float) -> None:
        self.router = router
        self.max_cost_usd = max_cost_usd
        self.estimated_spend = 0.0
        self.name = router.name

    def generate(self, query: str, chunks: list, **kwargs):
        decision = self.router.select_route(
            query,
            chunks,
            retrieval_confidence=kwargs.get("retrieval_confidence"),
            task_type=str(kwargs.get("task_type", "rag")),
            tenant_id=str(kwargs.get("tenant_id", "tenant-default")),
            request_id=str(kwargs.get("request_id", "untracked")),
        )
        spec = ModelSpec(decision.tier, decision.provider, decision.model)
        estimate, _estimated_tokens = self.router._estimate_cost(spec, query, chunks)
        if estimate is None or self.estimated_spend + estimate > self.max_cost_usd:
            tenant = str(kwargs.get("tenant_id", "tenant-default"))
            request_id = str(kwargs.get("request_id", "untracked"))
            self.router.metrics_store.release_daily_budget(tenant, request_id)
            raise ProviderBudgetExceededError(
                "Evaluation provider call exceeds the configured run cost limit."
            )
        self.estimated_spend += estimate
        return self.router.generate(query, chunks, **kwargs)

    def close(self) -> None:
        self.router.close()


class EvaluationRunner:
    def __init__(
        self,
        settings: Settings,
        store: EvaluationBudgetStore,
        *,
        embedder: object | None = None,
        reranker: Reranker | None = None,
        provider_factory=None,
        allow_provider_calls: bool = False,
    ) -> None:
        self.settings = settings
        self.store = store
        self.embedder = embedder
        self.reranker = reranker
        self.provider_factory = provider_factory
        self.allow_provider_calls = allow_provider_calls

    def run(
        self,
        dataset: EvaluationDataset,
        tenant_id: str,
        *,
        k_values: list[int] | None = None,
        compare_cache: bool = True,
        compare_retrieval: bool = False,
    ) -> dict[str, object]:
        k_values = sorted(set(k_values or [1, 3, 5]))
        if not k_values or len(k_values) > _MAX_K_VALUES or any(k <= 0 or k > 20 for k in k_values):
            raise ValueError("Evaluation K values must contain 1-10 values in the range 1..20.")
        run_id = str(uuid.uuid4())
        started = time.perf_counter()
        self.store.start_run(run_id, tenant_id, dataset.dataset_id, dataset.version)
        try:
            result = self._execute(
                dataset,
                tenant_id,
                run_id,
                k_values,
                compare_cache,
                compare_retrieval,
                started,
            )
            self.store.complete_run(run_id, tenant_id, result)
            return {"run_id": run_id, **result}
        except Exception as exc:
            error_code = getattr(exc, "error_code", type(exc).__name__)
            self.store.fail_run(run_id, tenant_id, str(error_code)[:80])
            logger.warning(
                "Evaluation run failed run_id=%s tenant_id=%s error=%s",
                run_id,
                hashlib.sha256(tenant_id.encode()).hexdigest()[:12],
                str(error_code)[:80],
            )
            raise

    def _execute(
        self,
        dataset: EvaluationDataset,
        tenant_id: str,
        run_id: str,
        k_values: list[int],
        compare_cache: bool,
        compare_retrieval: bool,
        started: float,
    ) -> dict[str, object]:
        if self.embedder is None:
            from backend.app.services.embeddings import SentenceTransformerEmbedder

            embedder = SentenceTransformerEmbedder(self.settings.embedding_model)
        else:
            embedder = self.embedder
        document_ids = {item.document_id for item in dataset.documents}
        loaded_documents = [
            LoadedDocument(item.document_id, item.filename, item.text) for item in dataset.documents
        ]
        version = hashlib.sha256(
            "\n".join(f"{item.document_id}:{item.text}" for item in dataset.documents).encode()
        ).hexdigest()
        with tempfile.TemporaryDirectory(prefix="rag-evaluation-") as workdir, ExitStack() as stack:
            work_path = Path(workdir)
            vector_store = QdrantVectorStore(
                path=str(work_path / "qdrant"),
                collection_name="evaluation_corpus",
                vector_size=embedder.dimension,
                cache_collection_name="evaluation_cache",
            )
            stack.callback(vector_store.client.close)
            chunks = self._chunker(embedder).split_documents(loaded_documents, version)
            document_vectors = embedder.embed_documents([chunk.text for chunk in chunks])
            vector_store.upsert_corpus(chunks, document_vectors, version, tenant_id=tenant_id)
            answer_provider = self._provider()
            close_provider = getattr(answer_provider, "close", None)
            if close_provider is not None:
                stack.callback(close_provider)
            service = RagService(
                loader=DocumentLoader(work_path / "documents", self.settings.max_document_bytes),
                chunker=self._chunker(embedder),
                embedder=embedder,
                vector_store=vector_store,
                answer_provider=answer_provider,
                min_retrieval_score=self.settings.min_retrieval_score,
                semantic_cache_enabled=self.settings.SEMANTIC_CACHE_ENABLED,
                cache_threshold=self.settings.SEMANTIC_CACHE_THRESHOLD,
                cache_ttl_seconds=self.settings.SEMANTIC_CACHE_TTL_SECONDS,
                confidence_threshold=self.settings.CONFIDENCE_THRESHOLD,
                tenant_isolation_enabled=True,
                retrieval_candidate_multiplier=self.settings.RETRIEVAL_CANDIDATE_MULTIPLIER,
                rrf_rank_constant=self.settings.RRF_RANK_CONSTANT,
                reranker=self._reranker(),
                retrieval_intelligence_enabled=self.settings.RETRIEVAL_INTELLIGENCE_ENABLED,
                query_rewriting_enabled=self.settings.QUERY_REWRITING_ENABLED,
                multi_query_retrieval_enabled=self.settings.MULTI_QUERY_RETRIEVAL_ENABLED,
                adaptive_top_k_enabled=self.settings.ADAPTIVE_TOP_K_ENABLED,
                contextual_compression_enabled=self.settings.CONTEXTUAL_COMPRESSION_ENABLED,
                multi_query_max_queries=self.settings.RETRIEVAL_MULTI_QUERY_MAX_QUERIES,
                answerability_check_enabled=self.settings.ANSWERABILITY_CHECK_ENABLED,
            )
            case_results = []
            retrieval_rows: list[dict[str, float | None]] = []
            answer_rows: list[dict[str, float | None]] = []
            latencies: dict[str, list[float]] = defaultdict(list)
            cache_counts: dict[str, int] = defaultdict(int)
            routing_counts: dict[str, dict[str, object]] = defaultdict(
                lambda: {
                    "count": 0,
                    "fallbacks": 0,
                    "estimated_cost_usd": 0.0,
                }
            )
            known_costs: list[float] = []
            cost_by_provider_model: dict[str, float] = defaultdict(float)
            cost_by_tier: dict[str, float] = defaultdict(float)
            generation_calls_avoided = 0
            embedding_calls_avoided = 0
            cache_latency_deltas: list[float] = []
            comparison_metrics: dict[str, list[dict[str, dict[str, float | None]]]] = {
                "baseline": [],
                "intelligent": [],
            }
            comparison_latency: dict[str, list[float]] = {
                "baseline": [],
                "intelligent": [],
            }
            comparison_tokens: dict[str, int] = {"baseline": 0, "intelligent": 0}
            comparison_case_results: list[dict[str, object]] = []
            successful = 0
            failed = 0
            for case in dataset.cases:
                case_request_id = f"{run_id}:{case.case_id}"
                try:
                    conversation_context = [turn.model_dump() for turn in case.conversation_context]
                    if compare_retrieval:
                        per_case_comparison: dict[str, object] = {"case_id": case.case_id}
                        for pipeline_name, use_intelligence in (
                            ("baseline", False),
                            ("intelligent", True),
                        ):
                            retrieval_started = time.perf_counter()
                            retrieved_chunks, retrieval_metadata = service.retrieve_for_evaluation(
                                case.question,
                                max(k_values),
                                tenant_id,
                                allowed_document_ids=sorted(document_ids),
                                conversation_context=conversation_context,
                                use_intelligence=use_intelligence,
                            )
                            elapsed_ms = (time.perf_counter() - retrieval_started) * 1000
                            use_chunk_labels = bool(case.relevant_chunk_ids)
                            relevant_ids = (
                                case.relevant_chunk_ids
                                if use_chunk_labels
                                else case.relevant_document_ids
                            )
                            ranked_ids = (
                                [item.chunk.chunk_id for item in retrieved_chunks]
                                if use_chunk_labels
                                else list(
                                    dict.fromkeys(
                                        item.chunk.document_id for item in retrieved_chunks
                                    )
                                )
                            )
                            comparison_metrics[pipeline_name].append(
                                retrieval_metrics(ranked_ids, relevant_ids, k_values)
                            )
                            comparison_latency[pipeline_name].append(elapsed_ms)
                            query_tokens = int(retrieval_metadata["retrieval_query_token_count"])
                            comparison_tokens[pipeline_name] += query_tokens
                            per_case_comparison[pipeline_name] = {
                                "retrieval": retrieval_metrics(
                                    ranked_ids,
                                    relevant_ids,
                                    k_values,
                                ),
                                "latency_ms": elapsed_ms,
                                "search_query_count": retrieval_metadata["retrieval_query_count"],
                                "embedding_input_tokens": query_tokens,
                            }
                        comparison_case_results.append(per_case_comparison)
                    first = service.ask(
                        case.question,
                        max(k_values),
                        tenant_id,
                        allowed_document_ids=sorted(document_ids),
                        permission_scope=f"evaluation:{run_id}:{case.case_id}",
                        request_id=f"{case_request_id}:initial",
                        include_evaluation_trace=True,
                        conversation_context=conversation_context,
                    )
                    trace = first.get("_evaluation_trace", {})
                    trace = trace if isinstance(trace, dict) else {}
                    retrieved = trace.get("retrieved_chunks", [])
                    retrieved = retrieved if isinstance(retrieved, list) else []
                    ranked_chunks = [
                        str(item.get("chunk_id")) for item in retrieved if isinstance(item, dict)
                    ]
                    ranked_documents = [
                        str(item.get("document_id")) for item in retrieved if isinstance(item, dict)
                    ]
                    use_chunk_labels = bool(case.relevant_chunk_ids)
                    relevant_ids = (
                        case.relevant_chunk_ids if use_chunk_labels else case.relevant_document_ids
                    )
                    ranked_ids = (
                        ranked_chunks if use_chunk_labels else list(dict.fromkeys(ranked_documents))
                    )
                    retrieval_row = retrieval_metrics(ranked_ids, relevant_ids, k_values)
                    contexts = " ".join(
                        str(item.get("text", "")) for item in retrieved if isinstance(item, dict)
                    )
                    cited = [
                        str(item.get("chunk_id" if use_chunk_labels else "document_id"))
                        for item in first.get("citations", [])
                        if isinstance(item, dict)
                    ]
                    answer_row = answer_quality_metrics(
                        str(first.get("answer", "")),
                        case.expected_answer,
                        case.expected_keywords,
                        contexts,
                        cited,
                        ranked_ids,
                    )
                    timings = trace.get("stage_timings_ms", {})
                    if isinstance(timings, dict):
                        for name, value in timings.items():
                            if isinstance(value, (int, float)):
                                latencies[name].append(float(value))
                    self._count_cache(cache_counts, str(first.get("cache_status", "unknown")))
                    cost = first.get("estimated_cost_usd")
                    if isinstance(cost, (int, float)):
                        known_costs.append(float(cost))
                        self._add_cost_breakdown(
                            first, float(cost), cost_by_provider_model, cost_by_tier
                        )
                    self._count_route(routing_counts, first)
                    replay_status = "not_run"
                    if compare_cache:
                        replay = service.ask(
                            case.question,
                            max(k_values),
                            tenant_id,
                            allowed_document_ids=sorted(document_ids),
                            permission_scope=f"evaluation:{run_id}:{case.case_id}",
                            request_id=f"{case_request_id}:replay",
                            include_evaluation_trace=True,
                            conversation_context=conversation_context,
                        )
                        replay_status = str(replay.get("cache_status", "unknown"))
                        self._count_cache(cache_counts, replay_status)
                        if not replay.get("cache_hit"):
                            self._count_route(routing_counts, replay)
                            replay_cost = replay.get("estimated_cost_usd")
                            if isinstance(replay_cost, (int, float)):
                                known_costs.append(float(replay_cost))
                                self._add_cost_breakdown(
                                    replay,
                                    float(replay_cost),
                                    cost_by_provider_model,
                                    cost_by_tier,
                                )
                        replay_trace = replay.get("_evaluation_trace", {})
                        replay_timings = (
                            replay_trace.get("stage_timings_ms", {})
                            if isinstance(replay_trace, dict)
                            else {}
                        )
                        if isinstance(replay_timings, dict):
                            for name, value in replay_timings.items():
                                if isinstance(value, (int, float)):
                                    latencies[f"cache_replay_{name}"].append(float(value))
                        cached_timings: dict[str, object] = {}
                        if replay.get("cache_hit"):
                            generation_calls_avoided += 1
                            cached_timings = replay_timings
                            if (
                                isinstance(cached_timings, dict)
                                and "query_embedding_ms" not in cached_timings
                            ):
                                embedding_calls_avoided += 1
                        savings = replay.get("estimated_savings_usd")
                        if isinstance(savings, (int, float)) and savings > 0:
                            cache_counts["estimated_savings_known"] += 1
                            cache_counts["estimated_savings_microusd"] += round(
                                float(savings) * 1_000_000
                            )
                        bypass = service.ask(
                            case.question,
                            max(k_values),
                            tenant_id,
                            allowed_document_ids=sorted(document_ids),
                            permission_scope=f"evaluation:{run_id}:{case.case_id}",
                            bypass_cache=True,
                            request_id=f"{case_request_id}:bypass",
                            include_evaluation_trace=True,
                            conversation_context=conversation_context,
                        )
                        self._count_cache(cache_counts, str(bypass.get("cache_status", "unknown")))
                        bypass_trace = bypass.get("_evaluation_trace", {})
                        bypass_timings = (
                            bypass_trace.get("stage_timings_ms", {})
                            if isinstance(bypass_trace, dict)
                            else {}
                        )
                        if isinstance(bypass_timings, dict):
                            for name, value in bypass_timings.items():
                                if isinstance(value, (int, float)):
                                    latencies[f"cache_bypass_{name}"].append(float(value))
                        cached_total = (
                            cached_timings.get("total_ms")
                            if replay.get("cache_hit") and isinstance(cached_timings, dict)
                            else None
                        )
                        bypass_total = (
                            bypass_timings.get("total_ms")
                            if isinstance(bypass_timings, dict)
                            else None
                        )
                        if isinstance(cached_total, (int, float)) and isinstance(
                            bypass_total, (int, float)
                        ):
                            cache_latency_deltas.append(float(bypass_total) - float(cached_total))
                        bypass_cost = bypass.get("estimated_cost_usd")
                        if isinstance(bypass_cost, (int, float)):
                            known_costs.append(float(bypass_cost))
                            self._add_cost_breakdown(
                                bypass,
                                float(bypass_cost),
                                cost_by_provider_model,
                                cost_by_tier,
                            )
                        self._count_route(routing_counts, bypass)
                    case_results.append(
                        {
                            "case_id": case.case_id,
                            "status": "completed",
                            "category": case.category,
                            "difficulty": case.difficulty,
                            "query_complexity": self._query_complexity(case.question),
                            "retrieval": retrieval_row,
                            "answer_quality": answer_row,
                            "retrieved_ids": ranked_ids,
                            "cache_replay_status": replay_status,
                            "citations": cited,
                        }
                    )
                    successful += 1
                    retrieval_rows.append(retrieval_row)
                    answer_rows.append(answer_row)
                except Exception as exc:
                    failed += 1
                    error_code = str(getattr(exc, "error_code", type(exc).__name__))[:80]
                    case_status = (
                        "budget_blocked" if error_code == "cost_limit_exceeded" else "failed"
                    )
                    case_results.append(
                        {
                            "case_id": case.case_id,
                            "status": case_status,
                            "error_code": error_code,
                        }
                    )
                    logger.warning(
                        "Evaluation case failed run_id=%s case_id=%s error=%s",
                        run_id,
                        case.case_id,
                        error_code,
                    )
            elapsed = time.perf_counter() - started
            total_cost = sum(known_costs) if known_costs else None
            generation_requests = sum(int(tier["count"]) for tier in routing_counts.values())
            stage_names = (
                "query_embedding_ms",
                "dense_retrieval_ms",
                "bm25_retrieval_ms",
                "fusion_ms",
                "reranking_ms",
                "cache_lookup_ms",
                "model_routing_ms",
                "answer_generation_ms",
                "total_ms",
            )
            stage_availability = {
                stage: "measured" if stage in latencies else "unavailable" for stage in stage_names
            }
            if not self.settings.RERANKER_ENABLED:
                stage_availability["reranking_ms"] = "disabled"
            if not self.allow_provider_calls:
                stage_availability["model_routing_ms"] = "not_used"
            retrieval_comparison = (
                _retrieval_comparison_report(
                    comparison_metrics,
                    comparison_latency,
                    comparison_tokens,
                    comparison_case_results,
                    k_values,
                    self.settings.EMBEDDING_PRICE_PER_1M_TOKENS_USD,
                    dataset.synthetic,
                )
                if compare_retrieval
                else None
            )
            return {
                "dataset_id": dataset.dataset_id,
                "dataset_version": dataset.version,
                "dataset_synthetic": dataset.synthetic,
                "status": "completed" if failed == 0 else "completed_with_errors",
                "case_count": len(dataset.cases),
                "success_count": successful,
                "failure_count": failed,
                "configuration": {
                    **self._safe_configuration(max(k_values), compare_cache),
                    "compare_retrieval": compare_retrieval,
                },
                "retrieval": _aggregate_metric_rows(retrieval_rows, k_values),
                "retrieval_comparison": retrieval_comparison,
                "answer_quality": self._aggregate_answer_metrics(answer_rows),
                "latency": {
                    stage: latency_summary(values, successful, elapsed)
                    for stage, values in sorted(latencies.items())
                },
                "stage_availability": stage_availability,
                "evaluation_cases_per_second": successful / elapsed if elapsed > 0 else None,
                "cost": {
                    "estimated_total_usd": total_cost,
                    "estimated_cost_by_provider_model": (
                        dict(cost_by_provider_model) if cost_by_provider_model else None
                    ),
                    "estimated_cost_by_tier": dict(cost_by_tier) if cost_by_tier else None,
                    "known_cost_count": len(known_costs),
                    "unknown_cost_count": max(0, generation_requests - len(known_costs)),
                    "average_estimated_cost_usd": (
                        total_cost / len(known_costs)
                        if total_cost is not None and known_costs
                        else None
                    ),
                    "actual_cost_usd": None,
                    "status": (
                        "estimated"
                        if total_cost is not None and len(known_costs) >= successful
                        else "partial"
                        if total_cost is not None
                        else "unknown"
                    ),
                },
                "cache": {
                    "decisions": dict(cache_counts),
                    "generation_calls_avoided": generation_calls_avoided,
                    "embedding_calls_avoided": embedding_calls_avoided,
                    "mean_latency_delta_ms": (
                        statistics.fmean(cache_latency_deltas) if cache_latency_deltas else None
                    ),
                    "estimated_savings_usd": (
                        cache_counts.get("estimated_savings_microusd", 0) / 1_000_000
                        if cache_counts.get("estimated_savings_known", 0)
                        else None
                    ),
                },
                "routing": {
                    "tiers": dict(routing_counts),
                    "provider_calls_enabled": self.allow_provider_calls,
                    "budget_blocked_count": sum(
                        row.get("status") == "budget_blocked" for row in case_results
                    ),
                },
                "case_results": case_results,
                "elapsed_seconds": elapsed,
            }

    def _reranker(self) -> Reranker | None:
        if not self.settings.RERANKER_ENABLED:
            return None
        if self.reranker is None:
            self.reranker = CrossEncoderReranker(self.settings.RERANKER_MODEL_NAME)
        return self.reranker

    def _chunker(self, embedder: object) -> TextChunker:
        if hasattr(self, "_source_chunker"):
            return self._source_chunker
        if self.embedder is not None and hasattr(self.embedder, "tokenizer"):
            tokenizer = self.embedder.tokenizer
        else:
            tokenizer = embedder.tokenizer
        return TextChunker(
            tokenizer, self.settings.chunk_size_tokens, self.settings.chunk_overlap_tokens
        )

    def _provider(self):
        if self.provider_factory is not None:
            return self.provider_factory()
        if self.allow_provider_calls:
            router = ModelRouter(self.settings, self.store)
            cost_limit = self.settings.EVALUATION_MAX_ESTIMATED_COST_USD
            if cost_limit is None:
                raise ValueError(
                    "An explicit evaluation cost limit is required for provider calls."
                )
            return _CostCappedRouter(router, cost_limit)
        return ExtractiveAnswerProvider()

    def _safe_configuration(self, top_k: int, compare_cache: bool) -> dict[str, object]:
        embedding_model = (
            self.settings.embedding_model
            if self.embedder is None
            else str(getattr(self.embedder, "name", type(self.embedder).__name__))
        )
        model_tiers = {
            tier: {
                "provider": getattr(self.settings, f"{tier.upper()}_PROVIDER")
                or self.settings.LLM_PROVIDER,
                "model": getattr(self.settings, f"{tier.upper()}_MODEL_NAME")
                or (
                    self.settings.CHEAP_MODEL_NAME
                    if tier in {"economy", "standard"}
                    else self.settings.STRONG_MODEL_NAME
                ),
                "enabled": getattr(self.settings, f"ROUTING_{tier.upper()}_ENABLED"),
            }
            for tier in ("economy", "standard", "premium")
        }
        return {
            "top_k": top_k,
            "semantic_cache_enabled": self.settings.SEMANTIC_CACHE_ENABLED,
            "semantic_cache_threshold": self.settings.SEMANTIC_CACHE_THRESHOLD,
            "minimum_retrieval_score": self.settings.min_retrieval_score,
            "retrieval_candidate_multiplier": self.settings.RETRIEVAL_CANDIDATE_MULTIPLIER,
            "rrf_rank_constant": self.settings.RRF_RANK_CONSTANT,
            "chunk_size_tokens": self.settings.chunk_size_tokens,
            "chunk_overlap_tokens": self.settings.chunk_overlap_tokens,
            "reranker_enabled": self.settings.RERANKER_ENABLED,
            "reranker_model": (
                self.settings.RERANKER_MODEL_NAME if self.settings.RERANKER_ENABLED else None
            ),
            "retrieval_intelligence_enabled": self.settings.RETRIEVAL_INTELLIGENCE_ENABLED,
            "query_rewriting_enabled": self.settings.QUERY_REWRITING_ENABLED,
            "multi_query_retrieval_enabled": self.settings.MULTI_QUERY_RETRIEVAL_ENABLED,
            "adaptive_top_k_enabled": self.settings.ADAPTIVE_TOP_K_ENABLED,
            "contextual_compression_enabled": self.settings.CONTEXTUAL_COMPRESSION_ENABLED,
            "multi_query_max_queries": self.settings.RETRIEVAL_MULTI_QUERY_MAX_QUERIES,
            "embedding_price_per_1m_tokens_usd": (self.settings.EMBEDDING_PRICE_PER_1M_TOKENS_USD),
            "embedding_model": embedding_model,
            "provider_calls_enabled": self.allow_provider_calls,
            "answer_provider": "model_router" if self.allow_provider_calls else "local_extractive",
            "routing_enabled": self.settings.ROUTING_ENABLED and self.allow_provider_calls,
            "model_tiers": model_tiers,
            "maximum_model_tier": self.settings.MAX_MODEL_TIER,
            "prefer_low_cost_routing": self.settings.PREFER_LOW_COST_ROUTING,
            "prefer_low_latency_routing": self.settings.PREFER_LOW_LATENCY_ROUTING,
            "routing_thresholds": {
                "simple_query_max_words": self.settings.ROUTING_SIMPLE_QUERY_MAX_WORDS,
                "complex_query_min_words": self.settings.ROUTING_COMPLEX_QUERY_MIN_WORDS,
                "low_retrieval_confidence": self.settings.ROUTING_LOW_RETRIEVAL_CONFIDENCE,
                "minimum_context_quality": self.settings.ROUTING_MIN_CONTEXT_QUALITY,
            },
            "evaluation_max_estimated_cost_usd": (
                self.settings.EVALUATION_MAX_ESTIMATED_COST_USD
                if self.allow_provider_calls
                else None
            ),
            "model_pricing_usd_per_1m": self.settings.MODEL_PRICING_USD_PER_1M,
            "compare_cache": compare_cache,
            "metric_methods": {
                "retrieval": "document_or_chunk_relevance_labels",
                "answer": "lexical_heuristics_not_factuality",
                "latency": "measured_wall_clock_stage_timings",
            },
        }

    def _query_complexity(self, query: str) -> str:
        word_count = len(_TOKEN.findall(query))
        if (
            _COMPLEX_QUERY.search(query)
            or word_count >= self.settings.ROUTING_COMPLEX_QUERY_MIN_WORDS
        ):
            return "complex"
        if word_count <= self.settings.ROUTING_SIMPLE_QUERY_MAX_WORDS:
            return "simple"
        return "normal"

    @staticmethod
    def _count_cache(counts: dict[str, int], status: str) -> None:
        counts[status] += 1

    @staticmethod
    def _count_route(counts: dict[str, dict[str, object]], result: dict[str, object]) -> None:
        tier = str(result.get("selected_tier") or "not_required")
        route = counts[tier]
        route["count"] = int(route["count"]) + 1
        route["fallbacks"] = int(route["fallbacks"]) + int(bool(result.get("fallback_applied")))
        for key in ("selected_provider", "selected_model", "routing_reason"):
            value = result.get(key)
            if value:
                distribution = route.setdefault(key, {})
                distribution[value] = distribution.get(value, 0) + 1
        cost = result.get("estimated_cost_usd")
        if isinstance(cost, (int, float)):
            route["estimated_cost_usd"] = float(route["estimated_cost_usd"]) + float(cost)

    @staticmethod
    def _add_cost_breakdown(
        result: dict[str, object],
        amount: float,
        by_provider_model: dict[str, float],
        by_tier: dict[str, float],
    ) -> None:
        provider = str(result.get("selected_provider") or "unknown")
        model = str(result.get("selected_model") or "unknown")
        tier = str(result.get("selected_tier") or "unknown")
        by_provider_model[f"{provider}:{model}"] += amount
        by_tier[tier] += amount

    @staticmethod
    def _aggregate_answer_metrics(
        rows: list[dict[str, float | None]],
    ) -> dict[str, float | int | None]:
        result: dict[str, float | int | None] = {}
        for metric in (
            "heuristic_keyword_coverage",
            "exact_match",
            "heuristic_token_jaccard_similarity",
            "heuristic_context_token_coverage",
            "citation_precision",
        ):
            observed = [row[metric] for row in rows if row.get(metric) is not None]
            result[metric] = statistics.fmean(observed) if observed else None
            result[f"{metric}_labeled_cases"] = len(observed)
        return result


def render_markdown_report(result: dict[str, object]) -> str:
    retrieval = result.get("retrieval", {})
    answer = result.get("answer_quality", {})
    latency = result.get("latency", {})
    lines = [
        f"# Evaluation report: {result.get('dataset_id', 'unknown')}",
        "",
        f"- Run: `{result.get('run_id', 'not persisted')}`",
        f"- Dataset version: `{result.get('dataset_version', 'unknown')}`",
        f"- Synthetic dataset: `{result.get('dataset_synthetic', False)}`",
        f"- Status: `{result.get('status', 'unknown')}`",
        f"- Cases: {result.get('success_count', 0)} successful / {result.get('failure_count', 0)} failed",
        "",
        "> Heuristic answer metrics are lexical indicators, not factual correctness or proof of groundedness.",
        "",
        "## Retrieval",
    ]
    for k, metrics in retrieval.items() if isinstance(retrieval, dict) else []:
        lines.append(f"- @{k}: {json.dumps(metrics, sort_keys=True)}")
    lines.extend(["", "## Answer quality (heuristics)"])
    lines.append(json.dumps(answer, sort_keys=True))
    lines.extend(["", "## Latency"])
    lines.append(json.dumps(latency, sort_keys=True))
    lines.append(json.dumps(result.get("stage_availability", {}), sort_keys=True))
    lines.append(f"Evaluation cases per second: {result.get('evaluation_cases_per_second')}")
    lines.extend(["", "## Cost"])
    lines.append(json.dumps(result.get("cost", {}), sort_keys=True))
    lines.extend(["", "## Cache comparison"])
    lines.append(json.dumps(result.get("cache", {}), sort_keys=True))
    lines.extend(["", "## Routing"])
    lines.append(json.dumps(result.get("routing", {}), sort_keys=True))
    lines.extend(["", "## Configuration"])
    lines.append(json.dumps(result.get("configuration", {}), sort_keys=True))
    return "\n".join(lines) + "\n"
