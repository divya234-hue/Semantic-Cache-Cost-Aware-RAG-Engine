import json
import sqlite3
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from backend.app.core.config import Settings
from backend.app.models.domain import AnswerResult
from backend.app.services.evaluation import (
    DatasetRegistry,
    EvaluationDataset,
    EvaluationRunner,
    answer_quality_metrics,
    latency_summary,
    retrieval_metrics,
)
from backend.app.services.evaluation_cli import DemoHashEmbedder
from backend.app.services.evaluation_store import EvaluationStore


def test_retrieval_metrics_compute_ranked_precision_recall_and_mrr() -> None:
    metrics = retrieval_metrics(["other", "relevant", "relevant"], ["relevant"], [1, 2, 5])

    assert metrics["1"] == {
        "precision": 0.0,
        "recall": 0.0,
        "hit_rate": 0.0,
        "mrr": 0.0,
        "ndcg": 0.0,
    }
    assert metrics["2"]["precision"] == 0.5
    assert metrics["2"]["recall"] == 1.0
    assert metrics["2"]["mrr"] == 0.5
    assert metrics["5"]["precision"] == pytest.approx(0.4)


def test_unlabeled_retrieval_and_missing_answer_labels_are_not_scored() -> None:
    assert retrieval_metrics(["doc-1"], [], [1])["1"] == {
        "precision": None,
        "recall": None,
        "hit_rate": None,
        "mrr": None,
        "ndcg": None,
    }
    assert answer_quality_metrics("An answer", None, [], "", [], []) == {
        "heuristic_keyword_coverage": None,
        "exact_match": None,
        "heuristic_token_jaccard_similarity": None,
        "heuristic_context_token_coverage": None,
        "citation_precision": None,
    }


def test_answer_metrics_are_explicit_lexical_heuristics() -> None:
    metrics = answer_quality_metrics(
        "RAG combines retrieval and generation.",
        "RAG combines retrieval.",
        ["retrieval", "generation"],
        "RAG combines retrieval and generation from documents.",
        ["chunk-1"],
        ["chunk-1"],
    )

    assert metrics["heuristic_keyword_coverage"] == 1.0
    assert metrics["exact_match"] == 0.0
    assert metrics["heuristic_token_jaccard_similarity"] == pytest.approx(0.6)
    assert metrics["heuristic_context_token_coverage"] == 1.0
    assert metrics["citation_precision"] == 1.0


def test_latency_summary_marks_empty_samples_unavailable() -> None:
    empty = latency_summary([], 0, 0)
    measured = latency_summary([0.0, 10.0, 20.0], 3, 1)

    assert empty["count"] == 0
    assert empty["mean_ms"] is None
    assert measured["p50_ms"] == 10.0
    assert measured["p95_ms"] == 20.0
    assert measured["evaluation_cases_per_second"] == 3.0


def _dataset() -> EvaluationDataset:
    return EvaluationDataset.model_validate(
        {
            "dataset_id": "sample",
            "version": "1",
            "name": "Sample",
            "synthetic": True,
            "documents": [{"document_id": "doc-1", "filename": "one.txt", "text": "Text"}],
            "cases": [
                {
                    "case_id": "case-1",
                    "question": "What is in this document?",
                    "relevant_document_ids": ["doc-1"],
                }
            ],
        }
    )


def test_dataset_registry_loads_json_and_jsonl_with_size_limits(tmp_path: Path) -> None:
    data = _dataset().model_dump(mode="json")
    (tmp_path / "sample.json").write_text(json.dumps(data), encoding="utf-8")
    registry = DatasetRegistry(tmp_path, max_bytes=10_000, max_cases=10)

    assert registry.load("sample").cases[0].case_id == "case-1"
    assert registry.list()[0]["case_count"] == 1

    (tmp_path / "sample.json").unlink()
    records = [
        {"record_type": "dataset", **{key: value for key, value in data.items() if key != "cases"}},
        *[{"record_type": "case", **case} for case in data["cases"]],
    ]
    (tmp_path / "sample.jsonl").write_text(
        "\n".join(json.dumps(record) for record in records),
        encoding="utf-8",
    )
    assert registry.load("sample").dataset_id == "sample"

    (tmp_path / "sample.jsonl").write_text('{"record_type":"wrong"}\n', encoding="utf-8")
    with pytest.raises(ValueError, match="JSONL"):
        registry.load("sample")


