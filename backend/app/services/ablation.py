"""Cost/quality ablation over one realistic workload.

Modes, all on the same documents, questions and request order:

  A premium_only     no cache, every request answered by the premium model
  B cache_only       semantic + exact cache, premium model
  C routing_only     no cache, deterministic complexity routing
  D cache_routing    cache and routing together

Also compares retrieval strategies (dense, BM25, hybrid RRF, hybrid + reranker).

Providers:
  mock     free, instant, extractive answers (same text for every tier).
  ollama   free, local models; real answers and real latency.
  openai / groq / gemini   paid. Refused unless --confirm-paid and --max-cost-usd are given.

--dry-run never calls a model: it runs the workload with the mock provider and prices
the token counts with the chosen price table, which gives a cost estimate for a paid run.

Cost is "shadow" cost: token counts × the per-tier prices in the price table. For mock
and Ollama runs no money is spent; the number says what the same workload would cost at
those published prices.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import math
import random
import re
import statistics
import tempfile
import time
from collections import Counter, defaultdict
from contextlib import ExitStack
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any

from backend.app.core.config import Settings
from backend.app.models.domain import LoadedDocument
from backend.app.services.evaluation import (
    EvaluationCase,
    EvaluationDataset,
    EvaluationDocument,
    latency_summary,
    retrieval_metrics,
)

DEFAULT_CORPUS = Path("evaluation/corpus/realistic-v1")
DEFAULT_QUESTIONS = Path("evaluation/corpus/realistic-v1-questions.json")
DEFAULT_PRICE_TABLE = Path("evaluation/ablation/price-table-openai-2026-12-25.json")
REPORT_DIR = Path("evaluation/reports")
DATASET_ID = "realistic-rag-v1"
TENANT = "ablation-tenant"
PAID_PROVIDERS = {"openai", "groq", "gemini"}
TIERS = ("economy", "standard", "premium")

MODES: dict[str, dict[str, Any]] = {
    "A_premium_only": {"cache": False, "routing": False},
    "B_cache_only": {"cache": True, "routing": False},
    "C_routing_only": {"cache": False, "routing": True},
    "D_cache_routing": {"cache": True, "routing": True},
}
DOCUMENT_SOURCE = (
    "Self-written for this repository about a fictional company (Quillmere Systems); "
    "no third-party text."
)
DOCUMENT_LICENSE = "Same license as this repository"

_NUMBER_WORDS = {
    "zero": "0", "one": "1", "two": "2", "three": "3", "four": "4", "five": "5",
    "six": "6", "seven": "7", "eight": "8", "nine": "9", "ten": "10", "eleven": "11",
    "twelve": "12", "fourteen": "14", "fifteen": "15", "twenty": "20", "thirty": "30",
}  # fmt: skip
_REFUSAL = re.compile(
    r"\b(not (?:enough|sufficient) (?:information|evidence|context)|"
    r"(?:does|do) not (?:contain|mention|say|specify|provide|include)|"
    r"(?:no|not any) (?:information|mention|details?)|cannot (?:find|answer|determine)|"
    r"can't (?:find|answer|determine)|unable to (?:find|answer|determine)|"
    r"insufficient (?:evidence|information)|not (?:stated|specified|mentioned|available) in)\b",
    re.IGNORECASE,
)


# --------------------------------------------------------------------------- dataset


def load_corpus_dataset(
    corpus_dir: Path = DEFAULT_CORPUS,
    questions_path: Path = DEFAULT_QUESTIONS,
    dataset_id: str = DATASET_ID,
) -> EvaluationDataset:
    documents = [
        EvaluationDocument(
            document_id=path.stem,
            filename=path.name,
            text=path.read_text(encoding="utf-8").strip(),
            source=DOCUMENT_SOURCE,
            license=DOCUMENT_LICENSE,
        )
        for path in sorted(corpus_dir.glob("*.txt"))
    ]
    payload = json.loads(questions_path.read_text(encoding="utf-8"))
    return EvaluationDataset(
        dataset_id=dataset_id,
        version=str(payload.get("questions_version", "1")),
        name="Realistic RAG workload v1 (fictional company handbook, AI-written questions)",
        synthetic=True,
        documents=documents,
        cases=[EvaluationCase.model_validate(case) for case in payload["cases"]],
    )


def write_registry_dataset(dataset: EvaluationDataset, directory: Path) -> Path:
    path = directory / f"{dataset.dataset_id}.json"
    path.write_text(
        json.dumps(dataset.model_dump(exclude_none=True), indent=1, ensure_ascii=False) + "\n",
        encoding="utf-8",
    )
    return path


# --------------------------------------------------------------------------- workload


@dataclass(frozen=True)
class WorkloadItem:
    position: int
    case_id: str
    group: str
    kind: str  # "first" or "repeat"


def answer_group(case: EvaluationCase) -> str:
    """Cases in one group share an answer: an original and its paraphrases."""
    return case.paraphrase_of or case.case_id


def build_workload(
    dataset: EvaluationDataset, *, seed: int = 7, repeat_fraction: float = 0.35
) -> list[WorkloadItem]:
    """Every case once, in shuffled order, plus repeats of a seeded subset placed later."""
    rng = random.Random(seed)
    order = [case.case_id for case in dataset.cases]
    rng.shuffle(order)
    groups = {case.case_id: answer_group(case) for case in dataset.cases}
    repeated = rng.sample(order, k=round(len(order) * repeat_fraction))
    sequence: list[tuple[str, str]] = [(case_id, "first") for case_id in order]
    for case_id in repeated:
        first_index = next(i for i, item in enumerate(sequence) if item[0] == case_id)
        sequence.insert(rng.randint(first_index + 1, len(sequence)), (case_id, "repeat"))
    return [
        WorkloadItem(position, case_id, groups[case_id], kind)
        for position, (case_id, kind) in enumerate(sequence)
    ]


# --------------------------------------------------------------------------- scoring


def _normalize(text: str) -> str:
    text = text.casefold().replace("\u00a0", " ")
    text = re.sub(r"(?<=\d),(?=\d{3}\b)", "", text)
    return re.sub(
        r"\b(" + "|".join(_NUMBER_WORDS) + r")\b", lambda m: _NUMBER_WORDS[m[1]], text
    )


def _contains(haystack: str, needle: str) -> bool:
    needle = _normalize(needle.strip())
    if not needle:
        return False
    left = r"(?<![\w.])" if needle[0].isalnum() else ""
    right = r"(?![\w])" if needle[-1].isalnum() else ""
    return re.search(left + re.escape(needle) + right, haystack) is not None


def is_correct(answer: str, expected_keywords: list[str]) -> bool | None:
    """Every expected keyword (any '|' alternative) must appear. Lexical, not factual."""
    if not expected_keywords:
        return None
    normalized = _normalize(answer)
    return all(
        any(_contains(normalized, option) for option in keyword.split("|"))
        for keyword in expected_keywords
    )


def is_refusal(result: dict[str, Any]) -> bool:
    # A failed request is an error, not a refusal: counting it would inflate refusal accuracy.
    if result.get("status") == "error":
        return False
    if result.get("status") != "supported":
        return True
    return bool(_REFUSAL.search(str(result.get("answer", ""))))


# --------------------------------------------------------------------------- pricing


def load_price_table(path: Path) -> dict[str, Any]:
    table = json.loads(path.read_text(encoding="utf-8"))
    for tier in ("economy", "standard", "premium"):
        prices = table["tiers"][tier]
        if not {"input", "output"} <= set(prices):
            raise ValueError(f"Price table tier {tier} needs input and output prices.")
    return table


def shadow_cost(tier: str | None, input_tokens: int, output_tokens: int, table: dict) -> float:
    if tier not in table["tiers"]:
        return 0.0
    prices = table["tiers"][tier]
    return (input_tokens * prices["input"] + output_tokens * prices["output"]) / 1_000_000


# --------------------------------------------------------------------------- runtime


class _NullBudgetStore:
    """The router's budget hooks, without persistence (no daily budget in ablations)."""

    def record_model_event(self, *args: object, **kwargs: object) -> None:
        return None

    def reserve_daily_budget(self, *args: object, **kwargs: object) -> bool:
        return True

    def release_daily_budget(self, *args: object, **kwargs: object) -> None:
        return None


