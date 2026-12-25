"""Context-quality distribution on the realistic-v1 dev split, as the router sees it in ask().

Usage: python -m backend.app.services.context_quality_eval

Runs every dev question through RagService.ask() with a recording answer provider (no model
is called), and records what the router computes: context quality (mean dense score of the
top three chunks), complexity points and signals, and the tier it would choose. The held-out
split is never read, so a threshold proposed from this report is not tuned on it.
"""

from __future__ import annotations

import argparse
import datetime as dt
import json
import tempfile
from pathlib import Path
from typing import Any

from backend.app.core.config import Settings
from backend.app.models.domain import AnswerResult
from backend.app.services import ablation
from backend.app.services.model_router import ModelRouter

SPLITS = Path("evaluation/corpus/realistic-v1-splits.json")
THRESHOLDS = (0.0, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60)
BINS = (0.0, 0.25, 0.30, 0.35, 0.40, 0.45, 0.50, 0.55, 0.60, 1.01)


class _Recorder:
    """Stands in for the answer provider and records the router's view of each request."""

    name = "recorder"

    def __init__(self, router: ModelRouter) -> None:
        self.router = router
        self.current: dict[str, Any] = {}

    def generate(self, query, chunks, retrieval_confidence=None, task_type="rag", **_kwargs):
        _confidence, quality = self.router._retrieval_quality(chunks, retrieval_confidence)
        decision = self.router.select_route(
            query, chunks, retrieval_confidence=retrieval_confidence, task_type=task_type
        )
        complexity = self.router.complexity(query, chunks, quality)
        self.current.update(
            quality=quality,
            tier=decision.tier,
            reason=decision.reason,
            points=complexity.points,
            signals=list(complexity.signals),
            simple_intent=complexity.simple_intent,
            words=complexity.word_count,
            top_document=chunks[0].chunk.document_id if chunks else None,
        )
        return AnswerResult(
            answer=chunks[0].chunk.text[:80],
            source_chunk_ids=(chunks[0].chunk.chunk_id,),
            confidence=1.0,
        )


def collect(settings: Settings, embedder) -> list[dict[str, Any]]:
    dev = set(json.loads(SPLITS.read_text(encoding="utf-8"))["dev"])
    dataset = ablation.load_corpus_dataset()
    recorder = _Recorder(ModelRouter(settings, ablation._NullBudgetStore()))
    rows: list[dict[str, Any]] = []
    service_settings = settings.model_copy(update={"SEMANTIC_CACHE_ENABLED": False})
    with tempfile.TemporaryDirectory(prefix="context-quality-") as workdir:
        service, store, chunker = ablation._build_service(
            service_settings, embedder, None, Path(workdir), recorder
        )
        try:
            ablation._index(dataset, embedder, store, chunker)
            document_ids = sorted(item.document_id for item in dataset.documents)
            for case in dataset.cases:
                if case.case_id not in dev:
                    continue
                recorder.current = {
                    "case_id": case.case_id,
                    "category": case.category,
                    "answerable": bool(case.answerable),
                    "relevant": list(case.relevant_document_ids),
                    "quality": None,
                }
                service.ask(
                    case.question,
                    5,
                    ablation.TENANT,
                    allowed_document_ids=document_ids,
                    permission_scope="context-quality",
                    bypass_cache=True,
                    conversation_context=[turn.model_dump() for turn in case.conversation_context],
                )
                rows.append(recorder.current)
        finally:
            store.client.close()
    return rows


def _percentile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(fraction * (len(ordered) - 1) + 0.5))]