def test_dataset_registry_rejects_path_traversal_and_oversized_input(tmp_path: Path) -> None:
    registry = DatasetRegistry(tmp_path, max_bytes=1024, max_cases=10)

    with pytest.raises(ValueError, match="identifier"):
        registry.load("../sample")

    data = _dataset().model_dump_json()
    (tmp_path / "sample.json").write_text(data, encoding="utf-8")
    too_small = DatasetRegistry(tmp_path, max_bytes=1024, max_cases=10)
    assert too_small.load("sample")
    restricted = DatasetRegistry(tmp_path, max_bytes=16, max_cases=10)
    with pytest.raises(ValueError, match="size limit"):
        restricted.load("sample")


def test_evaluation_store_scopes_results_by_tenant_and_retains_bounded_history(
    tmp_path: Path,
) -> None:
    store = EvaluationStore(tmp_path / "evaluation.sqlite3", retention_runs=2)
    try:
        for index in range(3):
            run_id = f"run-{index}"
            store.start_run(run_id, "tenant-a", "dataset", "v1")
            store.record_model_event(
                "tenant-a",
                f"{run_id}:case:initial",
                "routing_decision",
                "provider",
                "model",
                "standard",
                "normal_complexity",
            )
            store.complete_run(
                run_id,
                "tenant-a",
                {"status": "completed", "case_count": index + 1, "success_count": 1},
            )
        store.start_run("other-tenant", "tenant-b", "dataset", "v1")
        store.complete_run(
            "other-tenant",
            "tenant-b",
            {"status": "completed", "case_count": 50, "success_count": 50},
        )

        assert len(store.list_runs("tenant-a", limit=10)) == 2
        assert store.get_run("other-tenant", "tenant-a") is None
        assert store.aggregate("tenant-a")["run_count"] == 2
        assert store.aggregate("tenant-b")["successful_cases"] == 50
    finally:
        store.close()
    with sqlite3.connect(tmp_path / "evaluation.sqlite3") as connection:
        retained_events = connection.execute(
            "SELECT request_id FROM evaluation_routing_events ORDER BY request_id"
        ).fetchall()
    assert [row[0].split(":")[0] for row in retained_events] == ["run-1", "run-2"]


def test_evaluation_store_budget_reservations_are_atomic_across_connections(
    tmp_path: Path,
) -> None:
    path = tmp_path / "budget.sqlite3"
    stores = [EvaluationStore(path), EvaluationStore(path)]
    try:
        with ThreadPoolExecutor(max_workers=2) as pool:
            results = list(
                pool.map(
                    lambda pair: stores[pair].reserve_daily_budget(
                        "tenant", f"request-{pair}", 0.7, 1.0
                    ),
                    range(2),
                )
            )
        assert sorted(results) == [False, True]
    finally:
        for store in stores:
            store.close()


def test_evaluation_store_persists_failed_runs_with_safe_error_codes(tmp_path: Path) -> None:
    store = EvaluationStore(tmp_path / "evaluation.sqlite3")
    try:
        store.start_run("failed-run", "tenant", "dataset", "v1")
        store.fail_run("failed-run", "tenant", "ProviderTimeoutError")
        result = store.get_run("failed-run", "tenant")
    finally:
        store.close()

    assert result is not None
    assert result["status"] == "failed"
    assert result["error_code"] == "ProviderTimeoutError"


