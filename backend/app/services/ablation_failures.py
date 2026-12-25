"""List the requests a cheaper mode got wrong and say why, from a saved ablation report.

Usage: python -m backend.app.services.ablation_failures evaluation/reports/<report>.json
       [--mode D_cache_routing] [--baseline A_premium_only]

Each failure of `--mode` is compared with the same request in `--baseline` (premium model,
no cache) and put in one class. The classes use the dataset's own labels, fixed before the
analysis, so they are not a judgement made after seeing the answers:

- routing_error: the baseline was right, this mode was wrong, and the question is labelled
  multi_document (it needs two facts combined), so it should have gone to the premium tier.
- weak_model_error: the baseline was right and the question needs a single fact, so sending
  it to the cheaper tier was reasonable, but the cheaper model answered it wrongly or failed
  to refuse.
- cache_replay: a cache hit that replayed a wrong answer first generated in this mode for
  the same question group (not a false hit: the group is the same).
- shared_failure: the baseline failed on it too (retrieval, labels or a hard question).
"""

from __future__ import annotations

import argparse
import json
from collections import Counter
from pathlib import Path
from typing import Any

CLASSES = ("routing_error", "weak_model_error", "cache_replay", "shared_failure")


def failed(record: dict[str, Any]) -> bool:
    if record.get("error"):
        return True
    if record["answerable"]:
        return not record["correct"]
    return not record["refused"]


def classify(record: dict[str, Any], baseline: dict[str, Any] | None) -> str:
    if record["cache_hit"]:
        return "cache_replay"
    if baseline is None or failed(baseline):
        return "shared_failure"
    if record["category"] == "multi_document":
        return "routing_error"
    return "weak_model_error"


def analyze(report: dict[str, Any], mode: str, baseline_mode: str) -> dict[str, Any]:
    baseline = {row["position"]: row for row in report["records"][baseline_mode]}
    failures = []
    for row in report["records"][mode]:
        if not failed(row):
            continue
        base = baseline.get(row["position"])
        failures.append(
            {
                "position": row["position"],
                "case_id": row["case_id"],
                "category": row["category"],
                "answerable": row["answerable"],
                "kind": "wrong answer" if row["answerable"] else "did not refuse",
                "status": row["status"],
                "tier": row["tier"] or ("cache" if row["cache_hit"] else "no model call"),
                "routing_reason": row["routing_reason"],
                "baseline_ok": base is not None and not failed(base),
                "class": classify(row, base),
            }
        )
    return {
        "mode": mode,
        "baseline": baseline_mode,
        "requests": len(report["records"][mode]),
        "failures": failures,
        "counts": {name: sum(item["class"] == name for item in failures) for name in CLASSES},
        "by_category": dict(Counter(f"{item['class']} / {item['category']}" for item in failures)),
    }


def render(analysis: dict[str, Any], questions: dict[str, str], source: str) -> str:
    lines = [
        f"# Failures of {analysis['mode']} compared with {analysis['baseline']}",
        "",
        f"- Source report: `{source}`",
        f"- Failing requests: {len(analysis['failures'])} of {analysis['requests']} "
        "(a wrong answer to an answerable question, or no refusal of an unanswerable one).",
        "- Classes are defined in `backend/app/services/ablation_failures.py`.",
        "",
        "| Class | Requests |",
        "| --- | ---: |",
    ]
    lines += [f"| {name} | {count} |" for name, count in analysis["counts"].items()]
    lines += [
        "",
        "| # | Case | Category | Failure | Tier | Routing reason | Premium baseline | Class | Question |",
        "| ---: | --- | --- | --- | --- | --- | --- | --- | --- |",
    ]
    for item in analysis["failures"]:
        question = questions.get(item["case_id"], "").replace("|", "\\|")
        lines.append(
            f"| {item['position']} | {item['case_id']} | {item['category']} | {item['kind']} | "
            f"{item['tier']} | {item['routing_reason']} | "
            f"{'right' if item['baseline_ok'] else 'wrong'} | {item['class']} | {question} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("report", type=Path)
    parser.add_argument("--mode", default="D_cache_routing")
    parser.add_argument("--baseline", default="A_premium_only")
    parser.add_argument(
        "--questions", type=Path, default=Path("evaluation/corpus/realistic-v1-questions.json")
    )
    args = parser.parse_args(argv)
    report = json.loads(args.report.read_text(encoding="utf-8"))
    questions = {
        case["case_id"]: case["question"]
        for case in json.loads(args.questions.read_text(encoding="utf-8"))["cases"]
    }
    analysis = analyze(report, args.mode, args.baseline)
    stem = args.report.with_name(args.report.stem + f"-failures-{args.mode}")
    Path(f"{stem}.json").write_text(json.dumps(analysis, indent=1) + "\n", encoding="utf-8")
    markdown = render(analysis, questions, args.report.as_posix())
    Path(f"{stem}.md").write_text(markdown, encoding="utf-8")
    print(markdown.split("\n| # |")[0])
    print(f"Saved {stem}.json and {stem}.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
