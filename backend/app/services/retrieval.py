import math
import re
from collections import Counter
from dataclasses import replace
from typing import Protocol

from backend.app.models.domain import RetrievedChunk

_TOKEN_PATTERN = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)


def _tokens(text: str) -> list[str]:
    return [token.casefold() for token in _TOKEN_PATTERN.findall(text)]


def bm25_rank(
    query: str,
    candidates: list[RetrievedChunk],
    *,
    limit: int,
    k1: float = 1.5,
    b: float = 0.75,
) -> list[RetrievedChunk]:
    """Rank chunks with Okapi BM25; returns no results for tokenless queries."""
    query_terms = set(_tokens(query))
    if not query_terms or not candidates or limit <= 0:
        return []

    tokenized = [_tokens(candidate.chunk.text) for candidate in candidates]
    frequencies = [Counter(tokens) for tokens in tokenized]
    document_frequency = Counter(
        term for terms in (set(tokens) for tokens in tokenized) for term in terms
    )
    average_length = sum(map(len, tokenized)) / len(tokenized)
    if average_length == 0:
        return []

    ranked: list[RetrievedChunk] = []
    document_count = len(candidates)
    for candidate, terms, term_frequencies in zip(candidates, tokenized, frequencies, strict=True):
        score = 0.0
        for term in query_terms:
            frequency = term_frequencies[term]
            if not frequency:
                continue
            inverse_document_frequency = math.log(
                1.0
                + (document_count - document_frequency[term] + 0.5)
                / (document_frequency[term] + 0.5)
            )
            denominator = frequency + k1 * (1.0 - b + b * len(terms) / average_length)
            score += inverse_document_frequency * frequency * (k1 + 1.0) / denominator
        if score > 0:
            ranked.append(
                replace(
                    candidate,
                    score=score,
                    dense_score=None,
                    keyword_score=score,
                    fusion_score=None,
                    rerank_score=None,
                )
            )
    ranked.sort(key=lambda item: (-item.score, item.chunk.document_id, item.chunk.chunk_id))
    return ranked[:limit]


def reciprocal_rank_fusion(
    dense_results: list[RetrievedChunk],
    keyword_results: list[RetrievedChunk],
    *,
    limit: int,
    rank_constant: int = 60,
) -> list[RetrievedChunk]:
    """Fuse independent result lists while preserving their original scores."""
    if limit <= 0:
        return []
    if rank_constant < 1:
        raise ValueError("rank_constant must be positive.")

    merged: dict[tuple[str, str], dict[str, object]] = {}
    for result_list, source in ((dense_results, "dense"), (keyword_results, "keyword")):
        for rank, result in enumerate(result_list, start=1):
            key = (result.chunk.document_id, result.chunk.chunk_id)
            item = merged.setdefault(
                key,
                {
                    "chunk": result.chunk,
                    "dense_score": None,
                    "keyword_score": None,
                    "fusion_score": 0.0,
                },
            )
            score = (
                result.dense_score
                if source == "dense" and result.dense_score is not None
                else result.keyword_score
                if source == "keyword" and result.keyword_score is not None
                else result.score
            )
            item[f"{source}_score"] = score
            item["fusion_score"] = float(item["fusion_score"]) + 1.0 / (rank_constant + rank)

    max_keyword_score = max(
        (
            float(item["keyword_score"])
            for item in merged.values()
            if item["keyword_score"] is not None
        ),
        default=0.0,
    )
    fused = []
    for item in merged.values():
        dense_score = item["dense_score"]
        keyword_score = item["keyword_score"]
        display_score = (
            float(dense_score)
            if dense_score is not None
            else float(keyword_score) / max_keyword_score
            if keyword_score is not None and max_keyword_score
            else 0.0
        )
        fused.append(
            RetrievedChunk(
                chunk=item["chunk"],
                score=display_score,
                dense_score=float(dense_score) if dense_score is not None else None,
                keyword_score=float(keyword_score) if keyword_score is not None else None,
                fusion_score=float(item["fusion_score"]),
            )
        )
    fused.sort(
        key=lambda item: (
            -(item.fusion_score or 0.0),
            item.chunk.document_id,
            item.chunk.chunk_id,
        )
    )
    return fused[:limit]


class Reranker(Protocol):
    def rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]: ...


class CrossEncoderReranker:
    def __init__(self, model_name: str) -> None:
        from sentence_transformers import CrossEncoder

        self.model = CrossEncoder(model_name)

    def rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
        if not candidates:
            return []
        scores = self.model.predict(
            [[query, item.chunk.text] for item in candidates],
            show_progress_bar=False,
        )
        reranked = [
            replace(item, rerank_score=float(score))
            for item, score in zip(candidates, scores, strict=True)
        ]
        reranked.sort(
            key=lambda item: (
                -(item.rerank_score or 0.0),
                item.chunk.document_id,
                item.chunk.chunk_id,
            )
        )
        return reranked
