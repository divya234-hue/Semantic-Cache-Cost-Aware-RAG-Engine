from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path

import pytest

from backend.app.core.config import Settings
from backend.app.services import ablation
from backend.app.services.ablation import (
    MODES,
    ProviderConfig,
    build_workload,
    is_correct,
    is_refusal,
    load_corpus_dataset,
    shadow_cost,
)
from backend.app.services.evaluation import DatasetRegistry

PRICES = {
    "tiers": {
        "economy": {"input": 1.0, "output": 2.0},
        "standard": {"input": 10.0, "output": 20.0},
        "premium": {"input": 100.0, "output": 200.0},
    }
}


def test_realistic_dataset_meets_the_phase_requirements() -> None:
    dataset = load_corpus_dataset()
    categories = {case.category for case in dataset.cases}
    assert len(dataset.documents) >= 15
    assert len(dataset.cases) >= 100
    assert {
        "paraphrase",
        "multi_document",
        "unanswerable",
        "near_duplicate_fact",
        "follow_up",
    } <= categories
    assert all(document.source and document.license for document in dataset.documents)
    assert all(case.provenance == "ai_generated" for case in dataset.cases)
    case_ids = {case.case_id for case in dataset.cases}
    assert all(case.paraphrase_of in case_ids for case in dataset.cases if case.paraphrase_of)
    assert all(not case.relevant_document_ids for case in dataset.cases if not case.answerable)


def test_registry_copy_matches_the_corpus_source() -> None:
    registry = DatasetRegistry(Path("evaluation/datasets"), 1_048_576, 150)
    assert registry.load("realistic-rag-v1") == load_corpus_dataset()


def test_workload_is_deterministic_and_repeats_come_after_the_first_ask() -> None:
    dataset = load_corpus_dataset()
    first = build_workload(dataset, seed=3, repeat_fraction=0.3)
    assert first == build_workload(dataset, seed=3, repeat_fraction=0.3)
    assert first != build_workload(dataset, seed=4, repeat_fraction=0.3)
    seen: set[str] = set()
    for item in first:
        assert (item.kind == "repeat") == (item.case_id in seen)
        seen.add(item.case_id)
    assert seen == {case.case_id for case in dataset.cases}
    paraphrase = next(case for case in dataset.cases if case.paraphrase_of)
    assert (
        next(i.group for i in first if i.case_id == paraphrase.case_id) == paraphrase.paraphrase_of
    )


@pytest.mark.parametrize(
    ("answer", "keywords", "expected"),
    [
        ("The limit is 1200 requests per minute.", ["1,200"], True),
        ("Three times, at fixed intervals.", ["3 times"], True),
        ("It is 24 USD.", ["240"], False),
        ("It is 240 USD.", ["24"], False),
        ("Approval from the CFO.", ["Chief Financial Officer|CFO"], True),
        ("Starts at 10:00 and ends at 15:00.", ["10:00", "15:00"], True),
        ("Starts at 10:00.", ["10:00", "15:00"], False),
        ("Single sign-on was not available.", ["not|no"], True),
        ("Yes, it is now included.", ["not|no"], False),
    ],
)
def test_lexical_correctness(answer, keywords, expected) -> None:
    assert is_correct(answer, keywords) is expected


def test_refusals_cover_status_and_wording() -> None:
    assert is_refusal({"status": "insufficient_evidence", "answer": ""})
    assert is_refusal({"status": "supported", "answer": "The documents do not mention it."})
    assert not is_refusal({"status": "supported", "answer": "It is 24 days."})


def test_shadow_cost_uses_the_tier_price() -> None:
    assert shadow_cost("economy", 1_000_000, 0, PRICES) == 1.0
    assert shadow_cost("premium", 0, 1_000_000, PRICES) == 200.0
    assert shadow_cost("not_required", 500, 500, PRICES) == 0.0


def test_routing_off_puts_the_premium_model_in_every_slot() -> None:
    config = ProviderConfig("mock", {"economy": "e", "standard": "s", "premium": "p"})
    off = config.settings_update(routing=False)
    on = config.settings_update(routing=True)
    assert {off["ECONOMY_MODEL_NAME"], off["STANDARD_MODEL_NAME"], off["PREMIUM_MODEL_NAME"]} == {
        "p"
    }
    assert off["ROUTING_ENABLED"] is False and on["ROUTING_ENABLED"] is True
    assert (on["ECONOMY_MODEL_NAME"], on["STANDARD_MODEL_NAME"]) == ("e", "s")