@dataclass
class ProviderConfig:
    provider: str
    models: dict[str, str]
    timeout_seconds: float = 20.0

    def settings_update(self, routing: bool) -> dict[str, Any]:
        premium = self.models["premium"]
        update: dict[str, Any] = {
            "LLM_PROVIDER": self.provider,
            "ECONOMY_PROVIDER": self.provider,
            "STANDARD_PROVIDER": self.provider,
            "PREMIUM_PROVIDER": self.provider,
            "PREMIUM_MODEL_NAME": premium,
            "FALLBACK_PROVIDER": None,
            "ROUTING_FALLBACK_ENABLED": False,
            "PROVIDER_TIMEOUT_SECONDS": self.timeout_seconds,
            "PER_REQUEST_BUDGET_USD": None,
            "DAILY_BUDGET_USD": None,
        }
        if routing:
            update |= {
                "ROUTING_ENABLED": True,
                "ECONOMY_MODEL_NAME": self.models["economy"],
                "STANDARD_MODEL_NAME": self.models["standard"],
            }
        else:
            # Routing off sends everything to the "standard" slot; point it at premium.
            update |= {
                "ROUTING_ENABLED": False,
                "ECONOMY_MODEL_NAME": premium,
                "STANDARD_MODEL_NAME": premium,
            }
        return update


@dataclass
class RequestRecord:
    position: int
    case_id: str
    group: str
    kind: str
    category: str
    answerable: bool
    status: str
    cache_hit: bool
    cache_status: str
    cache_reason: str | None
    tier: str | None
    model: str | None
    routing_reason: str | None
    latency_ms: float
    input_tokens: int
    output_tokens: int
    tokens_estimated: bool
    shadow_cost_usd: float
    router_estimated_cost_usd: float | None
    correct: bool | None
    refused: bool
    false_hit: bool = False
    error: str | None = None


