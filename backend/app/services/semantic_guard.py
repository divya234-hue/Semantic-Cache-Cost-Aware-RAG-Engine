"""Reject semantic-cache hits whose questions look alike but ask for different facts.

Sentence embeddings place "revenue in 2023" and "revenue in 2024" very close together, so a
similarity threshold alone can return the wrong year's answer. Before a semantic hit is used,
the cached question and the new one are compared on features that change the answer while
barely moving the embedding: numbers, identifiers such as v2 or SEV1, dates and periods,
negation, and mutually exclusive qualifiers such as enable/disable or monthly/annual. The check
is deterministic and errs towards a cache miss, which costs a model call instead of returning a
wrong answer.
"""

import re
import unicodedata
from dataclasses import dataclass, field

_NUMBER = re.compile(r"(?<![\w.])[-+]?\d[\d,]*(?:\.\d+)?(?:st|nd|rd|th)?%?")
_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
# Letter+digit tokens name a specific thing: v2, sev1, gpt4, iso27001.
_IDENTIFIER = re.compile(r"^(?=[a-z]*\d)(?=\d*[a-z])[a-z\d]+$")
_ORDINAL = re.compile(r"^\d+(?:st|nd|rd|th)$")
_VERSION_WORD = re.compile(r"\bversion\s+(\d+)\b")

_NUMBER_WORDS = {
    "zero": "0",
    "one": "1",
    "two": "2",
    "three": "3",
    "four": "4",
    "five": "5",
    "six": "6",
    "seven": "7",
    "eight": "8",
    "nine": "9",
    "ten": "10",
    "eleven": "11",
    "twelve": "12",
    "twenty": "20",
    "thirty": "30",
    "fifty": "50",
    "hundred": "100",
    "thousand": "1000",
    "million": "1000000",
    "billion": "1000000000",
}

_MONTHS = {
    "january": "m01",
    "jan": "m01",
    "february": "m02",
    "feb": "m02",
    "march": "m03",
    "mar": "m03",
    "april": "m04",
    "apr": "m04",
    # "may" is left out: it is far more often a verb than a month.
    "june": "m06",
    "jun": "m06",
    "july": "m07",
    "jul": "m07",
    "august": "m08",
    "aug": "m08",
    "september": "m09",
    "sep": "m09",
    "sept": "m09",
    "october": "m10",
    "oct": "m10",
    "november": "m11",
    "nov": "m11",
    "december": "m12",
    "dec": "m12",
    "monday": "d1",
    "tuesday": "d2",
    "wednesday": "d3",
    "thursday": "d4",
    "friday": "d5",
    "saturday": "d6",
    "sunday": "d7",
}
_PERIOD_TOKEN = re.compile(r"^(?:q[1-4]|h[12]|fy\d{2,4}|cy\d{2,4})$")
_RELATIVE_TIME = re.compile(
    r"\b(today|tonight|yesterday|tomorrow|"
    r"(?:this|last|next|previous|past|coming|current|upcoming)\s+"
    r"(?:week|month|quarter|year|fiscal year|season|sprint|release))\b"
)
_RELATIVE_SYNONYMS = {
    "current": "this",
    "previous": "last",
    "past": "last",
    "coming": "next",
    "upcoming": "next",
}

_NEGATIONS = {
    "not",
    "no",
    "never",
    "none",
    "nobody",
    "nothing",
    "neither",
    "nor",
    "without",
    "cannot",
    "except",
    "excluding",
    "unless",
}

