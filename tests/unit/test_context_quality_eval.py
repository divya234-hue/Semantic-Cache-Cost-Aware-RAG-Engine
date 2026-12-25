import json
from pathlib import Path

from backend.app.services.context_quality_eval import SPLITS, summarize


def _row(quality, answerable=True, top="a", simple=True, signals=()):
    return {"case_id": "x", "category": "factual", "answerable": answerable, "relevant": ["a"],
            "quality": quality, "tier": "standard", "reason": "r", "points": len(signals),
            "signals": list(signals), "simple_intent": simple, "words": 6,
            "top_document": top}  # fmt: skip


def test_summary_counts_admitted_questions_and_correct_top_documents() -> None:
    rows = [_row(0.2), _row(0.4, top="b"), _row(0.5, answerable=False), _row(None)]
    summary = summarize(rows)
    assert summary["routed"] == 3 and summary["not_routed"] == 1
    at_030 = next(row for row in summary["sweep"] if row["threshold"] == 0.30)
    assert at_030["admitted"] == 2
    assert (at_030["top1_correct"], at_030["labelled"]) == (0, 1)
    assert at_030["unanswerable"] == 1


def test_signal_counts_explain_what_blocks_economy() -> None:
    summary = summarize([_row(0.3, signals=("weak_context(+1)", "multi_document_context(+1)"))])
    assert summary["simple_question_signals"] == {"weak_context": 1, "multi_document_context": 1}


def test_the_split_file_keeps_dev_and_holdout_apart() -> None:
    splits = json.loads(Path(SPLITS).read_text(encoding="utf-8"))
    assert splits["dev"] and splits["holdout"]
    assert not set(splits["dev"]) & set(splits["holdout"])
