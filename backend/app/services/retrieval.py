import math
import re
import threading
from collections import Counter
from collections.abc import Sequence
from dataclasses import replace
from typing import Protocol

from backend.app.models.domain import RetrievedChunk

_TOKEN_PATTERN = re.compile(r"[^\W_]+(?:['’-][^\W_]+)*", re.UNICODE)
_QUERY_STOP_WORDS = {
    "a",
    "about",
    "after",
    "again",
    "all",
    "also",
    "an",
    "and",
    "any",
    "are",
    "as",
    "at",
    "be",
    "before",
    "between",
    "but",
    "by",
    "can",
    "could",
    "did",
    "do",
    "does",
    "for",
    "from",
    "how",
    "i",
    "in",
    "into",
    "is",
    "it",
    "its",
    "of",
    "on",
    "or",
    "please",
    "should",
    "that",
    "the",
    "their",
    "them",
    "then",
    "there",
    "these",
    "they",
    "this",
    "those",
    "to",
    "was",
    "what",
    "when",
    "where",
    "which",
    "who",
    "why",
    "with",
    "would",
}
_FOLLOW_UP_PATTERN = re.compile(
    r"\b(it|its|they|them|their|this|that|these|those|there|also|"
    r"what about|how about|and what|why is that|how so)\b",
    re.IGNORECASE,
)
_COMPLEXITY_PATTERN = re.compile(
    r"\b(compare|contrast|difference|differences|evaluate|analy[sz]e|"
    r"trade[- ]?off|pros and cons|relationship|relationship between|"
    r"both|all|each|why|explain)\b",
    re.IGNORECASE,
)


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
    """Rank chunks with Okapi BM25; returns no results without a meaningful query term."""
    query_terms = set(_tokens(query)) - _QUERY_STOP_WORDS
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
    return reciprocal_rank_fusion_many(
        [
            [
                replace(
                    result,
                    dense_score=result.dense_score
                    if result.dense_score is not None
                    else result.score,
                )
                for result in dense_results
            ],
            [
                replace(
                    result,
                    dense_score=None,
                    keyword_score=(
                        result.keyword_score if result.keyword_score is not None else result.score
                    ),
                )
                for result in keyword_results
            ],
        ],
        limit=limit,
        rank_constant=rank_constant,
    )


def reciprocal_rank_fusion_many(
    result_lists: Sequence[Sequence[RetrievedChunk]],
    *,
    limit: int,
    rank_constant: int = 60,
) -> list[RetrievedChunk]:
    """Fuse any number of ranked lists, retaining the best modality scores."""
    if limit <= 0:
        return []
    if rank_constant < 1:
        raise ValueError("rank_constant must be positive.")

    merged: dict[tuple[str, str], dict[str, object]] = {}
    for result_list in result_lists:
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
            dense_score = result.dense_score
            keyword_score = result.keyword_score
            if dense_score is not None:
                previous = item["dense_score"]
                item["dense_score"] = (
                    dense_score if previous is None else max(float(previous), dense_score)
                )
            elif keyword_score is not None:
                previous = item["keyword_score"]
                item["keyword_score"] = (
                    keyword_score if previous is None else max(float(previous), keyword_score)
                )
            else:
                item["dense_score"] = result.score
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


# Earlier turns given to rewriting and to the answer model: the last few, each cut short.
MAX_CONTEXT_TURNS = 4
MAX_CONTEXT_TURN_CHARS = 400
# A question that opens with a joining word ("And in the following year?") continues the last turn.
_LEADING_CONTINUATION = re.compile(r"^\s*(?:and|or|but|so|then)\b", re.IGNORECASE)


def bounded_conversation_context(
    conversation_context: Sequence[object] = (),
) -> tuple[dict[str, str], ...]:
    """The last user/assistant turns, whitespace-collapsed and cut to a fixed length."""
    turns: list[dict[str, str]] = []
    for turn in list(conversation_context)[-MAX_CONTEXT_TURNS:]:
        if isinstance(turn, dict):
            role = turn.get("role")
            content = turn.get("content")
        else:
            role = getattr(turn, "role", None)
            content = getattr(turn, "content", None)
        if role not in {"user", "assistant"} or not isinstance(content, str):
            continue
        clean_content = " ".join(content.split())
        if clean_content:
            turns.append({"role": role, "content": clean_content[:MAX_CONTEXT_TURN_CHARS]})
    return tuple(turns)