@dataclass
class ModeResult:
    mode: str
    records: list[RequestRecord] = field(default_factory=list)
    elapsed_seconds: float = 0.0
    stopped_at_cost_cap: bool = False


def _estimate_tokens(text_length: int) -> int:
    return max(1, math.ceil(text_length / 4))


def _build_service(settings: Settings, embedder, reranker, workdir: Path, answer_provider):
    from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
    from backend.app.services.chunking import TextChunker
    from backend.app.services.document_loader import DocumentLoader
    from backend.app.services.rag_service import RagService

    vector_store = QdrantVectorStore(
        path=str(workdir / "qdrant"),
        collection_name="ablation_corpus",
        vector_size=embedder.dimension,
        cache_collection_name="ablation_cache",
    )
    chunker = TextChunker(
        embedder.tokenizer, settings.chunk_size_tokens, settings.chunk_overlap_tokens
    )
    service = RagService(
        loader=DocumentLoader(workdir / "documents", settings.max_document_bytes),
        chunker=chunker,
        embedder=embedder,
        vector_store=vector_store,
        answer_provider=answer_provider,
        min_retrieval_score=settings.min_retrieval_score,
        semantic_cache_enabled=settings.SEMANTIC_CACHE_ENABLED,
        cache_threshold=settings.SEMANTIC_CACHE_THRESHOLD,
        cache_ttl_seconds=settings.SEMANTIC_CACHE_TTL_SECONDS,
        confidence_threshold=settings.CONFIDENCE_THRESHOLD,
        tenant_isolation_enabled=True,
        retrieval_candidate_multiplier=settings.RETRIEVAL_CANDIDATE_MULTIPLIER,
        rrf_rank_constant=settings.RRF_RANK_CONSTANT,
        reranker=reranker,
        retrieval_intelligence_enabled=settings.RETRIEVAL_INTELLIGENCE_ENABLED,
        query_rewriting_enabled=settings.QUERY_REWRITING_ENABLED,
        multi_query_retrieval_enabled=settings.MULTI_QUERY_RETRIEVAL_ENABLED,
        adaptive_top_k_enabled=settings.ADAPTIVE_TOP_K_ENABLED,
        contextual_compression_enabled=settings.CONTEXTUAL_COMPRESSION_ENABLED,
        multi_query_max_queries=settings.RETRIEVAL_MULTI_QUERY_MAX_QUERIES,
        answerability_check_enabled=settings.ANSWERABILITY_CHECK_ENABLED,
    )
    return service, vector_store, chunker


def _index(dataset: EvaluationDataset, embedder, vector_store, chunker) -> str:
    import hashlib

    documents = [
        LoadedDocument(item.document_id, item.filename, item.text) for item in dataset.documents
    ]
    version = hashlib.sha256(
        "\n".join(f"{item.document_id}:{item.text}" for item in dataset.documents).encode()
    ).hexdigest()
    chunks = chunker.split_documents(documents, version)
    vectors = embedder.embed_documents([chunk.text for chunk in chunks])
    vector_store.upsert_corpus(chunks, vectors, version, tenant_id=TENANT)
    return version