class _HashEmbedder:
    """Deterministic bag-of-words embedder; avoids loading a model in unit tests."""

    name = "hash"
    dimension = 64

    class tokenizer:  # noqa: N801 - mimics the HF tokenizer attribute
        @staticmethod
        def encode(text, **kwargs):
            return text.split()

        @staticmethod
        def decode(tokens):
            return " ".join(tokens)

        def __call__(self, text, **kwargs):
            return {"input_ids": text.split()}

    def _vector(self, text: str) -> list[float]:
        import hashlib
        import math

        vector = [0.0] * self.dimension
        for word in text.lower().split():
            vector[int(hashlib.md5(word.encode()).hexdigest(), 16) % self.dimension] += 1.0
        norm = math.sqrt(sum(value * value for value in vector)) or 1.0
        return [value / norm for value in vector]

    def embed_documents(self, texts):
        return [self._vector(text) for text in texts]

    def embed_query(self, text):
        return self._vector(text)


@pytest.fixture
def small_dataset():
    dataset = load_corpus_dataset()
    keep = {"f01", "p01", "n01", "n02", "u01"}
    return dataset.model_copy(update={"cases": [c for c in dataset.cases if c.case_id in keep]})


def test_mode_costs_and_cache_behaviour_on_a_small_workload(small_dataset, monkeypatch) -> None:
    from backend.app.services.chunking import TextChunker

    monkeypatch.setattr(
        TextChunker,
        "split_documents",
        _whole_document_chunks,
    )
    settings = Settings(_env_file=None)
    workload = build_workload(small_dataset, seed=1, repeat_fraction=0.4)
    provider = ProviderConfig("mock", {"economy": "e", "standard": "s", "premium": "p"})
    summaries = {}
    for mode in MODES:
        result = ablation.run_mode(
            mode, small_dataset, workload, settings, provider, PRICES,
            embedder=_HashEmbedder(), reranker=None, top_k=3,
        )  # fmt: skip
        summaries[mode] = ablation.summarize_mode(result)
    assert summaries["A_premium_only"]["cache_hits"] == 0
    assert set(summaries["A_premium_only"]["tier_counts"]) == {"premium"}
    assert summaries["B_cache_only"]["cache_hits"] >= 2  # the exact repeats
    assert summaries["B_cache_only"]["false_hits"] == 0
    assert (
        summaries["B_cache_only"]["shadow_cost_usd"]
        < summaries["A_premium_only"]["shadow_cost_usd"]
    )
    assert (
        summaries["C_routing_only"]["shadow_cost_usd"]
        < summaries["A_premium_only"]["shadow_cost_usd"]
    )
    assert (
        summaries["D_cache_routing"]["shadow_cost_usd"]
        <= summaries["C_routing_only"]["shadow_cost_usd"]
    )


def _whole_document_chunks(self, documents, version):
    from backend.app.models.domain import DocumentChunk

    return [
        DocumentChunk(
            document_id=document.document_id,
            chunk_id=f"{document.document_id}:0",
            source_path=document.source_path,
            corpus_version=version,
            text=document.text,
            token_count=len(document.text.split()),
        )
        for document in documents
    ]


def test_paid_runs_are_refused_without_explicit_confirmation(capsys) -> None:
    assert ablation.main(["--provider", "openai"]) == 2
    assert "Refusing a paid run" in capsys.readouterr().out
    assert ablation.main(["--provider", "groq", "--confirm-paid"]) == 2


def test_price_table_is_sourced() -> None:
    table = json.loads(ablation.DEFAULT_PRICE_TABLE.read_text(encoding="utf-8"))
    assert table["source"].startswith("https://") and table["retrieved"]
    assert ablation.load_price_table(ablation.DEFAULT_PRICE_TABLE)["tiers"]["premium"]["input"] > 0


def test_mock_only_caveats_are_not_printed_for_real_models():
    models = {"economy": "small", "standard": "small", "premium": "large"}
    ollama_notes = " ".join(ablation.report_caveats(ProviderConfig("ollama", models)))
    mock_notes = " ".join(ablation.report_caveats(ProviderConfig("mock", models)))

    assert "Mock answers" not in ollama_notes
    assert "characters / 4" not in ollama_notes
    assert "same local model" in ollama_notes
    assert "Mock answers" in mock_notes
    assert "same local model" not in mock_notes


