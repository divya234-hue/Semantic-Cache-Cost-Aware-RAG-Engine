"""Compare the previous keyword router with the scored router on a labelled query set.

    python -m backend.app.services.routing_eval

Every query is routed with the same strong retrieval context, so only the question decides the
tier. The report gives accuracy and a confusion table for each router, split into the `dev`
queries (used while choosing weights) and the `holdout` queries (only used for reporting).
"""

import argparse
import datetime as dt
import json
import re
from collections.abc import Sequence
from pathlib import Path

from backend.app.core.config import Settings
from backend.app.models.domain import DocumentChunk, RetrievedChunk
from backend.app.services.model_router import ModelRouter

TIERS = ("economy", "standard", "premium")
DEFAULT_DATASET = Path("evaluation/routing/queries-v1.json")

# The rules the router used before this change, kept only so the report can compare them.
_LEGACY_COMPLEX = re.compile(
    r"\b(compare|contrast|evaluate|analy[sz]e|reason|trade[- ]?off|design|"
    r"step[- ]by[- ]step|derive|justify|multiple|consequences)\b",
    re.IGNORECASE,
)
_LEGACY_COMPOUND = re.compile(r"\b(and|also|whereas|while|however|then)\b", re.IGNORECASE)
_LEGACY_SIMPLE = re.compile(
    r"^(what|who|when|where|which)\s+(is|are|was|were|does|do|did)\b|^(define|list)\b",
    re.IGNORECASE,
)


def legacy_tier(query: str, settings: Settings) -> str:
    words = re.findall(r"\b[\w'-]+\b", query)
    if _LEGACY_COMPLEX.search(query) or (
        len(words) >= settings.ROUTING_COMPLEX_QUERY_MIN_WORDS and _LEGACY_COMPOUND.search(query)
    ):
        return "premium"
    if _LEGACY_SIMPLE.search(query.strip()) and len(words) <= settings.ROUTING_SIMPLE_QUERY_MAX_WORDS:
        return "economy"
    return "standard"


def _strong_context() -> list[RetrievedChunk]:
    chunk = DocumentChunk("doc", "doc-1", "doc.txt", "v1", "Relevant passage.", 3)
    return [RetrievedChunk(chunk, 0.8, dense_score=0.8)]


def new_tier(router: ModelRouter, query: str) -> tuple[str, tuple[str, ...]]:
    context = _strong_context()
    complexity = router.complexity(query, context, 0.8)
    tier, _reason = router._intended_tier(query, "rag", 0.8, 0.8, complexity=complexity)
    return tier, complexity.signals


def confusion(rows: Sequence[dict[str, str]], key: str) -> dict[str, dict[str, int]]:
    table = {label: dict.fromkeys(TIERS, 0) for label in TIERS}
    for row in rows:
        table[row["label"]][row[key]] += 1
    return table


def accuracy(rows: Sequence[dict[str, str]], key: str) -> float:
    return sum(row[key] == row["label"] for row in rows) / len(rows) if rows else 0.0


def _table_md(table: dict[str, dict[str, int]]) -> list[str]:
    lines = ["| Label \\ Routed | economy | standard | premium |", "| --- | --- | --- | --- |"]
    for label in TIERS:
        lines.append(f"| {label} | " + " | ".join(str(table[label][tier]) for tier in TIERS) + " |")
    return lines


def render_markdown(report: dict[str, object]) -> str:
    lines = [
        f"# Routing evaluation ({report['date']})",
        "",
        f"- Dataset: `{report['dataset']}`, labels written before the new scoring was built.",
        "- Every query is routed with the same strong retrieval context (confidence 0.8).",
        f"- Premium threshold: {report['premium_score']} points.",
        "",
        "| Split | Queries | Previous router | Scored router |",
        "| --- | --- | --- | --- |",
    ]
    for split in ("dev", "holdout", "all"):
        stats = report["splits"][split]
        lines.append(
            f"| {split} | {stats['count']} | {stats['legacy_accuracy']:.1%} | "
            f"{stats['new_accuracy']:.1%} |"
        )
    for split in ("dev", "holdout"):
        stats = report["splits"][split]
        lines += ["", f"## Confusion, {split}: previous router", ""]
        lines += _table_md(stats["legacy_confusion"])
        lines += ["", f"## Confusion, {split}: scored router", ""]
        lines += _table_md(stats["new_confusion"])
    lines += [
        "",
        "## Every query",
        "",
        "| ID | Label | Previous | Scored | Signals | Query |",
        "| --- | --- | --- | --- | --- | --- |",
    ]
    for row in report["queries"]:
        lines.append(
            f"| {row['id']} | {row['label']} | {row['legacy']} | {row['new']} | "
            f"{', '.join(row['signals']) or '-'} | {row['query']} |"
        )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--output-dir", type=Path, default=Path("evaluation/reports"))
    args = parser.parse_args(argv)

    settings = Settings(_env_file=None, LLM_PROVIDER="mock")
    router = ModelRouter(settings, providers={})
    data = json.loads(args.dataset.read_text(encoding="utf-8"))
    rows = []
    for item in data["queries"]:
        tier, signals = new_tier(router, item["query"])
        rows.append(
            {
                "id": item["id"],
                "split": item["split"],
                "label": item["label"],
                "query": item["query"],
                "legacy": legacy_tier(item["query"], settings),
                "new": tier,
                "signals": list(signals),
            }
        )
    splits = {}
    for split in ("dev", "holdout", "all"):
        selected = [row for row in rows if split == "all" or row["split"] == split]
        splits[split] = {
            "count": len(selected),
            "legacy_accuracy": accuracy(selected, "legacy"),
            "new_accuracy": accuracy(selected, "new"),
            "legacy_confusion": confusion(selected, "legacy"),
            "new_confusion": confusion(selected, "new"),
        }
    today = dt.date.today().isoformat()
    report = {
        "date": today,
        "dataset": data["name"],
        "premium_score": settings.ROUTING_PREMIUM_SCORE,
        "splits": splits,
        "queries": rows,
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    stem = args.output_dir / f"{data['name']}-{today}"
    stem.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    stem.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    print(render_markdown(report))
    print(f"Saved {stem}.json and {stem}.md")


if __name__ == "__main__":
    main()