def run_mode(
    mode: str,
    dataset: EvaluationDataset,
    workload: list[WorkloadItem],
    base_settings: Settings,
    provider: ProviderConfig,
    price_table: dict,
    *,
    embedder,
    reranker,
    top_k: int,
    router_factory=None,
    progress=None,
    cost_cap_usd: float | None = None,
    spent_usd: float = 0.0,
) -> ModeResult:
    from backend.app.services.model_router import ModelRouter

    options = MODES[mode]
    settings = base_settings.model_copy(update=provider.settings_update(options["routing"]))
    cases = {case.case_id: case for case in dataset.cases}
    document_ids = sorted(item.document_id for item in dataset.documents)
    result = ModeResult(mode)
    # Which answer texts each group produced on a miss; a hit returning a text its group
    # never produced came from another question's entry, which is a false hit.
    produced_by: dict[str, set[str]] = defaultdict(set)
    with tempfile.TemporaryDirectory(prefix=f"ablation-{mode}-") as workdir, ExitStack() as stack:
        router = (router_factory or ModelRouter)(settings, _NullBudgetStore())
        stack.callback(getattr(router, "close", lambda: None))
        service, vector_store, chunker = _build_service(
            settings, embedder, reranker, Path(workdir), router
        )
        stack.callback(vector_store.client.close)
        _index(dataset, embedder, vector_store, chunker)
        started = time.perf_counter()
        for item in workload:
            case = cases[item.case_id]
            context = [turn.model_dump() for turn in case.conversation_context]
            request_started = time.perf_counter()
            error = None
            try:
                response = service.ask(
                    case.question,
                    top_k,
                    TENANT,
                    allowed_document_ids=document_ids,
                    permission_scope="ablation",
                    bypass_cache=not options["cache"],
                    request_id=f"{mode}:{item.position}",
                    include_evaluation_trace=True,
                    conversation_context=context,
                )
            except Exception as exc:  # recorded per request; one failure must not end the run
                response = {"status": "error", "answer": ""}
                error = str(getattr(exc, "error_code", type(exc).__name__))[:80]
            latency_ms = (time.perf_counter() - request_started) * 1000
            answer = str(response.get("answer", ""))
            cache_hit = bool(response.get("cache_hit"))
            slot = response.get("selected_tier")
            # Without routing every slot holds the premium model, so it is priced as premium.
            tier = (slot if options["routing"] else "premium") if slot in TIERS else slot
            # Every call that reached a model is priced, including answers the model or the
            # citation check turned into "insufficient evidence": those tokens are still billed.
            generated = not cache_hit and response.get("routing_status") == "completed"
            trace = response.get("_evaluation_trace") or {}
            context_chars = sum(
                len(str(chunk.get("text", ""))) for chunk in trace.get("retrieved_chunks", [])
            )
            reported_in = response.get("input_tokens")
            reported_out = response.get("output_tokens")
            estimated = not (isinstance(reported_in, int) and isinstance(reported_out, int))
            if generated:
                input_tokens = (
                    reported_in
                    if not estimated
                    else _estimate_tokens(len(case.question) + context_chars + 400)
                )
                output_tokens = reported_out if not estimated else _estimate_tokens(len(answer))
            else:
                input_tokens = output_tokens = 0
            answerable = bool(case.answerable if case.answerable is not None else case.expected_keywords)
            record = RequestRecord(
                position=item.position,
                case_id=item.case_id,
                group=item.group,
                kind=item.kind,
                category=case.category,
                answerable=answerable,
                status=str(response.get("status")),
                cache_hit=cache_hit,
                cache_status=str(response.get("cache_status", "unknown")),
                cache_reason=response.get("cache_reason"),
                tier=tier if generated else None,
                model=response.get("selected_model") if generated else None,
                routing_reason=response.get("routing_reason"),
                latency_ms=latency_ms,
                input_tokens=int(input_tokens),
                output_tokens=int(output_tokens),
                tokens_estimated=estimated and generated,
                shadow_cost_usd=(
                    shadow_cost(tier, int(input_tokens), int(output_tokens), price_table)
                    if generated
                    else 0.0
                ),
                router_estimated_cost_usd=(
                    response.get("estimated_cost_usd") if generated else None
                ),
                correct=is_correct(answer, case.expected_keywords) if answerable else None,
                refused=is_refusal(response),
                error=error,
            )
            if cache_hit:
                record.false_hit = answer not in produced_by[item.group]
            elif response.get("status") == "supported":
                produced_by[item.group].add(answer)
            result.records.append(record)
            spent_usd += record.shadow_cost_usd
            if progress:
                progress(mode, item.position + 1, len(workload))
            if cost_cap_usd is not None and spent_usd >= cost_cap_usd:
                # Checked after every request, across modes, so a paid run stops at the cap
                # instead of finishing the mode that crossed it.
                result.stopped_at_cost_cap = True
                break
        result.elapsed_seconds = time.perf_counter() - started
    return result


def summarize_mode(result: ModeResult) -> dict[str, Any]:
    records = result.records
    hits = [r for r in records if r.cache_hit]
    answerable = [r for r in records if r.answerable]
    unanswerable = [r for r in records if not r.answerable]
    generated = [r for r in records if r.tier is not None]
    latencies = [r.latency_ms for r in records]
    shadow_total = sum(r.shadow_cost_usd for r in records)
    router_costs = [r.router_estimated_cost_usd for r in generated]
    return {
        "requests": len(records),
        "errors": sum(r.error is not None for r in records),
        "model_calls": len(generated),
        "cache_hits": len(hits),
        "cache_hit_rate": len(hits) / len(records) if records else None,
        "false_hits": sum(r.false_hit for r in hits),
        "false_hit_rate_of_hits": (sum(r.false_hit for r in hits) / len(hits)) if hits else None,
        "false_hit_rate_of_requests": (
            sum(r.false_hit for r in hits) / len(records) if records else None
        ),
        "guard_rejections": sum(r.cache_reason == "semantic_guard_rejected" for r in records),
        "answer_correctness": (
            sum(bool(r.correct) for r in answerable) / len(answerable) if answerable else None
        ),
        "refusal_accuracy_unanswerable": (
            sum(r.refused and r.error is None for r in unanswerable) / len(unanswerable)
            if unanswerable
            else None
        ),
        "false_refusal_rate_answerable": (
            sum(r.refused and r.error is None for r in answerable) / len(answerable)
            if answerable
            else None
        ),
        "latency_ms": latency_summary(latencies, len(latencies), result.elapsed_seconds),
        "shadow_cost_usd": shadow_total,
        "shadow_cost_per_1000_requests_usd": (
            shadow_total / len(records) * 1000 if records else None
        ),
        "router_estimated_cost_usd": (
            sum(router_costs) if router_costs and all(c is not None for c in router_costs) else None
        ),
        "tokens": {
            "input": sum(r.input_tokens for r in records),
            "output": sum(r.output_tokens for r in records),
            "estimated_share": (
                sum(r.tokens_estimated for r in generated) / len(generated) if generated else None
            ),
        },
        "tier_counts": dict(Counter(r.tier for r in generated)),
        "elapsed_seconds": result.elapsed_seconds,
    }


