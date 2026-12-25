import logging
import math
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, replace
from typing import Protocol

from backend.app.core.config import Settings
from backend.app.models.domain import AnswerResult, RetrievedChunk
from backend.app.services.answer_provider import (
    ExtractiveAnswerProvider,
    ProviderBudgetExceededError,
    ProviderError,
    RoutedAnswerProvider,
)
from backend.app.services.optional_kwargs import supported_kwargs
from backend.app.services.query_complexity import ComplexityScore, score_query

logger = logging.getLogger(__name__)
_TIER_ORDER = ("economy", "standard", "premium")
_TIER_LEVEL = {tier: index for index, tier in enumerate(_TIER_ORDER)}
_TIER_FOR_ACTION = {"premium": "premium", "standard": "standard", "economy": "economy"}


class ModelProvider(Protocol):
    def is_available(self) -> bool: ...

    def generate_for_model(
        self,
        query: str,
        retrieved_chunks: Sequence[RetrievedChunk],
        model: str,
    ) -> AnswerResult | None: ...


class BudgetMetrics(Protocol):
    def reserve_daily_budget(
        self, tenant_id: str, request_id: str, amount_usd: float, limit_usd: float
    ) -> bool: ...

    def release_daily_budget(self, tenant_id: str, request_id: str) -> None: ...

    def record_model_event(
        self,
        tenant_id: str,
        request_id: str,
        event_type: str,
        provider: str | None,
        model: str | None,
        tier: str | None,
        reason: str,
        *,
        latency_ms: float | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        estimated_cost_usd: float | None = None,
        cost_status: str = "unknown",
    ) -> None: ...


@dataclass(frozen=True)
class ModelSpec:
    tier: str
    provider: str
    model: str


@dataclass(frozen=True)
class RouteDecision:
    tier: str
    provider: str
    model: str
    reason: str
    original_tier: str
    fallback_applied: bool
    estimated_cost_usd: float | None
    estimated_input_tokens: int
    signals: tuple[str, ...] = ()