# Each group lists mutually exclusive concepts; each concept lists the words that express it.
_EXCLUSIVE_GROUPS: tuple[tuple[frozenset[str], ...], ...] = tuple(
    tuple(frozenset(words.split()) for words in group)
    for group in (
        ("enable enabled enables enabling activate activated turnon", "disable disabled disables disabling deactivate deactivated turnoff"),
        ("daily perday", "weekly perweek", "monthly permonth", "quarterly", "annual annually yearly peryear"),
        ("before prior earlier", "after later following"),
        ("increase increased increases rise rose grow grew growth gain higher", "decrease decreased decreases fall fell drop dropped decline declined lower reduce reduced"),
        ("maximum max most highest largest biggest upper", "minimum min least lowest smallest fewest lowerbound"),
        ("first earliest oldest initial", "last latest newest final mostrecent"),
        ("allow allowed allows permit permitted", "deny denied denies block blocked forbid forbidden prohibit prohibited"),
        ("add added adding create created insert", "remove removed removing delete deleted droptable"),
        ("start starts started begin begins beginning open opening", "end ends ended stop stops stopped close closing finish"),
        ("buy buying bought purchase purchased", "sell selling sold"),
        ("import imports imported inbound incoming", "export exports exported outbound outgoing"),
        ("upload uploads uploaded", "download downloads downloaded"),
        ("input inputs", "output outputs"),
        ("gross", "net"),
        ("internal internally", "external externally"),
        ("public", "private"),
        ("employee employees staff", "contractor contractors vendor vendors"),
        ("success successful succeeded pass passed", "failure failed fail fails"),
        ("above exceed exceeds exceeding", "below beneath"),
        ("include includes included including", "exclude excludes excluded"),
        ("required mandatory", "optional"),
        ("synchronous sync", "asynchronous async"),
        ("ascending", "descending"),
        ("encrypt encrypted encryption", "decrypt decrypted decryption"),
        ("north northern", "south southern", "east eastern", "west western"),
        ("primary", "secondary"),
        ("domestic", "international"),
        # Departments and teams: "the finance team" and "the legal team" have different answers.
        (
            "finance financial accounting", "legal", "sales", "marketing", "support",
            "hr humanresources people", "design", "security", "engineering", "operations ops",
            "product", "research", "recruiting recruitment recruiters", "procurement purchasing",
            "analytics", "infrastructure", "platform", "data",
        ),
    )
)
# Joined without separators so the word pattern keeps them as one token.
_MULTIWORD = {
    "turn on": "turnon",
    "turn off": "turnoff",
    "per day": "perday",
    "per week": "perweek",
    "per month": "permonth",
    "per year": "peryear",
    "most recent": "mostrecent",
    "lower bound": "lowerbound",
    "human resources": "humanresources",
}
# Words of the incoming question as typed, to see which ones are capitalized.
_RAW_WORD = re.compile(r"[^\W_]+(?:['’][^\W_]+)?", re.UNICODE)
_MAX_SUBSTITUTION_WORDS = 3
# English capitalizes these everywhere, so a capital says nothing about a name.
_ALWAYS_CAPITALIZED = {"i", "i'm", "i've", "i'd", "i'll"}


def normalize_query(query: str) -> str:
    """The form stored with a cache entry and compared by the guard."""
    return " ".join(unicodedata.normalize("NFKC", query).casefold().split())


@dataclass(frozen=True)
class QueryFeatures:
    numbers: frozenset[str]
    identifiers: frozenset[str]
    times: frozenset[str]
    negated: bool
    exclusive: tuple[frozenset[int], ...]


@dataclass(frozen=True)
class GuardDecision:
    compatible: bool
    reasons: tuple[str, ...] = ()


@dataclass
class SemanticCacheLookup:
    """The outcome of a guarded semantic lookup."""

    response: dict | None = None
    similarity: float | None = None
    guard_rejections: int = 0
    missing_query_entries: int = 0
    rejection_reasons: list[str] = field(default_factory=list)


def _canonical_number(raw: str) -> str:
    value = raw.replace(",", "").rstrip("%")
    value = re.sub(r"(?:st|nd|rd|th)$", "", value)
    if "." in value:
        value = value.rstrip("0").rstrip(".") or "0"
    value = value.lstrip("+")
    return value + ("%" if raw.endswith("%") else "")


