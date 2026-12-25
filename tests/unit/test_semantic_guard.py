from pathlib import Path

import pytest

from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from backend.app.services.answer_provider import ExtractiveAnswerProvider
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.rag_service import RagService
from backend.app.services.semantic_guard import compare_queries, normalize_query
from tests.unit.test_concurrent_ask import WordTokenizer


@pytest.mark.parametrize(
    ("cached", "incoming", "reason"),
    [
        ("What was revenue in 2023?", "What was revenue in 2024?", "numbers_differ"),
        ("Refund window is 30 days?", "Refund window is 60 days?", "numbers_differ"),
        ("What was Q3 revenue?", "What was Q4 revenue?", "dates_differ"),
        ("Sales in March", "Sales in April", "dates_differ"),
        ("What did we ship last quarter?", "What do we ship next quarter?", "dates_differ"),
        ("Is the VPN required?", "Is the VPN not required?", "negation_differs"),
        ("Which plans include support?", "Which plans don't include support?", "negation_differs"),
        ("How do I enable SSO?", "How do I disable SSO?", "opposite_qualifiers"),
        ("Monthly price of Pro", "Annual price of Pro", "opposite_qualifiers"),
        ("Can I cancel before renewal?", "Can I cancel after renewal?", "opposite_qualifiers"),
        # Found by the realistic ablation workload (near-duplicate API versions, caregivers).
        ("Rate limit for Atlas API v2?", "Rate limit for Atlas API v3?", "identifiers_differ"),
        ("Max payload in API v3?", "Max payload in API version 2?", "identifiers_differ"),
        ("Who handles SEV1 incidents?", "Who handles SEV2 incidents?", "identifiers_differ"),
        ("Leave for the primary caregiver?", "Leave for the secondary caregiver?", "opposite_qualifiers"),
        ("Per diem for domestic trips?", "Per diem for international trips?", "opposite_qualifiers"),
        ("What is the maximum upload size?", "What is the minimum upload size?", "opposite_qualifiers"),
    ],
)
def test_guard_rejects_questions_that_ask_for_different_facts(cached, incoming, reason) -> None:
    decision = compare_queries(cached, incoming)
    assert decision.compatible is False
    assert reason in decision.reasons
    assert compare_queries(incoming, cached).compatible is False  # symmetric


@pytest.mark.parametrize(
    ("cached", "incoming"),
    [
        ("What is the design budget?", "How big is the design budget?"),
        ("What was revenue this year?", "What was revenue in the current year?"),
        ("Cost of 1,000 units", "cost of 1000 units"),
        ("Who may approve expenses?", "Who can approve expenses?"),
        ("How do I turn on SSO?", "How can I enable single sign-on?"),
        ("Refund   window for ANNUAL plans?", "refund window for yearly plans"),
        ("What is the rate limit in API v3?", "What is the rate limit in API version 3?"),
        ("Who owns SEV1 incidents?", "Who is responsible for sev1 incidents?"),
    ],
)
def test_guard_accepts_paraphrases(cached, incoming) -> None:
    assert compare_queries(cached, incoming).compatible is True


def test_normalized_query_is_case_and_space_insensitive() -> None:
    assert normalize_query("  What IS\tRAG? ") == "what is rag?"


RESPONSE = {
    "status": "supported",
    "answer": "Revenue was 10 million.",
    "citations": [{"document_id": "doc-a", "chunk_id": "chunk-a", "source_path": "a.txt"}],
    "cost_usd": 0.001,
}


@pytest.fixture
def store(tmp_path: Path):
    vector_store = QdrantVectorStore(str(tmp_path / "qdrant"), "docs", 2)
    yield vector_store
    vector_store.client.close()


def _write(store: QdrantVectorStore, vector, query: str | None, answer: str = "A") -> None:
    store.upsert_cache(
        vector,
        {**RESPONSE, "answer": answer},
        "tenant-a",
        "v1",
        60,
        permission_scope="scope",
        top_k=3,
        query=query,
    )


def _lookup(store: QdrantVectorStore, vector, query: str):
    return store.search_cache_guarded(
        vector, "tenant-a", "v1", 0.9, query=query, permission_scope="scope", top_k=3
    )


def test_store_rejects_a_near_miss_and_serves_a_compatible_question(store) -> None:
    _write(store, [1.0, 0.0], "What was revenue in 2023?")

    rejected = _lookup(store, [1.0, 0.0], "What was revenue in 2024?")
    assert rejected.response is None
    assert rejected.guard_rejections == 1
    assert rejected.rejection_reasons == ["numbers_differ"]

    accepted = _lookup(store, [1.0, 0.0], "what was the revenue in 2023")
    assert accepted.response is not None
    assert accepted.similarity == pytest.approx(1.0)


def test_store_checks_the_next_candidate_after_a_rejection(store) -> None:
    _write(store, [1.0, 0.0], "Revenue in 2023?", answer="2023 answer")
    _write(store, [0.96, 0.28], "Revenue in 2024?", answer="2024 answer")

    lookup = _lookup(store, [1.0, 0.0], "Revenue in 2024?")
    assert lookup.guard_rejections == 1
    assert lookup.response is not None
    assert lookup.response["answer"] == "2024 answer"