# --------------------------------------------------------------------------- retrieval


def compare_retrieval(
    dataset: EvaluationDataset,
    settings: Settings,
    *,
    embedder,
    reranker,
    k_values: tuple[int, ...] = (1, 3, 5),
) -> dict[str, Any]:
    """Dense vs BM25 vs hybrid (RRF) vs hybrid + cross-encoder, document-level labels."""
    from backend.app.services.answer_provider import ExtractiveAnswerProvider
    from backend.app.services.retrieval import reciprocal_rank_fusion_many

    labelled = [case for case in dataset.cases if case.relevant_document_ids]
    depth = max(k_values) * settings.RETRIEVAL_CANDIDATE_MULTIPLIER
    strategies = ["dense", "bm25", "hybrid"] + (["hybrid_reranker"] if reranker else [])
    rows: dict[str, list] = {name: [] for name in strategies}
    latency: dict[str, list[float]] = {name: [] for name in strategies}
    per_category: dict[str, dict[str, list[float]]] = defaultdict(lambda: defaultdict(list))
    with tempfile.TemporaryDirectory(prefix="ablation-retrieval-") as workdir:
        service, vector_store, chunker = _build_service(
            settings, embedder, None, Path(workdir), answer_provider=ExtractiveAnswerProvider()
        )
        try:
            version = _index(dataset, embedder, vector_store, chunker)
            for case in labelled:
                kwargs = {"tenant_id": TENANT, "corpus_version": version}
                started = time.perf_counter()
                vector = embedder.embed_query(case.question)
                dense = vector_store.search(vector, depth, **kwargs)
                dense_ms = (time.perf_counter() - started) * 1000
                started = time.perf_counter()
                keyword = vector_store.search_keyword(case.question, depth, **kwargs)
                keyword_ms = (time.perf_counter() - started) * 1000
                started = time.perf_counter()
                hybrid = reciprocal_rank_fusion_many(
                    [dense, keyword], limit=depth, rank_constant=settings.RRF_RANK_CONSTANT
                )
                hybrid_ms = dense_ms + keyword_ms + (time.perf_counter() - started) * 1000
                ranked = {"dense": (dense, dense_ms), "bm25": (keyword, keyword_ms),
                          "hybrid": (hybrid, hybrid_ms)}  # fmt: skip
                if reranker:
                    started = time.perf_counter()
                    reranked = reranker.rerank(case.question, list(hybrid))
                    ranked["hybrid_reranker"] = (
                        reranked,
                        hybrid_ms + (time.perf_counter() - started) * 1000,
                    )
                for name, (items, elapsed) in ranked.items():
                    documents = list(dict.fromkeys(item.chunk.document_id for item in items))
                    metrics = retrieval_metrics(
                        documents, case.relevant_document_ids, list(k_values)
                    )
                    rows[name].append(metrics)
                    latency[name].append(elapsed)
                    per_category[name][case.category].append(
                        metrics[str(max(k_values))]["recall"] or 0.0
                    )
        finally:
            vector_store.client.close()
    summary: dict[str, Any] = {}
    for name in strategies:
        summary[name] = {
            f"recall@{k}": statistics.fmean(row[str(k)]["recall"] for row in rows[name])
            for k in k_values
        }
        summary[name] |= {
            f"hit@{k}": statistics.fmean(row[str(k)]["hit_rate"] for row in rows[name])
            for k in k_values
        }
        summary[name]["mrr"] = statistics.fmean(row[str(max(k_values))]["mrr"] for row in rows[name])
        summary[name]["latency_ms"] = latency_summary(
            latency[name], len(latency[name]), sum(latency[name]) / 1000
        )
        summary[name][f"recall@{max(k_values)}_by_category"] = {
            category: statistics.fmean(values)
            for category, values in sorted(per_category[name].items())
        }
    return {
        "labelled_cases": len(labelled),
        "candidate_depth": depth,
        "query": "raw question text (follow-ups are not rewritten here)",
        "label_level": "document",
        "strategies": summary,
    }


# --------------------------------------------------------------------------- report


def _pct(value: float | None) -> str:
    return "not measured" if value is None else f"{value * 100:.1f}%"


def _usd(value: float | None) -> str:
    return "not measured" if value is None else f"${value:.4f}"


def _ms(value: float | None) -> str:
    return "not measured" if value is None else f"{value:.0f} ms"



