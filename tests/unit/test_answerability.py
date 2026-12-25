"""The pre-generation check: a named year or identifier must appear in the evidence."""

from pathlib import Path

import pytest

from backend.app.core.config import Settings
from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from backend.app.services.answerability import missing_terms, required_terms
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.rag_service import RagService
from tests.unit.test_concurrent_ask import DIMENSION, TENANT, GatedProvider, HashingEmbedder

API_V2 = "Atlas API v2 allows 600 requests per minute."
PRICING_2023 = "In 2023 the Starter plan cost 12 USD per user per month."
SEV_RUNBOOK = "A SEV1 page must be acknowledged within 5 minutes."


@pytest.mark.parametrize(
    ("question", "expected"),
    [
        ("What is the rate limit for Atlas API v4?", {"v4"}),
        ("What was the Starter price in 2022?", {"2022"}),
        ("What was revenue in FY2025?", {"2025"}),
        ("How fast is a SEV2 page acknowledged?", {"sev2"}),
        ("Is the hotel limit 200 dollars per night?", set()),  # plain numbers are not required
        ("What changed last quarter?", set()),
        ("And in the following year?", set()),
    ],
)
def test_required_terms(question, expected) -> None:
    assert required_terms(question) == expected


def test_missing_terms_compare_against_the_evidence() -> None:
    assert missing_terms("What is the rate limit for Atlas API v4?", [API_V2]) == ("v4",)
    assert missing_terms("What is the rate limit for Atlas API v2?", [API_V2]) == ()
    assert missing_terms("What was the Starter price in 2022?", [PRICING_2023]) == ("2022",)
    assert missing_terms("What did Starter cost in fiscal year 2023?", [PRICING_2023]) == ()
    assert missing_terms("Within how long is a SEV1 page acknowledged?", [SEV_RUNBOOK]) == ()
    assert missing_terms("What about version 2?", [API_V2]) == ()  # "version 2" means v2
    assert missing_terms("Is the limit 200 per minute?", [API_V2]) == ()


def test_the_check_is_on_by_default_in_settings() -> None:
    assert Settings(_env_file=None).ANSWERABILITY_CHECK_ENABLED is True


@pytest.fixture
def make_service(tmp_path: Path):
    stores = []

    def build(enabled: bool) -> tuple[RagService, GatedProvider]:
        documents = tmp_path / f"documents-{enabled}"
        documents.mkdir()
        (documents / "api-v2.txt").write_text(API_V2, encoding="utf-8")
        (documents / "pricing.txt").write_text(PRICING_2023, encoding="utf-8")
        store = QdrantVectorStore(str(tmp_path / f"qdrant-{enabled}"), "docs", DIMENSION)
        stores.append(store)
        embedder = HashingEmbedder()
        provider = GatedProvider()
        service = RagService(
            loader=DocumentLoader(documents, 1_000_000),
            chunker=TextChunker(embedder.tokenizer, 200, 20),
            embedder=embedder,
            vector_store=store,
            answer_provider=provider,
            min_retrieval_score=0.0,
            semantic_cache_enabled=False,
            answerability_check_enabled=enabled,
        )
        service.ingest(TENANT)
        return service, provider

    yield build
    for store in stores:
        store.client.close()


def test_unknown_version_is_refused_without_a_model_call(make_service) -> None:
    service, provider = make_service(True)

    result = service.ask("What is the rate limit for Atlas API v4?", 2, TENANT)

    assert result["status"] == "insufficient_evidence"
    assert result["routing_reason"] == "question_terms_not_in_evidence"
    assert result["routing_status"] == "not_required"
    assert result["citations"] == []
    assert provider.calls == 0


def test_known_version_still_reaches_the_model(make_service) -> None:
    service, provider = make_service(True)

    result = service.ask("What is the rate limit for Atlas API v2?", 2, TENANT)

    assert result["status"] == "supported"
    assert provider.calls == 1


def test_disabled_check_keeps_the_previous_behaviour(make_service) -> None:
    service, provider = make_service(False)

    service.ask("What is the rate limit for Atlas API v4?", 2, TENANT)

    assert provider.calls == 1