def test_entries_without_their_question_are_a_miss_for_guarded_lookups(store) -> None:
    _write(store, [1.0, 0.0], None)
    lookup = _lookup(store, [1.0, 0.0], "What was revenue in 2023?")
    assert lookup.response is None
    assert lookup.missing_query_entries == 1
    # The store API without a question keeps its earlier behaviour.
    assert store.search_cache([1.0, 0.0], "tenant-a", "v1", 0.9, permission_scope="scope", top_k=3)


class SameVectorEmbedder:
    """Every text gets the same vector, so only the guard can tell questions apart."""

    tokenizer = WordTokenizer()
    dimension = 2

    def embed_documents(self, texts):
        return [[1.0, 0.0] for _ in texts]

    def embed_query(self, text):
        return [1.0, 0.0]


def test_service_reports_semantic_guard_rejected(tmp_path: Path) -> None:
    documents = tmp_path / "documents"
    documents.mkdir()
    (documents / "revenue.txt").write_text(
        "Revenue was 10 million in 2023 and 12 million in 2024.", encoding="utf-8"
    )
    vector_store = QdrantVectorStore(str(tmp_path / "qdrant"), "docs", 2)
    embedder = SameVectorEmbedder()
    service = RagService(
        loader=DocumentLoader(documents, 1_000_000),
        chunker=TextChunker(embedder.tokenizer, 100, 10),
        embedder=embedder,
        vector_store=vector_store,
        answer_provider=ExtractiveAnswerProvider(),
        min_retrieval_score=0.0,
    )
    try:
        service.ingest("tenant-default")
        first = service.ask("What was revenue in 2023?", 3)
        assert first["status"] == "supported"
        assert first["cache_hit"] is False

        other_year = service.ask("What was revenue in 2024?", 3)
        assert other_year["cache_hit"] is False
        assert other_year["cache_status"] == "miss"
        assert other_year["cache_reason"] == "semantic_guard_rejected"

        paraphrase = service.ask("Tell me the revenue for 2023", 3)
        assert paraphrase["cache_hit"] is True
        assert paraphrase["cache_status"] == "semantic_hit"
    finally:
        vector_store.client.close()


def test_threshold_report_counts_true_and_false_hits() -> None:
    from backend.app.services.semantic_cache_eval import recommend, score_pairs, threshold_table

    pairs = [
        {"id": "p", "label": "paraphrase", "cached": "Revenue in 2023?", "incoming": "2023 revenue?"},
        {"id": "n", "label": "near_miss", "cached": "Revenue in 2023?", "incoming": "Revenue in 2024?"},
    ]
    vectors = {
        "Revenue in 2023?": [1.0, 0.0],
        "2023 revenue?": [0.95, 0.31224989991991997],
        "Revenue in 2024?": [0.99, 0.14106735979665885],
    }
    scored = score_pairs(pairs, lambda texts: [vectors[text] for text in texts])
    rows = {row["threshold"]: row for row in threshold_table(scored, [0.9, 0.96])}

    assert rows[0.9]["true_hit_rate_no_guard"] == 1.0
    assert rows[0.9]["false_hit_rate_no_guard"] == 1.0
    assert rows[0.9]["false_hit_rate_with_guard"] == 0.0
    assert rows[0.96]["true_hit_rate_with_guard"] == 0.0
    assert recommend(list(rows.values())) == 0.9


@pytest.mark.parametrize(
    ("cached", "incoming", "reason"),
    [
        ("What is the hotel limit in Berlin?", "What is the hotel limit in Madrid?", "entity_differs"),
        ("Who is Rahul Verma's manager?", "Who is Emma Wilson's manager?", "entity_differs"),
        ("What does the Team plan include?", "What does the Business plan include?", "entity_differs"),
        ("Who leads the finance team?", "Who leads the legal team?", "opposite_qualifiers"),
        (
            "How many people work in customer support?",
            "How many people work in human resources?",
            "opposite_qualifiers",
        ),
    ],
)
def test_guard_rejects_a_different_name_place_product_or_department(cached, incoming, reason) -> None:
    decision = compare_queries(cached, incoming)
    assert not decision.compatible
    assert reason in decision.reasons


@pytest.mark.parametrize(
    ("cached", "incoming"),
    [
        ("How do I request access to Jira?", "How can I get access to Jira?"),  # "I" is not a name
        ("Who approves expenses for Priya Sharma?", "Who signs off on Priya Sharma's expenses?"),
        ("What is the main risk in the plan?", "What is the biggest risk in the plan?"),
    ],
)
def test_entity_rule_keeps_paraphrases(cached, incoming) -> None:
    assert compare_queries(cached, incoming).compatible


def test_entity_rule_reads_capitals_from_the_incoming_question_only() -> None:
    # The cache stores its question normalized (lower case); the new question arrives as typed.
    stored = normalize_query("What is the hotel limit in Berlin?")
    assert not compare_queries(stored, "What is the hotel limit in Madrid?").compatible
    assert compare_queries(stored, "What is the hotel limit in Berlin?").compatible