def summarize(rows: list[dict[str, Any]]) -> dict[str, Any]:
    routed = [row for row in rows if row["quality"] is not None]
    groups = {
        "all": routed,
        "answerable": [row for row in routed if row["answerable"]],
        "unanswerable": [row for row in routed if not row["answerable"]],
    }
    distribution = {
        name: {
            "n": len(values := [row["quality"] for row in group]),
            **{
                label: _percentile(values, fraction)
                for label, fraction in (
                    ("min", 0.0), ("p10", 0.1), ("p25", 0.25), ("median", 0.5),
                    ("p75", 0.75), ("p90", 0.9), ("max", 1.0),
                )
            },
        }  # fmt: skip
        for name, group in groups.items()
        if group
    }

    def top1(group: list[dict[str, Any]]) -> tuple[int, int]:
        labelled = [row for row in group if row["answerable"] and row["relevant"]]
        return sum(row["top_document"] in row["relevant"] for row in labelled), len(labelled)

    bins = []
    for low, high in zip(BINS, BINS[1:], strict=False):
        group = [row for row in routed if low <= row["quality"] < high]
        correct, labelled = top1(group)
        bins.append({"low": low, "high": min(high, 1.0), "n": len(group),
                     "top1_correct": correct, "labelled": labelled})  # fmt: skip
    simple = [row for row in routed if row["simple_intent"] and row["words"] <= 12]
    sweep = []
    for threshold in THRESHOLDS:
        group = [row for row in simple if row["quality"] >= threshold]
        correct, labelled = top1(group)
        sweep.append({"threshold": threshold, "admitted": len(group),
                      "share_of_dev": len(group) / len(routed) if routed else 0.0,
                      "top1_correct": correct, "labelled": labelled,
                      "unanswerable": sum(not row["answerable"] for row in group)})  # fmt: skip
    blockers: dict[str, int] = {}
    for row in simple:
        for signal in row["signals"]:
            name = signal.split("(")[0]
            blockers[name] = blockers.get(name, 0) + 1
    return {
        "routed": len(routed),
        "not_routed": len(rows) - len(routed),
        "tiers": {tier: sum(row["tier"] == tier for row in routed) for tier in ablation.TIERS},
        "distribution": distribution,
        "bins": bins,
        "simple_questions": len(simple),
        "simple_question_signals": dict(sorted(blockers.items(), key=lambda kv: -kv[1])),
        "sweep": sweep,
    }


def render(summary: dict[str, Any], settings: Settings, today: str) -> str:
    def pct(correct: int, total: int) -> str:
        return f"{correct}/{total} ({correct / total:.0%})" if total else "—"

    lines = [
        f"# Context quality on the realistic-v1 dev split ({today})",
        "",
        f"- Embedding model: `{settings.embedding_model}`; context quality = mean dense score "
        "of the top three chunks given to the model.",
        f"- Dev questions routed: {summary['routed']} (refused before routing: "
        f"{summary['not_routed']}). The held-out split was not used.",
        f"- Tiers under the current defaults (`ROUTING_MIN_CONTEXT_QUALITY="
        f"{settings.ROUTING_MIN_CONTEXT_QUALITY}`): {summary['tiers']}.",
        "",
        "## Distribution",
        "",
        "| Questions | n | min | p10 | p25 | median | p75 | p90 | max |",
        "| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for name, row in summary["distribution"].items():
        lines.append(
            f"| {name} | {row['n']} | "
            + " | ".join(f"{row[k]:.3f}" for k in ("min", "p10", "p25", "median", "p75", "p90", "max"))
            + " |"
        )
    lines += [
        "",
        "## Does higher quality mean the right document was retrieved?",
        "",
        "| Context quality | Questions | Top-ranked document correct (answerable) |",
        "| --- | ---: | ---: |",
    ]
    for row in summary["bins"]:
        lines.append(
            f"| {row['low']:.2f}–{row['high']:.2f} | {row['n']} | "
            f"{pct(row['top1_correct'], row['labelled'])} |"
        )
    lines += [
        "",
        f"## Threshold sweep over the {summary['simple_questions']} simple questions "
        "(simple intent, at most 12 words)",
        "",
        "| Threshold | Admitted | Share of dev | Top-ranked document correct | Unanswerable admitted |",
        "| ---: | ---: | ---: | ---: | ---: |",
    ]
    for row in summary["sweep"]:
        lines.append(
            f"| {row['threshold']:.2f} | {row['admitted']} | {row['share_of_dev']:.0%} | "
            f"{pct(row['top1_correct'], row['labelled'])} | {row['unanswerable']} |"
        )
    lines += [
        "",
        "## Complexity signals on those simple questions",
        "",
        "Economy also needs zero complexity points. Signals counted on the simple questions:",
        "",
    ]
    lines += [f"- `{name}`: {count}" for name, count in summary["simple_question_signals"].items()]
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--output-dir", type=Path, default=Path("evaluation/reports"))
    args = parser.parse_args(argv)
    from backend.app.services.embeddings import SentenceTransformerEmbedder

    settings = Settings(_env_file=None)
    rows = collect(settings, SentenceTransformerEmbedder(settings.embedding_model))
    summary = summarize(rows)
    today = dt.date.today().isoformat()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    stem = args.output_dir / f"context-quality-realistic-v1-dev-{today}"
    Path(f"{stem}.json").write_text(
        json.dumps({"date": today, "summary": summary, "rows": rows}, indent=1) + "\n",
        encoding="utf-8",
    )
    markdown = render(summary, settings, today)
    Path(f"{stem}.md").write_text(markdown, encoding="utf-8")
    print(markdown)
    print(f"Saved {stem}.json and {stem}.md")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
