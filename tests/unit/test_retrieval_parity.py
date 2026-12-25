"""ask() and retrieve_for_evaluation() rank context through the same RetrievalPipeline."""

from pathlib import Path

import pytest

from backend.app.repositories.qdrant_vector_store import QdrantVectorStore
from backend.app.services.chunking import TextChunker
from backend.app.services.document_loader import DocumentLoader
from backend.app.services.rag_service import RagService
from tests.unit.test_concurrent_ask import DIMENSION, TENANT, GatedProvider, HashingEmbedder

DOCUMENTS = {
    "api-v2.txt": "Atlas API v2 allows 600 requests per minute. Version 2 pages hold 100 items.",
    "api-v3.txt": "Atlas API v3 allows 1200 requests per minute. Version 3 pages hold 500 items.",
    "leave.txt": "Full-time employees receive 24 days of annual leave. Carry over is 5 days.",
    "travel.txt": "The hotel cap is 180 USD per night in standard cities and 260 in London.",
}
QUESTIONS = [
    ("How many requests per minute does Atlas API v3 allow?", []),
    ("What is the hotel cap in London?", []),
    (
        "And what about version 2?",
        [
            {"role": "user", "content": "What is the rate limit for Atlas API v3?"},
            {"role": "assistant", "content": "1200 requests per minute."},
        ],
    ),
]


@pytest.fixture
def service(tmp_path: Path):
    documents = tmp_path / "documents"
    documents.mkdir()
    for name, text in DOCUMENTS.items():
        (documents / name).write_text(text, encoding="utf-8")
    store = QdrantVectorStore(str(tmp_path / "qdrant"), "docs", DIMENSION)
    embedder = HashingEmbedder()
    rag = RagService(
        loader=DocumentLoader(documents, 1_000_000),
        chunker=TextChunker(embedder.tokenizer, 200, 20),
        embedder=embedder,
        vector_store=store,
        answer_provider=GatedProvider(),  # always answers, so ask() exposes its context
        min_retrieval_score=0.0,
        semantic_cache_enabled=False,
        retrieval_intelligence_enabled=True,
    )
    rag.ingest(TENANT)
    yield rag
    store.client.close()


@pytest.mark.parametrize(("question", "context"), QUESTIONS)
@pytest.mark.parametrize("use_intelligence", [False, True])
def test_ask_and_evaluation_retrieve_the_same_context(
    service, question, context, use_intelligence
) -> None:
    chunks, metadata = service.retrieve_for_evaluation(
        question,
        4,
        TENANT,
        conversation_context=context,
        use_intelligence=use_intelligence,
    )
    answer = service.ask(
        question,
        4,
        TENANT,
        conversation_context=context,
        include_evaluation_trace=True,
        retrieval_intelligence_override=use_intelligence,
    )
    trace = answer["_evaluation_trace"]
    assert [item.chunk.chunk_id for item in chunks] == [
        item["chunk_id"] for item in trace["retrieved_chunks"]
    ]
    for key in ("selected_top_k", "candidate_depth", "retrieval_query_count",
                "retrieval_query_token_count"):  # fmt: skip
        assert metadata[key] == trace[key]
