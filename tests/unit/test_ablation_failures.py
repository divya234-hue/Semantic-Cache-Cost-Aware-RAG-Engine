from backend.app.services.ablation_failures import analyze, classify


def _row(position, *, category="factual", answerable=True, correct=False, refused=False, cache_hit=False):
    return {"position": position, "case_id": f"c{position}", "category": category,
            "answerable": answerable, "correct": correct, "refused": refused,
            "cache_hit": cache_hit, "status": "supported", "tier": None if cache_hit else "standard",
            "routing_reason": "normal_complexity"}  # fmt: skip


def test_classes_follow_the_dataset_labels() -> None:
    good_baseline = _row(0, correct=True)
    assert classify(_row(0, category="multi_document"), good_baseline) == "routing_error"
    assert classify(_row(0), good_baseline) == "weak_model_error"
    assert classify(_row(0, cache_hit=True), good_baseline) == "cache_replay"
    assert classify(_row(0), _row(0, correct=False)) == "shared_failure"


def test_an_unanswerable_question_fails_when_it_is_not_refused() -> None:
    report = {
        "records": {
            "A": [_row(0, answerable=False, refused=True), _row(1, correct=True)],
            "D": [_row(0, answerable=False, refused=False), _row(1, correct=True)],
        }
    }
    analysis = analyze(report, "D", "A")
    assert [item["case_id"] for item in analysis["failures"]] == ["c0"]
    assert analysis["failures"][0]["kind"] == "did not refuse"
    assert analysis["counts"]["weak_model_error"] == 1
