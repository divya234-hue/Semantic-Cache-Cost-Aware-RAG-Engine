from collections.abc import Sequence
from concurrent.futures import ThreadPoolExecutor
from threading import Barrier

import pytest

from backend.app.core.config import Settings
from backend.app.models.domain import AnswerResult, DocumentChunk, RetrievedChunk
from backend.app.services.answer_provider import (
    ProviderBudgetExceededError,
    ProviderError,
    ProviderRateLimitError,
    ProviderTimeoutError,
)
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.metrics_store import MetricsStore
from backend.app.services.model_router import ModelRouter
from backend.app.services.rag_service import RagService


def _chunk(score: float = 0.9) -> RetrievedChunk:
    return RetrievedChunk(
        DocumentChunk(
            document_id="doc-1",
            chunk_id="chunk-1",
            source_path="source.txt",
            corpus_version="version-1",
            text="RAG combines retrieval with grounded answer generation.",
            token_count=8,
        ),
        score=score,
        dense_score=score,
    )


class FakeProvider:
    def __init__(
        self,
        *,
        available: bool = True,
        error: ProviderError | None = None,
        input_tokens: int | None = 100,
        output_tokens: int | None = 20,
    ) -> None:
        self.available = available
        self.error = error
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens
        self.calls: list[str] = []

    def is_available(self) -> bool:
        return self.available

    def generate_for_model(
        self,
        query: str,
        retrieved_chunks: Sequence[RetrievedChunk],
        model: str,
    ) -> AnswerResult:
        del query
        self.calls.append(model)
        if self.error is not None:
            raise self.error
        return AnswerResult(
            answer="Grounded answer.",
            source_chunk_ids=tuple(item.chunk.chunk_id for item in retrieved_chunks),
            confidence=0.9,
            input_tokens=self.input_tokens,
            output_tokens=self.output_tokens,
        )


def _settings(**updates: object) -> Settings:
    values: dict[str, object] = {
        "LLM_PROVIDER": "mock",
        "ECONOMY_PROVIDER": "openai",
        "STANDARD_PROVIDER": "groq",
        "PREMIUM_PROVIDER": "gemini",
        "ECONOMY_MODEL_NAME": "economy-v1",
        "STANDARD_MODEL_NAME": "standard-v1",
        "PREMIUM_MODEL_NAME": "premium-v1",
        "MODEL_PRICING_USD_PER_1M": {
            "openai:economy-v1": {"input": 1.0, "output": 2.0},
            "groq:standard-v1": {"input": 1.0, "output": 2.0},
            "gemini:premium-v1": {"input": 1.0, "output": 2.0},
        },
    }
    values.update(updates)
    return Settings(_env_file=None, **values)


def _providers(**overrides: FakeProvider) -> dict[str, FakeProvider]:
    result = {
        "openai": FakeProvider(),
        "groq": FakeProvider(),
        "gemini": FakeProvider(),
    }
    result.update(overrides)
    return result


def test_routes_simple_normal_complex_and_low_confidence_queries() -> None:
    router = ModelRouter(_settings(), providers=_providers())

    simple = router.select_route("What is RAG?", [_chunk()])
    normal = router.select_route("Explain how cache invalidation works.", [_chunk()])
    complex = router.select_route("Compare and evaluate the trade-offs.", [_chunk()])
    low_confidence = router.select_route(
        "Explain the answer.", [_chunk()], retrieval_confidence=0.2
    )

    assert (simple.tier, simple.reason) == ("economy", "simple_query")
    assert (normal.tier, normal.reason) == ("standard", "normal_complexity")
    assert (complex.tier, complex.reason) == ("premium", "complex_reasoning")
    assert (low_confidence.tier, low_confidence.reason) == (
        "premium",
        "low_retrieval_confidence",
    )


def test_tier_availability_falls_back_to_standard_then_economy() -> None:
    premium_unavailable = _providers(gemini=FakeProvider(available=False))
    premium_router = ModelRouter(_settings(), providers=premium_unavailable)
    premium_fallback = premium_router.select_route(
        "Compare and evaluate the trade-offs.", [_chunk()]
    )
    assert (premium_fallback.tier, premium_fallback.reason) == (
        "standard",
        "premium_unavailable",
    )

    standard_unavailable = _providers(
        groq=FakeProvider(available=False),
        gemini=FakeProvider(available=False),
    )
    standard_router = ModelRouter(_settings(), providers=standard_unavailable)
    standard_fallback = standard_router.select_route(
        "Explain how cache invalidation works.", [_chunk()]
    )
    assert (standard_fallback.tier, standard_fallback.reason) == (
        "economy",
        "fallback_applied",
    )


def test_all_unavailable_providers_raise_clear_error() -> None:
    router = ModelRouter(
        _settings(),
        providers=_providers(
            openai=FakeProvider(available=False),
            groq=FakeProvider(available=False),
            gemini=FakeProvider(available=False),
        ),
    )

    with pytest.raises(ProviderError, match="No configured model provider"):
        router.select_route("Explain this.", [_chunk()])


