"""Deterministic, explainable query-complexity scoring for model routing.

Each signal adds points and names itself, so a routing decision can always be explained as
"premium because: comparison(+4), multiple_questions(+2)". Words only count where they act as
an instruction or a question structure: "What is the design budget?" does not score as a design
task, and "What does the reason code column mean?" does not score as reasoning.
"""

import re
from collections.abc import Sequence
from dataclasses import dataclass

from backend.app.services.semantic_guard import query_features

_LEAD = r"(?:please\s+|kindly\s+|can you\s+|could you\s+|would you\s+|help me\s+|i need you to\s+)?"
# Instructions that, by themselves, ask for judgement or multi-step reasoning.
_STRONG_TASK = re.compile(
    rf"^{_LEAD}(?:compare|contrast|evaluate|assess|analy[sz]e|justify|derive|recommend|propose|"
    r"design|plan|critique|prioriti[sz]e|diagnose|investigate|weigh up|weigh)\b"
)
# Instructions that ask for an explanation or summary of what the documents say.
_MODERATE_TASK = re.compile(
    rf"^{_LEAD}(?:explain|describe|summari[sz]e|outline|discuss|elaborate|list|walk me through|"
    r"give (?:me )?(?:an overview|a summary|an explanation))\b"
)
_CAUSAL_WHY = re.compile(r"(?:^|[,;]\s*|\band\s+)why\b")
_PRESCRIPTIVE = re.compile(
    r"\b(?:what|how)\s+(?:should|could|would|can|might)\s+(?:we|i|you|they|the\s+\w+)\b"
    r"|\bshould\s+(?:we|i)\b|\bwhat\s+changes?\b"
)
_MECHANISM = re.compile(r"^how\s+(?:does|do|is|are|did|can)\b")
_PROCEDURE = re.compile(r"\b(?:steps?|procedure|process|how to)\b")
_FOLLOW_ON_QUESTION = re.compile(
    r"(?:,\s*|\s)and\s+(?:(?:after|before|within|for|in|from|by|at|on|to|under)\s+)?"
    r"(?:what|why|how|which|who|when|where|whether|is|are|should|can|could)\b"
)
# Arithmetic over two facts: "how much higher", "by how much", "how many more ... than".
_QUANTITY_COMPARISON = re.compile(
    r"\bhow (?:much|many) (?:higher|lower|more|less|fewer|bigger|smaller|greater|longer|"
    r"shorter|cheaper)\b|\bby how (?:much|many)\b"
)
_CHANGE_ACROSS = re.compile(r"\b(?:change[ds]?|differ(?:ence)?|grow|grew|fall|fell)\b.*\b(?:from|between)\b")
_COMPARISON = re.compile(
    r"\b(?:vs\.?|versus|compared (?:to|with)|differences? between|differ|differs|"
    r"better than|worse than|pros and cons|trade[- ]?offs?)\b"
    r"|\bwhich\b.*\b(?:best|better|most|least)\b"
)
_MULTIPLE_ITEMS = re.compile(r"\b(?:both|each of|all of|the (?:two|three|four|five|several))\b")
_CONSTRAINTS = re.compile(
    r"\b(?:given|considering|taking into account|constraints?|limited|without increasing)\b"
)
_SIMPLE_INTENT = re.compile(
    r"^(?:who|when|where|which)\b|^what\s+(?:is|are|was|were|does|do|did)\b"
    r"|^how\s+(?:many|much|long|often|old|big)\b|^define\b"
)
_WORD = re.compile(r"\b[\w'-]+\b")


@dataclass(frozen=True)
class ComplexityScore:
    points: int
    signals: tuple[str, ...]
    word_count: int
    simple_intent: bool

    def explain(self) -> str:
        return ", ".join(self.signals) if self.signals else "no complexity signals"


def _named_items(query: str) -> frozenset[str]:
    """Distinct years and identifiers (2023, v3, SEV2) the query names."""
    features = query_features(query)
    years = {number for number in features.numbers if re.fullmatch(r"(?:19|20)\d{2}", number)}
    return frozenset(years | features.identifiers)


def _sentences(text: str) -> list[str]:
    return [part.strip() for part in re.split(r"(?<=[.?!])\s+", text) if part.strip()]


def score_query(
    query: str,
    *,
    long_query_words: int = 32,
    context_quality: float | None = None,
    min_context_quality: float = 0.6,
    distinct_documents: int = 0,
) -> ComplexityScore:
    text = " ".join(query.casefold().split())
    words = _WORD.findall(text)
    signals: list[tuple[str, int]] = []

    def add(name: str, points: int) -> None:
        signals.append((name, points))

    sentences = _sentences(text)
    if any(_STRONG_TASK.match(sentence) for sentence in sentences):
        add("reasoning_instruction", 4)
    elif any(_MODERATE_TASK.match(sentence) for sentence in sentences):
        add("explanation_instruction", 1)
    if _COMPARISON.search(text):
        add("comparison", 4)
    elif _QUANTITY_COMPARISON.search(text) or (
        _CHANGE_ACROSS.search(text) and len(_named_items(query)) >= 2
    ):
        add("quantity_comparison", 4)
    if _CAUSAL_WHY.search(text):
        add("causal_why", 2)
    if _PRESCRIPTIVE.search(text):
        add("asks_for_recommendation", 2)
    if text.count("?") >= 2 or _FOLLOW_ON_QUESTION.search(text):
        add("multiple_questions", 2)
    if _MULTIPLE_ITEMS.search(text):
        add("multiple_items", 2)
    if _CONSTRAINTS.search(text):
        add("constraints", 2)
    if _MECHANISM.match(text):
        add("mechanism_question", 1)
    if _PROCEDURE.search(text):
        add("procedure", 1)
    if len(words) >= long_query_words:
        add("long_query", 2)
    elif len(words) >= 18:
        add("longer_query", 1)
    if context_quality is not None and context_quality < min_context_quality:
        add("weak_context", 1)
    if distinct_documents >= 3:
        add("multi_document_context", 1)
    return ComplexityScore(
        points=sum(points for _name, points in signals),
        signals=tuple(f"{name}(+{points})" for name, points in signals),
        word_count=len(words),
        simple_intent=bool(_SIMPLE_INTENT.match(text)),
    )


def distinct_document_count(document_ids: Sequence[str]) -> int:
    return len(set(document_ids))
