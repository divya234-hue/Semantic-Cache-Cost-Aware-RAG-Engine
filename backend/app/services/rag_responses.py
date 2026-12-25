"""Build the response dictionaries RagService returns. Field names are part of the API."""

from __future__ import annotations

import math
from collections.abc import Sequence

from backend.app.models.domain import AnswerResult, RetrievedChunk
from backend.app.services.rag_cache import log_cache_decision

INSUFFICIENT_EVIDENCE_ANSWER = (
    "I don't have enough evidence in the indexed documents to answer this question."
)


def not_required_routing_metadata(request_id: str, reason: str) -> dict[str, object]:
    return {
        "request_id": request_id,
        "selected_provider": None,
        "selected_model": None,
        "selected_tier": "not_required",
        "routing_reason": reason,
        "fallback_applied": False,
        "original_tier": None,
        "final_tier": None,
        "total_tokens": None,
        "token_usage_status": "not_required",
        "generation_latency_ms": None,
        "estimated_cost_usd": None,
        "cost_status": "not_required",
        "cost_estimation_source": None,
        "routing_status": "not_required",
    }


def generation_metadata(result: AnswerResult, request_id: str) -> dict[str, object]:
    input_tokens = result.input_tokens
    output_tokens = result.output_tokens
    total_tokens = (
        input_tokens + output_tokens
        if input_tokens is not None and output_tokens is not None
        else None
    )
    return {
        "request_id": result.request_id or request_id,
        "selected_provider": result.provider_name,
        "selected_model": result.model_name,
        "selected_tier": result.selected_tier,
        "routing_reason": result.routing_reason,
        "fallback_applied": result.fallback_applied,
        "original_tier": result.original_tier,
        "final_tier": result.final_tier,
        "total_tokens": total_tokens,
        "token_usage_status": "actual" if total_tokens is not None else "unknown",
        "generation_latency_ms": result.latency_ms,
        "estimated_cost_usd": result.estimated_cost_usd,
        "cost_status": result.cost_status,
        "cost_estimation_source": result.cost_estimation_source,
        "routing_status": "completed" if result.selected_tier else "not_required",
    }


def corpus_changed_result(provider_name: str, request_id: str) -> dict[str, object]:
    """The tenant's corpus is being re-indexed; nothing may be answered from the old one."""
    return {
        "status": "insufficient_evidence",
        "answer": INSUFFICIENT_EVIDENCE_ANSWER,
        "citations": [],
        "provider": provider_name,
        "cache_hit": False,
        "cache_status": "invalidated",
        "cache_reason": "corpus_changed",
        "cache_similarity": None,
        "estimated_savings_usd": 0.0,
        **not_required_routing_metadata(request_id, "corpus_changed"),
        "route": "cheap",
        "escalated": False,
        "cost_usd": 0.0,
        "input_tokens": 0,
        "output_tokens": 0,
    }


def cached_result(
    response: dict[str, object],
    cache_status: str,
    tenant_id: str,
    similarity: float | None,
) -> dict[str, object]:
    estimated_savings = response.get("estimated_cost_usd", response.get("cost_usd", 0.0))
    if (
        not isinstance(estimated_savings, (int, float))
        or not math.isfinite(estimated_savings)
        or estimated_savings < 0
    ):
        estimated_savings = 0.0
    log_cache_decision(cache_status, "validated_entry", tenant_id)
    return {
        **response,
        "cache_hit": True,
        "cache_status": cache_status,
        "cache_reason": "validated_entry",
        "cache_similarity": similarity,
        "estimated_savings_usd": float(estimated_savings),
        "cost_usd": 0.0,
        "input_tokens": 0,
        "output_tokens": 0,
        "total_tokens": 0,
        "token_usage_status": "not_required",
        "selected_provider": None,
        "selected_model": None,
        "selected_tier": "not_required",
        "routing_reason": "cache_hit",
        "fallback_applied": False,
        "original_tier": None,
        "final_tier": None,
        "generation_latency_ms": None,
        "estimated_cost_usd": None,
        "cost_status": "not_required",
        "cost_estimation_source": None,
        "routing_status": "not_required",
    }


def no_answer_result(
    provider_name: str,
    cache_status: str,
    cache_reason: str,
    request_id: str,
    *,
    reason: str = "no_answer_generated",
) -> dict[str, object]:
    """No context passed the score filter, so no model was called."""
    return {
        "status": "insufficient_evidence",
        "answer": INSUFFICIENT_EVIDENCE_ANSWER,
        "citations": [],
        "provider": provider_name,
        "cache_hit": False,
        "cache_status": cache_status,
        "cache_reason": cache_reason,
        "cache_similarity": None,
        "estimated_savings_usd": 0.0,
        **not_required_routing_metadata(request_id, reason),
        "route": "cheap",
        "escalated": False,
        "cost_usd": None,
        "input_tokens": None,
        "output_tokens": None,
    }


def generated_result(
    answer_result: AnswerResult,
    eligible: Sequence[RetrievedChunk],
    *,
    default_provider: str,
    confidence_threshold: float,
    cache_status: str,
    cache_reason: str,
    request_id: str,
) -> dict[str, object]:
    """A model answer, downgraded to insufficient evidence when uncited or low-confidence."""
    citations = [
        {
            "document_id": item.chunk.document_id,
            "chunk_id": item.chunk.chunk_id,
            "source_path": item.chunk.source_path,
            "retrieval_score": item.score,
        }
        for item in eligible
        if item.chunk.chunk_id in answer_result.source_chunk_ids
    ]
    supported = bool(citations) and answer_result.confidence >= confidence_threshold
    return {
        "status": "supported" if supported else "insufficient_evidence",
        "answer": answer_result.answer if supported else INSUFFICIENT_EVIDENCE_ANSWER,
        "citations": citations if supported else [],
        "provider": answer_result.provider_name or default_provider,
        "model": answer_result.model_name,
        **generation_metadata(answer_result, request_id),
        "cache_hit": False,
        "cache_status": cache_status,
        "cache_reason": cache_reason,
        "cache_similarity": None,
        "estimated_savings_usd": 0.0,
        "route": answer_result.route,
        "escalated": answer_result.escalated,
        "cost_usd": answer_result.cost_usd,
        "input_tokens": answer_result.input_tokens,
        "output_tokens": answer_result.output_tokens,
    }


def evaluation_trace(
    retrieval_metadata: dict[str, object],
    eligible: Sequence[RetrievedChunk],
    stage_timings: dict[str, float],
) -> dict[str, object]:
    return {
        **retrieval_metadata,
        "retrieved_chunks": [
            {
                "document_id": item.chunk.document_id,
                "chunk_id": item.chunk.chunk_id,
                "text": item.chunk.text,
                "score": item.score,
            }
            for item in eligible
        ],
        "stage_timings_ms": dict(stage_timings),
    }