def report_caveats(provider: ProviderConfig) -> list[str]:
    """How-to-read notes for a report; provider-specific notes only where they apply."""
    notes = [
        "Questions and keyword labels were written by an AI assistant and are not yet "
        "human-reviewed; documents describe a fictional company.",
        "Correctness is a lexical check (all expected keywords present), not a factual "
        "judgement.",
        "Shadow cost = token counts x the price table above. No money was spent in mock, "
        "Ollama or dry runs.",
        "A false hit is a cache hit whose answer was never produced for that question's "
        "own group (original + paraphrases).",
    ]
    if provider.provider == "mock":
        notes += [
            "Mock token counts are estimated from characters / 4.",
            "Mock answers are extractive and identical across tiers, so mock correctness does "
            "not show a quality difference between models, and the mock never refuses on its "
            "own: mock refusal accuracy only reflects retrieval-score refusals.",
        ]
    elif provider.provider == "ollama":
        notes.append(
            "Local models cost nothing to run; the shadow cost prices their token counts at "
            "hosted list prices, and hosted models would produce different token counts and "
            "answers."
        )
    if provider.provider != "mock" and provider.models["economy"] == provider.models["standard"]:
        notes.append("Economy and standard use the same local model in this run.")
    return notes


def cost_basis_note(report: dict[str, Any]) -> str:
    """Where the quality columns and the price columns come from; shown beside every cost table."""
    provider = report["provider"]["provider"]
    models = " / ".join(dict.fromkeys(report["provider"]["models"].values()))
    prices = report["price_table"]["description"]
    if report.get("dry_run") or provider == "mock":
        return (
            "Quality columns come from the mock extractive answerer (the same answer on every "
            f"tier). Cost columns price its estimated token counts at {prices}. No model was "
            "called, so neither column describes a real model."
        )
    if provider == "ollama":
        return (
            f"Quality columns come from local models through Ollama ({models}). Cost columns "
            f"are shadow costs: those models' token counts priced at {prices}. The prices "
            "belong to different, hosted models, so cost and quality in one row do not come "
            "from the same models."
        )
    return (
        f"Quality and cost both come from {provider} models ({models}); cost uses list prices "
        f"({prices}), not the provider's invoice."
    )


def split_quality(records: dict[str, list[dict[str, Any]]], splits: dict[str, set[str]]):
    """Correctness and refusal metrics per dataset split, for each mode."""
    result: dict[str, dict[str, Any]] = {}
    for mode, rows in records.items():
        result[mode] = {}
        for split, case_ids in splits.items():
            subset = [RequestRecord(**row) for row in rows if row["case_id"] in case_ids]
            summary = summarize_mode(ModeResult(mode, records=subset))
            result[mode][split] = {
                "requests": len(subset),
                "answer_correctness": summary["answer_correctness"],
                "refusal_accuracy_unanswerable": summary["refusal_accuracy_unanswerable"],
                "false_refusal_rate_answerable": summary["false_refusal_rate_answerable"],
            }
    return result


def load_splits(path: Path = Path("evaluation/corpus/realistic-v1-splits.json")):
    if not path.exists():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    return {"dev": set(data["dev"]), "holdout": set(data["holdout"])}