class ModelRouter:
    name = "model-router"

    def __init__(
        self,
        settings: Settings,
        metrics_store: BudgetMetrics | None = None,
        providers: Mapping[str, ModelProvider] | None = None,
    ) -> None:
        self.settings = settings
        self.metrics_store = metrics_store
        if providers is None:
            provider_names = {self._tier_spec(tier).provider for tier in _TIER_ORDER}
            if settings.FALLBACK_PROVIDER:
                provider_names.add(settings.FALLBACK_PROVIDER)
            default_provider = {
                name: RoutedAnswerProvider(
                    settings.model_copy(update={"LLM_PROVIDER": name}),
                    ExtractiveAnswerProvider(),
                )
                for name in provider_names
            }
            self.providers: dict[str, ModelProvider] = default_provider
        else:
            self.providers = dict(providers)

    def close(self) -> None:
        for provider in self.providers.values():
            close = getattr(provider, "close", None)
            if close is not None:
                close()

    def status(self) -> dict[str, object]:
        tiers: dict[str, dict[str, object]] = {}
        for tier in _TIER_ORDER:
            spec = self._tier_spec(tier)
            tiers[tier] = {
                "provider": spec.provider,
                "model": spec.model,
                "enabled": self._tier_enabled(tier),
                "available": self._provider_available(spec.provider),
            }
        return {
            "enabled": self.settings.ROUTING_ENABLED,
            "maximum_tier": self.settings.MAX_MODEL_TIER,
            "tiers": tiers,
            "fallback_configured": bool(
                self.settings.ROUTING_FALLBACK_ENABLED and self.settings.FALLBACK_PROVIDER
            ),
        }

    def generate(
        self,
        query: str,
        retrieved_chunks: Sequence[RetrievedChunk],
        *,
        retrieval_confidence: float | None = None,
        task_type: str = "rag",
        tenant_id: str = "tenant-default",
        request_id: str = "untracked",
        conversation_context: Sequence[dict[str, str]] = (),
    ) -> AnswerResult | None:
        """Route and generate. `conversation_context` holds earlier turns for a follow-up:
        the provider shows them to the model as context, never as evidence."""
        routing_started = time.perf_counter()
        if self.evidence_level(retrieved_chunks, retrieval_confidence) == "insufficient":
            # Weak evidence does not buy a stronger model: no model can ground an answer here.
            if self.metrics_store is not None:
                self.metrics_store.record_model_event(
                    tenant_id,
                    request_id,
                    "routing_decision",
                    None,
                    None,
                    None,
                    "insufficient_evidence",
                )
            return AnswerResult(
                answer="",
                source_chunk_ids=(),
                confidence=0.0,
                input_tokens=0,
                output_tokens=0,
                cost_usd=0.0,
                routing_reason="insufficient_evidence",
                estimated_cost_usd=0.0,
                cost_status="not_required",
                request_id=request_id,
                routing_latency_ms=(time.perf_counter() - routing_started) * 1000,
            )
        decision = self.select_route(
            query,
            retrieved_chunks,
            retrieval_confidence=retrieval_confidence,
            task_type=task_type,
            tenant_id=tenant_id,
            request_id=request_id,
        )
        self._event(
            tenant_id,
            request_id,
            "routing_decision",
            decision,
            decision.reason,
        )
        routing_latency_ms = (time.perf_counter() - routing_started) * 1000
        candidates = self._fallback_candidates(decision)
        last_error: ProviderError | None = None
        fallbacks_used = 0
        for candidate_index, spec in enumerate(candidates):
            if candidate_index > 0:
                if (
                    not self.settings.ROUTING_FALLBACK_ENABLED
                    or fallbacks_used >= self.settings.ROUTING_MAX_FALLBACK_ATTEMPTS
                ):
                    break
                fallbacks_used += 1
                self._event(
                    tenant_id,
                    request_id,
                    "fallback_attempt",
                    spec,
                    "fallback_applied",
                )
            if not self._provider_available(spec.provider):
                last_error = ProviderError("No configured model provider is available.")
                self._event(
                    tenant_id,
                    request_id,
                    "provider_unavailable",
                    spec,
                    "provider_unavailable",
                )
                continue
            candidate_cost, _estimated_input_tokens = self._estimate_cost(
                spec, query, retrieved_chunks, conversation_context
            )
            if not self._within_request_budget(candidate_cost):
                self._event(
                    tenant_id,
                    request_id,
                    "budget_rejected",
                    spec,
                    "cost_limit_exceeded",
                    estimated_cost_usd=candidate_cost,
                )
                continue
            if candidate_index > 0 and not self._reserve_daily_budget(
                tenant_id, request_id, candidate_cost
            ):
                self._event(
                    tenant_id,
                    request_id,
                    "budget_rejected",
                    spec,
                    "cost_limit_exceeded",
                    estimated_cost_usd=candidate_cost,
                )
                continue

            provider = self.providers[spec.provider]
            started = time.perf_counter()
            self._event(
                tenant_id,
                request_id,
                "provider_selected",
                spec,
                decision.reason if candidate_index == 0 else "fallback_applied",
                estimated_cost_usd=candidate_cost,
            )
            try:
                context_kwargs = (
                    supported_kwargs(
                        provider.generate_for_model, conversation_context=conversation_context
                    )
                    if conversation_context
                    else {}
                )
                result = provider.generate_for_model(
                    query, retrieved_chunks, spec.model, **context_kwargs
                )
            except ProviderError as exc:
                last_error = exc
                self._event(
                    tenant_id,
                    request_id,
                    "provider_error",
                    spec,
                    exc.error_code,
                    latency_ms=(time.perf_counter() - started) * 1000,
                )
                if self.metrics_store and self.settings.DAILY_BUDGET_USD is not None:
                    self.metrics_store.release_daily_budget(tenant_id, request_id)
                continue
            if result is None:
                if self.metrics_store and self.settings.DAILY_BUDGET_USD is not None:
                    self.metrics_store.release_daily_budget(tenant_id, request_id)
                return None

            latency_ms = (time.perf_counter() - started) * 1000
            estimated_cost = self._cost_from_reported_usage(spec, result)
            final_tier = spec.tier
            fallback_applied = (
                decision.fallback_applied
                or candidate_index > 0
                or final_tier != decision.original_tier
            )
            route_reason = "fallback_applied" if fallback_applied else decision.reason
            routed_result = replace(
                result,
                model_name=result.model_name or spec.model,
                provider_name=result.provider_name or spec.provider,
                route="strong" if final_tier == "premium" else "cheap",
                escalated=final_tier == "premium",
                cost_usd=estimated_cost,
                selected_tier=final_tier,
                routing_reason=route_reason,
                original_tier=decision.original_tier,
                final_tier=final_tier,
                fallback_applied=fallback_applied,
                latency_ms=latency_ms,
                routing_latency_ms=routing_latency_ms,
                estimated_cost_usd=estimated_cost,
                cost_status="estimated" if estimated_cost is not None else "unknown",
                cost_estimation_source=(
                    "configured_model_pricing" if estimated_cost is not None else None
                ),
                request_id=request_id,
            )
            self._event(
                tenant_id,
                request_id,
                "token_usage",
                spec,
                "provider_usage" if result.input_tokens is not None else "usage_unknown",
                latency_ms=latency_ms,
                input_tokens=result.input_tokens,
                output_tokens=result.output_tokens,
            )
            self._event(
                tenant_id,
                request_id,
                "cost_estimate",
                spec,
                routed_result.cost_status,
                estimated_cost_usd=estimated_cost,
                cost_status=routed_result.cost_status,
            )
            self._event(
                tenant_id,
                request_id,
                "generation_completed",
                spec,
                route_reason,
                latency_ms=latency_ms,
            )
            return routed_result

        if self.metrics_store and self.settings.DAILY_BUDGET_USD is not None:
            self.metrics_store.release_daily_budget(tenant_id, request_id)
        if last_error is not None:
            raise last_error
        if self.settings.PER_REQUEST_BUDGET_USD or self.settings.DAILY_BUDGET_USD:
            raise ProviderBudgetExceededError("No available model fits the configured cost budget.")
        raise ProviderError("No configured model provider is available.")

    def select_route(
        self,
        query: str,
        retrieved_chunks: Sequence[RetrievedChunk],
        *,
        retrieval_confidence: float | None = None,
        task_type: str = "rag",
        tenant_id: str = "tenant-default",
        request_id: str = "untracked",
    ) -> RouteDecision:
        confidence, context_quality = self._retrieval_quality(
            retrieved_chunks, retrieval_confidence
        )
        complexity = self.complexity(query, retrieved_chunks, context_quality)
        intended_tier, reason = self._intended_tier(
            query,
            task_type,
            confidence,
            context_quality,
            complexity=complexity,
            keyword_support=self._keyword_support(retrieved_chunks),
        )
        max_tier = self.settings.MAX_MODEL_TIER
        if _TIER_LEVEL[intended_tier] > _TIER_LEVEL[max_tier]:
            intended_tier = max_tier
            reason = "max_tier_enforced"
        original_tier = intended_tier
        budget_constrained = False
        for tier in reversed(_TIER_ORDER[: _TIER_LEVEL[intended_tier] + 1]):
            spec = self._tier_spec(tier)
            if not self._tier_enabled(tier):
                continue
            if not self._provider_available(spec.provider):
                self._event(
                    tenant_id,
                    request_id,
                    "provider_unavailable",
                    spec,
                    "provider_unavailable",
                )
                continue
            estimate, estimated_input_tokens = self._estimate_cost(spec, query, retrieved_chunks)
            if not self._within_request_budget(estimate):
                budget_constrained = True
                self._event(
                    tenant_id,
                    request_id,
                    "budget_rejected",
                    spec,
                    "cost_limit_exceeded",
                    estimated_cost_usd=estimate,
                )
                continue
            if self.settings.DAILY_BUDGET_USD is not None:
                if estimate is None:
                    budget_constrained = True
                    self._event(
                        tenant_id,
                        request_id,
                        "budget_rejected",
                        spec,
                        "cost_limit_exceeded",
                    )
                    continue
                if self.metrics_store is None:
                    raise ProviderBudgetExceededError(
                        "Daily budget is configured but persistent budget tracking is unavailable."
                    )
                if not self.metrics_store.reserve_daily_budget(
                    tenant_id,
                    request_id,
                    estimate,
                    self.settings.DAILY_BUDGET_USD,
                ):
                    budget_constrained = True
                    self._event(
                        tenant_id,
                        request_id,
                        "budget_rejected",
                        spec,
                        "cost_limit_exceeded",
                        estimated_cost_usd=estimate,
                    )
                    continue
            if tier != intended_tier:
                if budget_constrained:
                    reason = "cost_limit_exceeded"
                elif intended_tier == "premium":
                    reason = "premium_unavailable"
                else:
                    reason = "fallback_applied"
            return RouteDecision(
                tier=tier,
                provider=spec.provider,
                model=spec.model,
                reason=reason,
                original_tier=original_tier,
                fallback_applied=tier != original_tier,
                estimated_cost_usd=estimate,
                estimated_input_tokens=estimated_input_tokens,
                signals=complexity.signals,
            )
        if (
            self.settings.ROUTING_FALLBACK_ENABLED
            and self.settings.FALLBACK_PROVIDER
            and self.settings.FALLBACK_PROVIDER
            not in {self._tier_spec(tier).provider for tier in _TIER_ORDER}
            and self._provider_available(self.settings.FALLBACK_PROVIDER)
        ):
            fallback_spec = ModelSpec(
                tier=intended_tier,
                provider=self.settings.FALLBACK_PROVIDER,
                model=self.settings.FALLBACK_MODEL_NAME or self._tier_spec(intended_tier).model,
            )
            estimate, estimated_input_tokens = self._estimate_cost(
                fallback_spec, query, retrieved_chunks
            )
            budget_allowed = self._within_request_budget(estimate)
            if self.settings.DAILY_BUDGET_USD is not None:
                budget_allowed = (
                    budget_allowed
                    and estimate is not None
                    and self.metrics_store is not None
                    and self.metrics_store.reserve_daily_budget(
                        tenant_id,
                        request_id,
                        estimate,
                        self.settings.DAILY_BUDGET_USD,
                    )
                )
            if budget_allowed:
                return RouteDecision(
                    tier=intended_tier,
                    provider=fallback_spec.provider,
                    model=fallback_spec.model,
                    reason="fallback_applied",
                    original_tier=original_tier,
                    fallback_applied=True,
                    estimated_cost_usd=estimate,
                    estimated_input_tokens=estimated_input_tokens,
                )
            budget_constrained = True
            self._event(
                tenant_id,
                request_id,
                "budget_rejected",
                fallback_spec,
                "cost_limit_exceeded",
                estimated_cost_usd=estimate,
            )
        if budget_constrained:
            raise ProviderBudgetExceededError("No available model fits the configured cost budget.")
        raise ProviderError("No configured model provider is available.")

    def complexity(
        self,
        query: str,
        retrieved_chunks: Sequence[RetrievedChunk] = (),
        context_quality: float | None = None,
    ) -> ComplexityScore:
        return score_query(
            query,
            long_query_words=self.settings.ROUTING_COMPLEX_QUERY_MIN_WORDS,
            context_quality=context_quality,
            min_context_quality=self.settings.ROUTING_MIN_CONTEXT_QUALITY,
            distinct_documents=len({item.chunk.document_id for item in retrieved_chunks[:5]}),
        )

    def evidence_level(
        self,
        retrieved_chunks: Sequence[RetrievedChunk],
        retrieval_confidence: float | None = None,
    ) -> str:
        """"sufficient", "weak" or "insufficient". A keyword (BM25) match counts as evidence."""
        if not self.settings.ROUTING_ENABLED or self._keyword_support(retrieved_chunks):
            return "sufficient"
        confidence, _quality = self._retrieval_quality(retrieved_chunks, retrieval_confidence)
        if confidence < self.settings.ROUTING_INSUFFICIENT_EVIDENCE_CONFIDENCE or (
            confidence < self.settings.ROUTING_LOW_RETRIEVAL_CONFIDENCE
            and self.settings.ROUTING_WEAK_EVIDENCE_ACTION == "insufficient_evidence"
        ):
            return "insufficient"
        if confidence < self.settings.ROUTING_LOW_RETRIEVAL_CONFIDENCE:
            return "weak"
        return "sufficient"

    @staticmethod
    def _keyword_support(chunks: Sequence[RetrievedChunk]) -> bool:
        return any((item.keyword_score or 0.0) > 0 for item in chunks[:3])

    def _intended_tier(
        self,
        query: str,
        task_type: str,
        retrieval_confidence: float,
        context_quality: float,
        *,
        complexity: ComplexityScore | None = None,
        keyword_support: bool = False,
    ) -> tuple[str, str]:
        if not self.settings.ROUTING_ENABLED:
            return "standard", "routing_disabled"
        complexity = complexity or self.complexity(query, (), context_quality)
        if (
            retrieval_confidence < self.settings.ROUTING_LOW_RETRIEVAL_CONFIDENCE
            and not keyword_support
        ):
            action = self.settings.ROUTING_WEAK_EVIDENCE_ACTION
            # "insufficient_evidence" is handled before routing; a direct caller still gets a tier.
            return _TIER_FOR_ACTION.get(action, "premium"), "low_retrieval_confidence"
        if (
            task_type in {"reasoning", "compare"}
            or complexity.points >= self.settings.ROUTING_PREMIUM_SCORE
        ):
            return "premium", "complex_reasoning"
        simple_intent = task_type == "lookup" or complexity.simple_intent
        if (
            simple_intent
            and complexity.points <= 0
            and (self.settings.PREFER_LOW_COST_ROUTING or self.settings.PREFER_LOW_LATENCY_ROUTING)
            and complexity.word_count <= self.settings.ROUTING_SIMPLE_QUERY_MAX_WORDS
            and context_quality >= self.settings.ROUTING_MIN_CONTEXT_QUALITY
        ):
            reason = (
                "simple_query" if self.settings.PREFER_LOW_COST_ROUTING else "latency_preference"
            )
            return "economy", reason
        return "standard", "normal_complexity"

    def _retrieval_quality(
        self,
        chunks: Sequence[RetrievedChunk],
        retrieval_confidence: float | None,
    ) -> tuple[float, float]:
        scores: list[float] = []
        for chunk in chunks[:3]:
            score = chunk.dense_score if chunk.dense_score is not None else chunk.score
            if math.isfinite(score):
                scores.append(max(0.0, min(1.0, float(score))))
        quality = sum(scores) / len(scores) if scores else 0.0
        confidence = (
            max(0.0, min(1.0, retrieval_confidence))
            if retrieval_confidence is not None and math.isfinite(retrieval_confidence)
            else quality
        )
        return confidence, quality

    def _tier_spec(self, tier: str) -> ModelSpec:
        if tier == "economy":
            provider = self.settings.ECONOMY_PROVIDER or self.settings.LLM_PROVIDER
            model = self.settings.ECONOMY_MODEL_NAME or self.settings.CHEAP_MODEL_NAME
        elif tier == "standard":
            provider = self.settings.STANDARD_PROVIDER or self.settings.LLM_PROVIDER
            model = self.settings.STANDARD_MODEL_NAME or self.settings.CHEAP_MODEL_NAME
        else:
            provider = self.settings.PREMIUM_PROVIDER or self.settings.LLM_PROVIDER
            model = self.settings.PREMIUM_MODEL_NAME or self.settings.STRONG_MODEL_NAME
        return ModelSpec(tier=tier, provider=provider, model=model)

    def _tier_enabled(self, tier: str) -> bool:
        return {
            "economy": self.settings.ROUTING_ECONOMY_ENABLED,
            "standard": self.settings.ROUTING_STANDARD_ENABLED,
            "premium": self.settings.ROUTING_PREMIUM_ENABLED,
        }[tier]

    def _provider_available(self, provider: str) -> bool:
        client = self.providers.get(provider)
        return client is not None and client.is_available()

    def _fallback_candidates(self, decision: RouteDecision) -> list[ModelSpec]:
        candidates = [ModelSpec(decision.tier, decision.provider, decision.model)]
        if (
            self.settings.ROUTING_FALLBACK_ENABLED
            and self.settings.FALLBACK_PROVIDER
            and self.settings.FALLBACK_PROVIDER != decision.provider
        ):
            fallback_model = self.settings.FALLBACK_MODEL_NAME or decision.model
            candidates.append(
                ModelSpec(decision.tier, self.settings.FALLBACK_PROVIDER, fallback_model)
            )
        for tier in reversed(_TIER_ORDER[: _TIER_LEVEL[decision.tier]]):
            if self._tier_enabled(tier):
                candidates.append(self._tier_spec(tier))
        return candidates

    def _prices(self, spec: ModelSpec) -> tuple[float, float] | None:
        configured = self.settings.MODEL_PRICING_USD_PER_1M.get(f"{spec.provider}:{spec.model}")
        if configured is not None:
            return configured["input"], configured["output"]
        if spec.provider == self.settings.LLM_PROVIDER and spec.provider != "mock":
            if spec.model == self.settings.CHEAP_MODEL_NAME:
                input_price = self.settings.CHEAP_MODEL_INPUT_PRICE_PER_1M
                output_price = self.settings.CHEAP_MODEL_OUTPUT_PRICE_PER_1M
                return (
                    (input_price, output_price)
                    if input_price is not None and output_price is not None
                    else None
                )
            if spec.model == self.settings.STRONG_MODEL_NAME:
                input_price = self.settings.STRONG_MODEL_INPUT_PRICE_PER_1M
                output_price = self.settings.STRONG_MODEL_OUTPUT_PRICE_PER_1M
                return (
                    (input_price, output_price)
                    if input_price is not None and output_price is not None
                    else None
                )
        return None

    def _estimate_cost(
        self,
        spec: ModelSpec,
        query: str,
        chunks: Sequence[RetrievedChunk],
        conversation_context: Sequence[dict[str, str]] = (),
    ) -> tuple[float | None, int]:
        prices = self._prices(spec)
        context_chars = sum(len(turn.get("content", "")) for turn in conversation_context)
        estimated_input_tokens = max(
            1,
            math.ceil(
                (len(query) + context_chars + sum(len(item.chunk.text) for item in chunks)) / 4
            ),
        )
        if prices is None:
            return None, estimated_input_tokens
        estimated_cost = (
            estimated_input_tokens * prices[0]
            + self.settings.ROUTING_ESTIMATED_OUTPUT_TOKENS * prices[1]
        ) / 1_000_000
        return estimated_cost, estimated_input_tokens

    def _cost_from_reported_usage(
        self,
        spec: ModelSpec,
        result: AnswerResult,
    ) -> float | None:
        prices = self._prices(spec)
        if prices is None or result.input_tokens is None or result.output_tokens is None:
            return None
        return (result.input_tokens * prices[0] + result.output_tokens * prices[1]) / 1_000_000

    def _within_request_budget(self, estimated_cost: float | None) -> bool:
        if self.settings.PER_REQUEST_BUDGET_USD is None:
            return True
        return estimated_cost is not None and estimated_cost <= self.settings.PER_REQUEST_BUDGET_USD

    def _reserve_daily_budget(
        self,
        tenant_id: str,
        request_id: str,
        estimated_cost: float | None,
    ) -> bool:
        limit = self.settings.DAILY_BUDGET_USD
        if limit is None:
            return True
        if estimated_cost is None or self.metrics_store is None:
            return False
        return self.metrics_store.reserve_daily_budget(tenant_id, request_id, estimated_cost, limit)

    def _event(
        self,
        tenant_id: str,
        request_id: str,
        event_type: str,
        spec: ModelSpec | RouteDecision,
        reason: str,
        *,
        latency_ms: float | None = None,
        input_tokens: int | None = None,
        output_tokens: int | None = None,
        estimated_cost_usd: float | None = None,
        cost_status: str = "unknown",
    ) -> None:
        logger.info(
            "Model routing event=%s request_id=%s provider=%s model=%s tier=%s reason=%s",
            event_type,
            request_id,
            spec.provider,
            spec.model,
            spec.tier,
            reason,
        )
        if self.metrics_store is not None:
            self.metrics_store.record_model_event(
                tenant_id,
                request_id,
                event_type,
                spec.provider,
                spec.model,
                spec.tier,
                reason,
                latency_ms=latency_ms,
                input_tokens=input_tokens,
                output_tokens=output_tokens,
                estimated_cost_usd=estimated_cost_usd,
                cost_status=cost_status,
            )