def test_configured_fallback_provider_is_used_when_all_tiers_are_unavailable() -> None:
    fallback_provider = FakeProvider()
    providers = _providers(
        openai=FakeProvider(available=False),
        groq=FakeProvider(available=False),
        gemini=FakeProvider(available=False),
        ollama=fallback_provider,
    )
    router = ModelRouter(
        _settings(
            FALLBACK_PROVIDER="ollama",
            FALLBACK_MODEL_NAME="fallback-model",
        ),
        providers=providers,
    )

    answer = router.generate("Compare and evaluate the trade-offs.", [_chunk()])

    assert answer is not None
    assert answer.provider_name == "ollama"
    assert answer.model_name == "fallback-model"
    assert answer.selected_tier == "premium"
    assert answer.fallback_applied is True
    assert answer.routing_reason == "fallback_applied"


@pytest.mark.parametrize("error", [ProviderTimeoutError("timeout"), ProviderRateLimitError("rate")])
def test_provider_failures_fallback_and_record_metadata(error: ProviderError) -> None:
    primary = FakeProvider(error=error)
    fallback = FakeProvider()
    providers = _providers(gemini=primary, groq=fallback)
    router = ModelRouter(_settings(), providers=providers)

    answer = router.generate("Compare and evaluate the trade-offs.", [_chunk()])

    assert answer is not None
    assert primary.calls == ["premium-v1"]
    assert fallback.calls == ["standard-v1"]
    assert answer.selected_tier == "standard"
    assert answer.original_tier == "premium"
    assert answer.fallback_applied is True
    assert answer.routing_reason == "fallback_applied"


def test_budget_downgrades_and_maximum_tier_is_enforced() -> None:
    settings = _settings(
        PER_REQUEST_BUDGET_USD=0.01,
        MODEL_PRICING_USD_PER_1M={
            "openai:economy-v1": {"input": 0.01, "output": 0.01},
            "groq:standard-v1": {"input": 0.01, "output": 0.01},
            "gemini:premium-v1": {"input": 1000.0, "output": 1000.0},
        },
    )
    budget_router = ModelRouter(settings, providers=_providers())
    budget_route = budget_router.select_route("Compare and evaluate the trade-offs.", [_chunk()])
    assert budget_route.tier == "standard"
    assert budget_route.reason == "cost_limit_exceeded"

    capped_router = ModelRouter(
        _settings(MAX_MODEL_TIER="standard"),
        providers=_providers(),
    )
    capped_route = capped_router.select_route("Compare and evaluate the trade-offs.", [_chunk()])
    assert capped_route.tier == "standard"
    assert capped_route.reason == "max_tier_enforced"


def test_pricing_and_usage_are_never_fabricated() -> None:
    settings = _settings(MODEL_PRICING_USD_PER_1M={})
    router = ModelRouter(settings, providers=_providers())
    result = router.generate("Explain how cache invalidation works.", [_chunk()])

    assert result is not None
    assert result.estimated_cost_usd is None
    assert result.cost_status == "unknown"
    assert result.input_tokens == 100
    assert result.output_tokens == 20

    unknown_usage_router = ModelRouter(
        _settings(),
        providers={
            "openai": FakeProvider(input_tokens=None, output_tokens=None),
            "groq": FakeProvider(),
            "gemini": FakeProvider(),
        },
    )
    unknown_usage = unknown_usage_router.generate("What is RAG?", [_chunk()])
    assert unknown_usage is not None
    assert unknown_usage.input_tokens is None
    assert unknown_usage.output_tokens is None
    assert unknown_usage.estimated_cost_usd is None
    assert unknown_usage.cost_status == "unknown"


def test_provider_reported_usage_uses_configured_cost_estimate() -> None:
    router = ModelRouter(_settings(), providers=_providers())

    answer = router.generate("Explain how cache invalidation works.", [_chunk()])

    assert answer is not None
    assert answer.input_tokens == 100
    assert answer.output_tokens == 20
    assert answer.estimated_cost_usd == pytest.approx(0.00014)
    assert answer.cost_status == "estimated"
    assert answer.cost_estimation_source == "configured_model_pricing"


def test_daily_budget_reservations_are_bounded_and_released(tmp_path) -> None:
    store = MetricsStore(tmp_path / "metrics.db", 100)
    try:
        assert store.reserve_daily_budget("tenant-a", "request-1", 0.6, 1.0)
        assert not store.reserve_daily_budget("tenant-a", "request-2", 0.5, 1.0)
        store.release_daily_budget("tenant-a", "request-1")
        assert store.reserve_daily_budget("tenant-a", "request-2", 0.5, 1.0)
    finally:
        store.close()


def test_daily_budget_reservations_are_concurrency_safe(tmp_path) -> None:
    database = tmp_path / "concurrent-budget.db"
    stores = [MetricsStore(database, 100), MetricsStore(database, 100)]
    barrier = Barrier(2)

    def reserve(index: int) -> bool:
        barrier.wait()
        return stores[index].reserve_daily_budget("tenant-a", f"concurrent-{index}", 0.6, 1.0)

    try:
        with ThreadPoolExecutor(max_workers=2) as executor:
            results = list(executor.map(reserve, range(2)))
        assert sum(results) == 1
    finally:
        for store in stores:
            store.close()