def test_runner_executes_isolated_cache_comparison_without_provider_usage(tmp_path: Path) -> None:
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        EVALUATION_DATABASE_URL=f"sqlite:///{tmp_path / 'evaluations.sqlite3'}",
        CORPUS_DIR=str(tmp_path / "tenant-documents"),
        chunk_size_tokens=64,
        chunk_overlap_tokens=4,
        min_retrieval_score=0.0,
        RETRIEVAL_INTELLIGENCE_ENABLED=True,
        EMBEDDING_PRICE_PER_1M_TOKENS_USD=0.25,
    )
    dataset = EvaluationDataset.model_validate(
        {
            "dataset_id": "runner-test",
            "version": "1",
            "name": "Runner test",
            "synthetic": True,
            "documents": [
                {
                    "document_id": "rag",
                    "filename": "rag.txt",
                    "text": "RAG combines retrieval with grounded generation using source documents.",
                }
            ],
            "cases": [
                {
                    "case_id": "what-is-rag",
                    "question": "What does RAG combine?",
                    "expected_answer": "RAG combines retrieval with grounded generation.",
                    "relevant_document_ids": ["rag"],
                    "expected_keywords": ["retrieval", "generation"],
                }
            ],
        }
    )
    store = EvaluationStore(tmp_path / "evaluation.sqlite3")
    try:
        result = EvaluationRunner(
            settings,
            store,
            embedder=DemoHashEmbedder(),
            allow_provider_calls=False,
        ).run(
            dataset,
            "evaluation-test",
            k_values=[1, 3],
            compare_cache=True,
            compare_retrieval=True,
        )
    finally:
        store.close()

    assert result["status"] == "completed"
    assert result["success_count"] == 1
    assert result["dataset_synthetic"] is True
    assert result["routing"]["provider_calls_enabled"] is False
    assert result["cache"]["generation_calls_avoided"] == 1
    assert result["case_results"][0]["retrieved_ids"] == ["rag"]
    assert result["retrieval"]["3"]["recall"] == 1.0
    assert (
        result["case_results"][0]["answer_quality"]["heuristic_context_token_coverage"] is not None
    )
    assert result["stage_availability"]["reranking_ms"] == "disabled"
    assert result["stage_availability"]["model_routing_ms"] == "not_used"
    assert result["configuration"]["retrieval_intelligence_enabled"] is True
    assert result["configuration"]["multi_query_retrieval_enabled"] is True
    assert "question" not in result["case_results"][0]
    assert result["cost"]["actual_cost_usd"] is None
    comparison = result["retrieval_comparison"]
    assert comparison["status"] == "measured"
    assert comparison["synthetic_dataset"] is True
    assert comparison["metrics"]["baseline"]["3"]["recall"] == 1.0
    assert comparison["metrics"]["intelligent"]["3"]["recall"] == 1.0
    assert comparison["embedding_cost_status"] == "estimated_from_configured_price"
    assert comparison["estimated_embedding_cost_usd"]["intelligent"] is not None
    assert comparison["case_results"][0]["baseline"]["latency_ms"] >= 0


def test_runner_aggregates_reported_usage_and_labels_cost_as_estimated(
    tmp_path: Path,
) -> None:
    settings = Settings(
        _env_file=None,
        APP_ENV="testing",
        EVALUATION_DATABASE_URL=f"sqlite:///{tmp_path / 'evaluations.sqlite3'}",
        CORPUS_DIR=str(tmp_path / "tenant-documents"),
        chunk_size_tokens=64,
        chunk_overlap_tokens=4,
        min_retrieval_score=0.0,
    )
    dataset = _dataset()
    dataset = dataset.model_copy(
        update={
            "documents": [
                dataset.documents[0].model_copy(
                    update={"text": "Text with enough shared evidence for an answer."}
                )
            ]
        }
    )

    class FixedCostProvider:
        name = "test-provider"

        def generate(self, query, retrieved_chunks, **kwargs):
            del query, kwargs
            return AnswerResult(
                answer="Text with enough shared evidence for an answer.",
                source_chunk_ids=tuple(item.chunk.chunk_id for item in retrieved_chunks),
                input_tokens=10,
                output_tokens=5,
                model_name="test-model",
                provider_name=self.name,
                selected_tier="economy",
                estimated_cost_usd=0.001,
                cost_status="estimated",
            )

    store = EvaluationStore(tmp_path / "evaluation.sqlite3")
    try:
        result = EvaluationRunner(
            settings,
            store,
            embedder=DemoHashEmbedder(),
            provider_factory=FixedCostProvider,
        ).run(dataset, "evaluation-test", k_values=[1], compare_cache=True)
    finally:
        store.close()

    assert result["cost"]["estimated_total_usd"] == pytest.approx(0.002)
    assert result["cost"]["actual_cost_usd"] is None
    assert result["cost"]["status"] == "estimated"
    assert result["cost"]["known_cost_count"] == 2
    assert result["cost"]["unknown_cost_count"] == 0
    assert result["cost"]["estimated_cost_by_provider_model"] == {
        "test-provider:test-model": pytest.approx(0.002)
    }
    assert result["routing"]["tiers"]["economy"]["count"] == 2
    assert result["cache"]["estimated_savings_usd"] == pytest.approx(0.001)
    assert result["cache"]["generation_calls_avoided"] == 1