def render_markdown(report: dict[str, Any]) -> str:
    lines = [
        f"# Ablation report: {report['dataset']['dataset_id']} ({report['run_label']})",
        "",
        f"- Date: {report['date']}",
        f"- Provider: `{report['provider']['provider']}`"
        + (" (dry run: no model was called)" if report["dry_run"] else ""),
        "- Models per tier: "
        + ", ".join(f"{tier} `{model}`" for tier, model in report["provider"]["models"].items()),
        f"- Prices: {report['price_table']['description']} "
        f"(source: {report['price_table']['source']}, read {report['price_table']['retrieved']})",
        "- Workload: "
        f"{report['workload']['requests']} requests = {report['workload']['unique_cases']} cases "
        f"+ {report['workload']['repeats']} repeats (seed {report['workload']['seed']})",
        f"- Semantic cache threshold: {report['configuration']['semantic_cache_threshold']}, "
        f"top_k: {report['configuration']['top_k']}",
        "",
        "## Modes",
        "",
        f"> {cost_basis_note(report)}",
        "",
        "| Mode | Model calls | Shadow cost | Cost / 1k req | p50 | p95 | Cache hit rate "
        "| False hits (of hits) | Correct (answerable) | Refusal accuracy | False refusals |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for mode, row in report["modes"].items():
        lines.append(
            f"| {mode} | {row['model_calls']} | {_usd(row['shadow_cost_usd'])} | "
            f"{_usd(row['shadow_cost_per_1000_requests_usd'])} | "
            f"{_ms(row['latency_ms']['p50_ms'])} | {_ms(row['latency_ms']['p95_ms'])} | "
            f"{_pct(row['cache_hit_rate'])} | {row['false_hits']} "
            f"({_pct(row['false_hit_rate_of_hits'])}) | {_pct(row['answer_correctness'])} | "
            f"{_pct(row['refusal_accuracy_unanswerable'])} | "
            f"{_pct(row['false_refusal_rate_answerable'])} |"
        )
    split_quality = report.get("split_quality")
    if split_quality:
        lines += [
            "",
            "Quality by split (tuning used the dev split only; see "
            "`evaluation/corpus/realistic-v1-splits.json`):",
            "",
            "| Mode | Split | Requests | Correct (answerable) | Refusal accuracy | False refusals |",
            "| --- | --- | ---: | ---: | ---: | ---: |",
        ]
        for mode, splits in split_quality.items():
            for split, row in splits.items():
                lines.append(
                    f"| {mode} | {split} | {row['requests']} | {_pct(row['answer_correctness'])} | "
                    f"{_pct(row['refusal_accuracy_unanswerable'])} | "
                    f"{_pct(row['false_refusal_rate_answerable'])} |"
                )
    lines += ["", "Tier counts per mode:", ""]
    for mode, row in report["modes"].items():
        lines.append(f"- {mode}: {row['tier_counts'] or {}} (errors: {row['errors']})")
    retrieval = report.get("retrieval_comparison")
    if retrieval:
        lines += [
            "",
            f"## Retrieval strategies ({retrieval['labelled_cases']} labelled cases, "
            f"document-level labels, depth {retrieval['candidate_depth']})",
            "",
            "| Strategy | Recall@1 | Recall@3 | Recall@5 | Hit@5 | MRR | p50 latency |",
            "| --- | ---: | ---: | ---: | ---: | ---: | ---: |",
        ]
        for name, row in retrieval["strategies"].items():
            lines.append(
                f"| {name} | {_pct(row['recall@1'])} | {_pct(row['recall@3'])} | "
                f"{_pct(row['recall@5'])} | {_pct(row['hit@5'])} | {row['mrr']:.3f} | "
                f"{_ms(row['latency_ms']['p50_ms'])} |"
            )
    lines += ["", "## How to read this", ""]
    lines += [f"- {note}" for note in report["caveats"]]
    return "\n".join(lines) + "\n"


# --------------------------------------------------------------------------- CLI


def _provider_config(args: argparse.Namespace, settings: Settings) -> ProviderConfig:
    provider = "mock" if args.dry_run else args.provider
    if provider == "mock":
        models = {"economy": "mock-economy", "standard": "mock-standard",
                  "premium": "mock-premium"}  # fmt: skip
        return ProviderConfig("mock", models)
    if provider == "ollama":
        return ProviderConfig(
            "ollama",
            {"economy": args.economy_model or "llama3.2:latest",
             "standard": args.standard_model or "llama3.2:latest",
             "premium": args.premium_model or "gemma4:e4b"},  # fmt: skip
            timeout_seconds=180.0,
        )
    models = {
        "economy": args.economy_model or settings.ECONOMY_MODEL_NAME,
        "standard": args.standard_model or settings.STANDARD_MODEL_NAME,
        "premium": args.premium_model or settings.PREMIUM_MODEL_NAME,
    }
    return ProviderConfig(provider, models, timeout_seconds=60.0)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--provider", choices=["mock", "ollama", *sorted(PAID_PROVIDERS)],
                        default="mock")  # fmt: skip
    parser.add_argument("--dry-run", action="store_true",
                        help="No model calls: mock answers priced with --price-table.")  # fmt: skip
    parser.add_argument("--confirm-paid", action="store_true")
    parser.add_argument("--max-cost-usd", type=float)
    parser.add_argument("--price-table", type=Path, default=DEFAULT_PRICE_TABLE)
    parser.add_argument("--economy-model")
    parser.add_argument("--standard-model")
    parser.add_argument("--premium-model")
    parser.add_argument("--modes", default=",".join(MODES))
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--seed", type=int, default=7)
    parser.add_argument("--repeat-fraction", type=float, default=0.35)
    parser.add_argument("--limit", type=int, help="Use only the first N workload requests.")
    parser.add_argument("--semantic-threshold", type=float)
    parser.add_argument("--skip-retrieval", action="store_true")
    parser.add_argument("--write-dataset", action="store_true",
                        help="Also write evaluation/datasets/realistic-rag-v1.json.")  # fmt: skip
    parser.add_argument("--label", default="")
    parser.add_argument("--set", action="append", default=[], metavar="KEY=VALUE",
                        help="Override a numeric/string setting for this run (recorded).")  # fmt: skip
    args = parser.parse_args(argv)

    paid = args.provider in PAID_PROVIDERS and not args.dry_run
    if paid and not (args.confirm_paid and args.max_cost_usd):
        print("Refusing a paid run: pass --dry-run first, then --confirm-paid and --max-cost-usd.")
        return 2
    settings = Settings() if paid else Settings(_env_file=None)
    overrides: dict[str, Any] = {}
    for item in args.set:
        key, _, raw = item.partition("=")
        current = getattr(settings, key)
        if isinstance(current, bool):
            overrides[key] = raw.strip().lower() in {"1", "true", "yes"}
        else:
            overrides[key] = type(current)(raw) if current is not None else raw
    if overrides:
        settings = settings.model_copy(update=overrides)
    if args.semantic_threshold is not None:
        settings = settings.model_copy(update={"SEMANTIC_CACHE_THRESHOLD": args.semantic_threshold})
    dataset = load_corpus_dataset()
    if args.write_dataset:
        print("Wrote", write_registry_dataset(dataset, Path("evaluation/datasets")))
    workload = build_workload(dataset, seed=args.seed, repeat_fraction=args.repeat_fraction)
    if args.limit:
        workload = workload[: args.limit]
    price_table = load_price_table(args.price_table)
    provider = _provider_config(args, settings)
    modes = [mode for mode in args.modes.split(",") if mode]
    unknown = set(modes) - set(MODES)
    if unknown:
        parser.error(f"Unknown modes: {sorted(unknown)}")

    from backend.app.services.embeddings import SentenceTransformerEmbedder
    from backend.app.services.retrieval import CrossEncoderReranker

    embedder = SentenceTransformerEmbedder(settings.embedding_model)
    # The modes use the configured pipeline; the retrieval comparison always includes a reranker.
    comparison_reranker = CrossEncoderReranker(settings.RERANKER_MODEL_NAME)
    reranker = comparison_reranker if settings.RERANKER_ENABLED else None

    def progress(mode: str, done: int, total: int) -> None:
        if done % 25 == 0 or done == total:
            print(f"  {mode}: {done}/{total}", flush=True)

    summaries: dict[str, Any] = {}
    records: dict[str, list[dict[str, Any]]] = {}
    spent = 0.0
    for mode in modes:
        print(f"Running {mode} ...", flush=True)
        result = run_mode(mode, dataset, workload, settings, provider, price_table,
                          embedder=embedder, reranker=reranker, top_k=args.top_k,
                          progress=progress,
                          cost_cap_usd=args.max_cost_usd if paid else None,
                          spent_usd=spent)  # fmt: skip
        summaries[mode] = summarize_mode(result)
        summaries[mode]["stopped_at_cost_cap"] = result.stopped_at_cost_cap
        records[mode] = [asdict(record) for record in result.records]
        spent += summaries[mode]["shadow_cost_usd"]
        if result.stopped_at_cost_cap:
            print(f"Stopping: the cost cap of ${args.max_cost_usd} was reached in {mode}.")
            break
    retrieval = None
    if not args.skip_retrieval:
        print("Comparing retrieval strategies ...", flush=True)
        retrieval = compare_retrieval(
            dataset, settings, embedder=embedder, reranker=comparison_reranker
        )

    today = dt.date.today().isoformat()
    run_label = "dry-run" if args.dry_run else provider.provider
    if args.label:
        run_label += f"-{args.label}"
    kinds = Counter(item.kind for item in workload)
    report = {
        "date": today,
        "run_label": run_label,
        "dry_run": args.dry_run,
        "dataset": {
            "dataset_id": dataset.dataset_id,
            "version": dataset.version,
            "documents": len(dataset.documents),
            "cases": len(dataset.cases),
            "categories": dict(Counter(case.category for case in dataset.cases)),
            "questions_provenance": dict(Counter(case.provenance for case in dataset.cases)),
            "document_source": DOCUMENT_SOURCE,
            "document_license": DOCUMENT_LICENSE,
        },
        "workload": {
            "requests": len(workload),
            "unique_cases": kinds["first"],
            "repeats": kinds["repeat"],
            "seed": args.seed,
            "repeat_fraction": args.repeat_fraction,
        },
        "provider": {"provider": provider.provider, "models": provider.models},
        "price_table": price_table,
        "configuration": {
            "top_k": args.top_k,
            "embedding_model": settings.embedding_model,
            "reranker_enabled_in_modes": reranker is not None,
            "reranker_model": settings.RERANKER_MODEL_NAME,
            "semantic_cache_threshold": settings.SEMANTIC_CACHE_THRESHOLD,
            "semantic_guard": True,
            "routing_premium_score": settings.ROUTING_PREMIUM_SCORE,
            "routing_low_retrieval_confidence": settings.ROUTING_LOW_RETRIEVAL_CONFIDENCE,
            "routing_insufficient_evidence_confidence": (
                settings.ROUTING_INSUFFICIENT_EVIDENCE_CONFIDENCE
            ),
            "routing_weak_evidence_action": settings.ROUTING_WEAK_EVIDENCE_ACTION,
            "min_retrieval_score": settings.min_retrieval_score,
            "chunk_size_tokens": settings.chunk_size_tokens,
            "chunk_overlap_tokens": settings.chunk_overlap_tokens,
            "overrides": overrides,
        },
        "modes": summaries,
        "retrieval_comparison": retrieval,
        "split_quality": (
            split_quality(records, splits) if (splits := load_splits()) is not None else None
        ),
        "caveats": report_caveats(provider),
        "records": records,
    }
    REPORT_DIR.mkdir(parents=True, exist_ok=True)
    stem = f"{REPORT_DIR}/ablation-{dataset.dataset_id}-{today}-{run_label}"
    Path(f"{stem}.json").write_text(
        json.dumps(report, indent=1, default=str) + "\n", encoding="utf-8"
    )
    Path(f"{stem}.md").write_text(render_markdown(report), encoding="utf-8")
    print(render_markdown(report))
    print(f"Saved {stem}.json and {stem}.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