def test_model_calls_that_end_in_refusal_are_still_priced(small_dataset, monkeypatch) -> None:
    from backend.app.models.domain import AnswerResult
    from backend.app.services.answer_provider import ExtractiveAnswerProvider
    from backend.app.services.chunking import TextChunker

    monkeypatch.setattr(TextChunker, "split_documents", _whole_document_chunks)
    # The model is called but abstains: no cited sources, so the answer is downgraded.
    monkeypatch.setattr(
        ExtractiveAnswerProvider,
        "generate",
        lambda self, query, chunks, **kwargs: AnswerResult(
            answer="", source_chunk_ids=(), confidence=0.0
        ),
    )
    settings = Settings(_env_file=None)
    workload = build_workload(small_dataset, seed=1, repeat_fraction=0.0)
    provider = ProviderConfig("mock", {"economy": "e", "standard": "s", "premium": "p"})
    result = ablation.run_mode(
        "A_premium_only", small_dataset, workload, settings, provider, PRICES,
        embedder=_HashEmbedder(), reranker=None, top_k=3,
    )  # fmt: skip
    refused_after_a_call = [
        r for r in result.records if r.status == "insufficient_evidence" and r.tier is not None
    ]
    assert refused_after_a_call, "the high confidence threshold should downgrade model answers"
    assert all(r.shadow_cost_usd > 0 for r in refused_after_a_call)


def test_cost_cap_stops_inside_a_mode(small_dataset, monkeypatch) -> None:
    from backend.app.services.chunking import TextChunker

    monkeypatch.setattr(TextChunker, "split_documents", _whole_document_chunks)
    workload = build_workload(small_dataset, seed=1, repeat_fraction=0.0)
    provider = ProviderConfig("mock", {"economy": "e", "standard": "s", "premium": "p"})
    result = ablation.run_mode(
        "A_premium_only", small_dataset, workload, Settings(_env_file=None), provider, PRICES,
        embedder=_HashEmbedder(), reranker=None, top_k=3, cost_cap_usd=1e-9,
    )  # fmt: skip
    assert result.stopped_at_cost_cap
    assert len(result.records) < len(workload)


def _report_stub(provider: str, dry_run: bool = False) -> dict:
    return {
        "dry_run": dry_run,
        "provider": {"provider": provider, "models": {"economy": "s", "standard": "s", "premium": "p"}},
        "price_table": {"description": "OpenAI list prices"},
    }


def test_every_cost_table_says_where_quality_and_prices_come_from() -> None:
    ollama = ablation.cost_basis_note(_report_stub("ollama"))
    assert "local models" in ollama and "OpenAI list prices" in ollama
    assert "do not come from the same models" in ollama
    assert "mock" in ablation.cost_basis_note(_report_stub("ollama", dry_run=True))
    assert "not the provider's invoice" in ablation.cost_basis_note(_report_stub("openai"))


def test_split_quality_reports_dev_and_holdout_separately() -> None:
    def row(case_id, correct):
        return asdict(
            ablation.RequestRecord(
                position=0, case_id=case_id, group=case_id, kind="original", category="factual",
                answerable=True, status="supported", cache_hit=False, cache_status="miss",
                cache_reason=None, tier="standard", model="m", routing_reason="r",
                latency_ms=1.0, input_tokens=1, output_tokens=1, tokens_estimated=False,
                shadow_cost_usd=0.0, router_estimated_cost_usd=None, correct=correct,
                refused=False,
            )
        )  # fmt: skip

    result = ablation.split_quality(
        {"D": [row("a", True), row("b", False), row("c", False)]},
        {"dev": {"a", "b"}, "holdout": {"c"}},
    )
    assert result["D"]["dev"]["answer_correctness"] == 0.5
    assert result["D"]["holdout"]["answer_correctness"] == 0.0
    assert result["D"]["holdout"]["requests"] == 1


def test_a_failed_request_is_not_a_refusal() -> None:
    assert ablation.is_refusal({"status": "error", "answer": ""}) is False
    assert ablation.is_refusal({"status": "insufficient_evidence", "answer": ""}) is True