def is_follow_up(query: str, conversation_context: Sequence[object] = ()) -> bool:
    """True when the question needs the earlier turns to be understood."""
    if not bounded_conversation_context(conversation_context):
        return False
    return bool(_FOLLOW_UP_PATTERN.search(query) or _LEADING_CONTINUATION.search(query))


def rewrite_query(query: str, conversation_context: Sequence[object] = ()) -> str:
    """Resolve follow-up references by explicitly retaining the original question."""
    if not is_follow_up(query, conversation_context):
        return query
    context_lines = [
        f"{turn['role']}: {turn['content']}"
        for turn in bounded_conversation_context(conversation_context)
    ]
    return (
        "Resolve the follow-up using this recent conversation context:\n"
        + "\n".join(context_lines)
        + f"\nFollow-up question (preserve its intent): {query}"
    )


def generate_search_queries(query: str, *, max_queries: int = 3) -> list[str]:
    """Build bounded lexical/phrase variants without external model calls."""
    if max_queries < 1:
        raise ValueError("max_queries must be positive.")
    queries = [query]

    clauses = re.split(r"[?.!;,:]|\b(?:and|but|while|whereas)\b", query, flags=re.IGNORECASE)
    for clause in clauses:
        clause = " ".join(clause.split()).strip()
        if len(_tokens(clause)) >= 2 and clause.casefold() not in {
            item.casefold() for item in queries
        }:
            queries.append(clause)
            if len(queries) >= max_queries:
                return queries

    terms = [term for term in _tokens(query) if term not in _QUERY_STOP_WORDS]
    distinct_terms = list(dict.fromkeys(terms))
    if len(distinct_terms) >= 2:
        focused_query = " ".join(distinct_terms[:12])
        if focused_query.casefold() not in {item.casefold() for item in queries}:
            queries.append(focused_query)
    return queries[:max_queries]


def adaptive_retrieval_depth(query: str, requested_top_k: int) -> int:
    """Use fewer context slots for direct lookups; expand again for weak evidence."""
    if requested_top_k <= 1:
        return requested_top_k
    words = _tokens(query)
    if _COMPLEXITY_PATTERN.search(query) or len(words) >= 24:
        return requested_top_k
    if len(words) <= 8:
        return max(1, math.ceil(requested_top_k * 0.6))
    return max(1, math.ceil(requested_top_k * 0.8))


def compress_retrieved_chunks(
    query: str,
    candidates: Sequence[RetrievedChunk],
) -> list[RetrievedChunk]:
    """Keep query-relevant sentences while preserving chunk IDs and citation metadata."""
    query_terms = {
        term for term in _tokens(query) if term not in _QUERY_STOP_WORDS and len(term) > 1
    }
    if not query_terms:
        return list(candidates)

    compressed: list[RetrievedChunk] = []
    for candidate in candidates:
        sentences = re.split(r"(?<=[.!?])\s+|\n+", candidate.chunk.text.strip())
        sentence_scores = [
            len(query_terms & set(_tokens(sentence))) if sentence.strip() else 0
            for sentence in sentences
        ]
        best_score = max(sentence_scores, default=0)
        if best_score == 0:
            continue
        retained = [
            sentence.strip()
            for sentence, score in zip(sentences, sentence_scores, strict=True)
            if score >= max(1, math.ceil(best_score * 0.5))
        ]
        if retained:
            compressed.append(
                replace(candidate, chunk=replace(candidate.chunk, text=" ".join(retained)))
            )
    return compressed


class Reranker(Protocol):
    def rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]: ...


class CrossEncoderReranker:
    # Reranking runs outside the tenant lock, and a model's fast tokenizer is not guaranteed to
    # be thread-safe. Class-level so the lock also exists on instances built without __init__.
    _lock = threading.Lock()

    def __init__(self, model_name: str) -> None:
        from sentence_transformers import CrossEncoder

        self.model = CrossEncoder(model_name)
        self._lock = threading.Lock()

    def rerank(self, query: str, candidates: list[RetrievedChunk]) -> list[RetrievedChunk]:
        if not candidates:
            return []
        with self._lock:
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
