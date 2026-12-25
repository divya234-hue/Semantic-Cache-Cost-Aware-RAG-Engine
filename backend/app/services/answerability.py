"""A cheap, deterministic answerability check that runs before any model call.

A question that names a specific year or identifier ("in 2022", "API v4", "a SEV2 page")
can only be answered from context that mentions it. If none of the retrieved chunks does,
the documents describe a different year or version, and a model, especially a small one,
tends to answer from the nearest one anyway. Refusing here is both safer and free.

Plain numbers are not required ("Is the limit 200 dollars?" can be answered "no, 180"),
nor are quarters or relative dates, which documents often spell differently.
"""

import re
from collections.abc import Iterable

from backend.app.services.semantic_guard import query_features

_YEAR = re.compile(r"^(?:19|20)\d{2}$")
_FISCAL_YEAR = re.compile(r"^(?:fy|cy)(\d{2}|\d{4})$")


def _year_of(token: str) -> str | None:
    match = _FISCAL_YEAR.match(token)
    if not match:
        return None
    digits = match.group(1)
    return digits if len(digits) == 4 else f"20{digits}"


def required_terms(question: str) -> frozenset[str]:
    """Years and identifiers the question names; each must appear in the evidence."""
    features = query_features(question)
    terms = {number for number in features.numbers if _YEAR.match(number)}
    terms.update(features.identifiers)
    terms.update(year for token in features.times if (year := _year_of(token)))
    return frozenset(terms)


def evidence_terms(texts: Iterable[str]) -> frozenset[str]:
    terms: set[str] = set()
    for text in texts:
        features = query_features(text)
        terms.update(features.numbers)
        terms.update(features.identifiers)
        terms.update(year for token in features.times if (year := _year_of(token)))
    return frozenset(terms)


def missing_terms(question: str, evidence_texts: Iterable[str]) -> tuple[str, ...]:
    """The question's required terms that no evidence text mentions (empty when answerable)."""
    required = required_terms(question)
    if not required:
        return ()
    return tuple(sorted(required - evidence_terms(evidence_texts)))