def test_daily_budget_downgrades_and_unsatisfied_budget_is_explicit(tmp_path) -> None:
    store = MetricsStore(tmp_path / "daily-budget.db", 100)
    settings = _settings(
        DAILY_BUDGET_USD=1.0,
        MODEL_PRICING_USD_PER_1M={
            "openai:economy-v1": {"input": 0.1, "output": 0.1},
            "groq:standard-v1": {"input": 1.0, "output": 1.0},
            "gemini:premium-v1": {"input": 1000.0, "output": 1000.0},
        },
    )
    router = ModelRouter(settings, metrics_store=store, providers=_providers())
    query = "Compare and evaluate the trade-offs."
    economy_cost, _ = router._estimate_cost(router._tier_spec("economy"), query, [_chunk()])
    assert economy_cost is not None
    try:
        remaining_budget = economy_cost * 1.1
        assert store.reserve_daily_budget(
            "tenant-a", "existing-request", 1.0 - remaining_budget, 1.0
        )
        decision = router.select_route(
            query,
            [_chunk()],
            tenant_id="tenant-a",
            request_id="new-request",
        )
        assert decision.tier == "economy"
        assert decision.reason == "cost_limit_exceeded"
    finally:
        store.close()

    limited_router = ModelRouter(
        _settings(PER_REQUEST_BUDGET_USD=0.00000001),
        providers=_providers(),
    )
    with pytest.raises(ProviderBudgetExceededError, match="cost budget"):
        limited_router.select_route("Compare and evaluate.", [_chunk()])


class Tokenizer:
    def encode(self, text: str, **kwargs: object) -> list[int]:
        del kwargs
        return list(range(len(text.split())))

    def decode(self, token_ids: Sequence[int], **kwargs: object) -> str:
        del token_ids, kwargs
        return ""


class Embedder:
    tokenizer = Tokenizer()
    dimension = 2

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text: str) -> list[float]:
        del text
        return [1.0, 0.0]


class CacheStore:
    def __init__(self, *, exact_hit: bool = False) -> None:
        self.exact_hit = exact_hit
        self.lookups = 0
        self.writes = 0

    def current_corpus_version(self, tenant_id: str) -> str:
        del tenant_id
        return "version-1"

    def search_exact_cache(self, *args: object, **kwargs: object):
        del args, kwargs
        self.lookups += 1
        if not self.exact_hit:
            return None
        return (
            {
                "status": "supported",
                "answer": "Cached answer.",
                "citations": [
                    {
                        "document_id": "doc-1",
                        "chunk_id": "chunk-1",
                        "source_path": "source.txt",
                        "retrieval_score": 0.9,
                    }
                ],
                "provider": "openai",
                "route": "cheap",
                "cost_usd": 0.001,
                "input_tokens": 100,
                "output_tokens": 20,
            },
            1.0,
        )

    def search_cache(self, *args: object, **kwargs: object):
        del args, kwargs
        self.lookups += 1
        return None

    def upsert_cache(self, *args: object, **kwargs: object) -> None:
        del args, kwargs
        self.writes += 1

    def upsert_exact_cache(self, *args: object, **kwargs: object) -> None:
        del args, kwargs
        self.writes += 1

    def search(
        self,
        vector: Sequence[float],
        limit: int,
        tenant_id: str = "tenant-default",
        corpus_version: str | None = None,
    ) -> list[RetrievedChunk]:
        del vector, limit, tenant_id, corpus_version
        return [_chunk()]


def _rag_service(tmp_path, store: CacheStore, router: ModelRouter) -> RagService:
    embedder = Embedder()
    return RagService(
        loader=DocumentLoader(tmp_path, 1024),
        chunker=TextChunker(embedder.tokenizer, 32, 2),
        embedder=embedder,
        vector_store=store,
        answer_provider=router,
        min_retrieval_score=0.2,
        semantic_cache_enabled=True,
        cache_threshold=0.9,
        cache_ttl_seconds=60,
    )


def test_cache_hit_skips_model_generation(tmp_path) -> None:
    provider = FakeProvider()
    router = ModelRouter(_settings(), providers=_providers(openai=provider))
    store = CacheStore(exact_hit=True)
    service = _rag_service(tmp_path, store, router)

    result = service.ask("What is RAG?", 5, request_id="cache-request")

    assert result["cache_status"] == "exact_hit"
    assert result["routing_status"] == "not_required"
    assert result["selected_tier"] == "not_required"
    assert provider.calls == []


def test_cache_bypass_runs_model_router(tmp_path) -> None:
    provider = FakeProvider()
    router = ModelRouter(_settings(), providers=_providers(openai=provider))
    store = CacheStore()
    service = _rag_service(tmp_path, store, router)

    result = service.ask(
        "What is RAG?",
        5,
        bypass_cache=True,
        request_id="bypass-request",
    )

    assert result["cache_status"] == "bypassed"
    assert result["routing_status"] == "completed"
    assert result["selected_tier"] == "economy"
    assert provider.calls == ["economy-v1"]
    assert store.lookups == 0
    assert store.writes == 0
