from dataclasses import replace

import pytest

from backend.app.models.domain import RetrievedChunk
from backend.app.services.model_router import ModelRouter
from backend.app.services.query_complexity import score_query
from tests.unit.test_model_router import FakeProvider, _chunk, _providers, _settings


@pytest.mark.parametrize(
    ("query", "tier"),
    [
        ("What is the design budget?", "economy"),
        ("What does the reason code column mean?", "economy"),
        ("Why did revenue fall in Q3 and what should we change?", "premium"),
        ("Explain how cache invalidation works.", "standard"),
        ("What is the difference between annual and monthly refunds?", "premium"),
        ("Recommend a rollout plan for the new login system.", "premium"),
    ],
)
def test_keywords_count_only_as_instructions_or_question_structure(query, tier) -> None:
    router = ModelRouter(_settings(), providers=_providers())
    assert router.select_route(query, [_chunk()]).tier == tier


def test_route_decisions_explain_their_signals() -> None:
    router = ModelRouter(_settings(), providers=_providers())
    decision = router.select_route("Why did revenue fall in Q3 and what should we change?", [_chunk()])
    assert decision.reason == "complex_reasoning"
    assert decision.signals == (
        "causal_why(+2)",
        "asks_for_recommendation(+2)",
        "multiple_questions(+2)",
    )
    score = score_query("What is the design budget?")
    assert (score.points, score.signals, score.simple_intent) == (0, (), True)


def test_very_low_confidence_returns_insufficient_evidence_without_a_model_call() -> None:
    providers = _providers()
    router = ModelRouter(_settings(), providers=providers)

    result = router.generate("Explain the answer.", [_chunk(0.05)], retrieval_confidence=0.05)

    assert result is not None
    assert result.source_chunk_ids == ()
    assert result.routing_reason == "insufficient_evidence"
    assert result.cost_usd == 0.0
    assert all(provider.calls == [] for provider in providers.values())


def test_keyword_match_counts_as_evidence() -> None:
    providers = _providers()
    router = ModelRouter(_settings(), providers=providers)
    keyword_chunk = replace(_chunk(0.05), keyword_score=3.2)

    result = router.generate("What is RAG?", [keyword_chunk], retrieval_confidence=0.05)

    assert result is not None
    assert result.selected_tier is not None
    assert sum(len(provider.calls) for provider in providers.values()) == 1


@pytest.mark.parametrize(
    ("action", "tier"),
    [("premium", "premium"), ("standard", "standard"), ("economy", "economy")],
)
def test_weak_evidence_behaviour_is_configurable(action, tier) -> None:
    router = ModelRouter(_settings(ROUTING_WEAK_EVIDENCE_ACTION=action), providers=_providers())
    decision = router.select_route("What is RAG?", [_chunk(0.3)], retrieval_confidence=0.3)
    assert (decision.tier, decision.reason) == (tier, "low_retrieval_confidence")


def test_weak_evidence_can_be_refused_instead_of_upgraded() -> None:
    providers = _providers()
    router = ModelRouter(
        _settings(ROUTING_WEAK_EVIDENCE_ACTION="insufficient_evidence"), providers=providers
    )
    result = router.generate("What is RAG?", [_chunk(0.3)], retrieval_confidence=0.3)
    assert result is not None and result.routing_reason == "insufficient_evidence"
    assert all(provider.calls == [] for provider in providers.values())


def test_max_tier_still_caps_complex_questions() -> None:
    router = ModelRouter(_settings(MAX_MODEL_TIER="economy"), providers=_providers())
    decision = router.select_route(
        "Why did revenue fall in Q3 and what should we change?", [_chunk()]
    )
    assert (decision.tier, decision.reason) == ("economy", "max_tier_enforced")


def test_rag_service_reports_insufficient_evidence_from_the_router(tmp_path) -> None:
    from tests.unit.test_model_router import CacheStore, _rag_service

    class LowScoreStore(CacheStore):
        def search(self, *args, **kwargs) -> list[RetrievedChunk]:
            return [_chunk(0.05)]

    providers = _providers(openai=FakeProvider())
    router = ModelRouter(_settings(), providers=providers)
    service = _rag_service(tmp_path, LowScoreStore(), router)
    service.min_retrieval_score = 0.0

    result = service.ask("Explain the answer.", 5, bypass_cache=True)

    assert result["status"] == "insufficient_evidence"
    assert result["routing_reason"] == "insufficient_evidence"
    assert result["cost_usd"] == 0.0
    assert all(provider.calls == [] for provider in providers.values())


@pytest.mark.parametrize(
    "query",
    [
        "How much higher is the Atlas API v3 rate limit than the v2 rate limit?",
        "By how much did the monthly Starter price change between 2023 and 2024?",
        "How did revenue change from fiscal year 2023 to fiscal year 2024?",
        "How many more employees were there at the end of 2024 than at the end of 2023?",
    ],
)
def test_arithmetic_over_two_facts_scores_as_a_comparison(query) -> None:
    score = score_query(query)
    assert "quantity_comparison(+4)" in score.signals or "comparison(+4)" in score.signals
    assert score.points >= 4


def test_change_without_two_named_items_is_not_a_comparison() -> None:
    assert not any("comparison" in s for s in score_query("How do I change from monthly to annual billing?").signals)


def test_follow_on_question_after_a_preposition_counts() -> None:
    score = score_query("Which second factor is required, and after how many days is access removed?")
    assert "multiple_questions(+2)" in score.signals