def query_features(query: str) -> QueryFeatures:
    text = normalize_query(query).replace("n't", " not").replace("’", "'")
    for phrase, token in _MULTIWORD.items():
        text = text.replace(phrase, token)
    text = _VERSION_WORD.sub(r"v\1", text)
    words = _WORD.findall(text)
    identifiers = {
        word
        for word in words
        if _IDENTIFIER.match(word) and not _PERIOD_TOKEN.match(word) and not _ORDINAL.match(word)
    }
    numbers = {_canonical_number(match) for match in _NUMBER.findall(text)}
    numbers.update(_NUMBER_WORDS[word] for word in words if word in _NUMBER_WORDS)
    times = {_MONTHS[word] for word in words if word in _MONTHS}
    times.update(word for word in words if _PERIOD_TOKEN.match(word))
    for match in _RELATIVE_TIME.findall(text):
        parts = match.split()
        parts[0] = _RELATIVE_SYNONYMS.get(parts[0], parts[0])
        times.add(" ".join(parts))
    # "last quarter" is a date, already compared above; it must not count as "last vs first".
    word_set = set(_WORD.findall(_RELATIVE_TIME.sub(" ", text)))
    exclusive = tuple(
        frozenset(index for index, concept in enumerate(group) if concept & word_set)
        for group in _EXCLUSIVE_GROUPS
    )
    return QueryFeatures(
        numbers=frozenset(numbers),
        identifiers=frozenset(identifiers),
        times=frozenset(times),
        negated=bool(word_set & _NEGATIONS),
        exclusive=exclusive,
    )


def _strip_possessive(word: str) -> str:
    return re.sub(r"['’]s$", "", word)


def entity_substitution(cached_query: str, incoming_query: str) -> bool:
    """The questions are identical except for one short span that names something else.

    The incoming question is checked as typed: a capitalized word in the changed span that is
    not the first word ("Berlin" -> "Madrid", "the Team plan" -> "the Business plan") marks a
    name, place or product. The cached side is compared case-insensitively, because the cache
    stores its question normalized. Synonym swaps ("main" / "biggest") are lower case and pass.
    """
    cached = [_strip_possessive(word) for word in _WORD.findall(normalize_query(cached_query))]
    raw = [_strip_possessive(word) for word in _RAW_WORD.findall(unicodedata.normalize("NFKC", incoming_query))]
    incoming = [word.casefold() for word in raw]
    if cached == incoming:
        return False
    start = 0
    while start < min(len(cached), len(incoming)) and cached[start] == incoming[start]:
        start += 1
    end = 0
    while (
        end < min(len(cached), len(incoming)) - start
        and cached[len(cached) - 1 - end] == incoming[len(incoming) - 1 - end]
    ):
        end += 1
    cached_span = cached[start : len(cached) - end]
    incoming_span = raw[start : len(raw) - end]
    if not (1 <= len(cached_span) <= _MAX_SUBSTITUTION_WORDS):
        return False
    if not (1 <= len(incoming_span) <= _MAX_SUBSTITUTION_WORDS):
        return False
    return any(
        word[:1].isupper() and (start + offset) > 0 and word.casefold() not in _ALWAYS_CAPITALIZED
        for offset, word in enumerate(incoming_span)
    )


def compare_queries(cached_query: str, incoming_query: str) -> GuardDecision:
    """Whether a cached answer for `cached_query` may answer `incoming_query`."""
    cached = query_features(cached_query)
    incoming = query_features(incoming_query)
    reasons = []
    if cached.numbers != incoming.numbers:
        reasons.append("numbers_differ")
    if cached.identifiers != incoming.identifiers:
        reasons.append("identifiers_differ")
    if cached.times != incoming.times:
        reasons.append("dates_differ")
    if cached.negated != incoming.negated:
        reasons.append("negation_differs")
    # Only a clash counts: both questions name a concept from the same group, and they differ.
    # A qualifier on one side only ("the biggest risk" vs "the main risk") is not an opposite.
    if any(
        left and right and left != right
        for left, right in zip(cached.exclusive, incoming.exclusive, strict=True)
    ):
        reasons.append("opposite_qualifiers")
    if entity_substitution(cached_query, incoming_query):
        reasons.append("entity_differs")
    return GuardDecision(compatible=not reasons, reasons=tuple(reasons))
