"""Measure semantic-cache false hits and true hits over a labelled set of question pairs.

    python -m backend.app.services.semantic_cache_eval
    python -m backend.app.services.semantic_cache_eval --model sentence-transformers/all-MiniLM-L6-v2

Each pair is a cached question and an incoming question, labelled `paraphrase` (same answer,
so a hit is correct) or `near_miss` (different answer, so a hit is wrong). For every threshold
the report gives the true-hit rate over paraphrases and the false-hit rate over near misses,
with and without the query guard. Runs locally; no paid API is called.
"""

import argparse
import datetime as dt
import json
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from pathlib import Path

from backend.app.services.semantic_guard import compare_queries

DEFAULT_DATASET = Path("evaluation/semantic_cache/pairs-v1.json")
DEFAULT_THRESHOLDS = tuple(round(0.80 + 0.02 * step, 2) for step in range(10))


@dataclass(frozen=True)
class ScoredPair:
    pair_id: str
    label: str
    category: str
    cached: str
    incoming: str
    similarity: float
    guard_compatible: bool
    guard_reasons: tuple[str, ...]


def load_pairs(path: Path) -> tuple[dict[str, object], list[dict[str, str]]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    pairs = data["pairs"]
    for pair in pairs:
        if pair["label"] not in {"paraphrase", "near_miss"}:
            raise ValueError(f"Pair {pair['id']} has an unknown label.")
    return data, pairs


def score_pairs(
    pairs: Sequence[dict[str, str]],
    embed: Callable[[list[str]], list[list[float]]],
) -> list[ScoredPair]:
    texts = sorted({text for pair in pairs for text in (pair["cached"], pair["incoming"])})
    vectors = dict(zip(texts, embed(texts), strict=True))
    scored = []
    for pair in pairs:
        left, right = vectors[pair["cached"]], vectors[pair["incoming"]]
        decision = compare_queries(pair["cached"], pair["incoming"])
        scored.append(
            ScoredPair(
                pair_id=pair["id"],
                label=pair["label"],
                category=pair.get("category", ""),
                cached=pair["cached"],
                incoming=pair["incoming"],
                # Vectors are L2-normalised, so the dot product is the cosine similarity.
                similarity=sum(a * b for a, b in zip(left, right, strict=True)),
                guard_compatible=decision.compatible,
                guard_reasons=decision.reasons,
            )
        )
    return scored


def _is_hit(item: ScoredPair, threshold: float, guarded: bool) -> bool:
    return item.similarity >= threshold and (item.guard_compatible or not guarded)


def threshold_table(
    scored: Sequence[ScoredPair], thresholds: Sequence[float]
) -> list[dict[str, float]]:
    paraphrases = [item for item in scored if item.label == "paraphrase"]
    near_misses = [item for item in scored if item.label == "near_miss"]
    rows = []
    for threshold in thresholds:
        row: dict[str, float] = {"threshold": threshold}
        for guarded in (False, True):
            suffix = "with_guard" if guarded else "no_guard"

            true_hits = sum(_is_hit(item, threshold, guarded) for item in paraphrases)
            false_hits = sum(_is_hit(item, threshold, guarded) for item in near_misses)
            row[f"true_hit_rate_{suffix}"] = true_hits / len(paraphrases)
            row[f"false_hit_rate_{suffix}"] = false_hits / len(near_misses)
            row[f"false_hits_{suffix}"] = false_hits
        rows.append(row)
    return rows


def recommend(rows: Sequence[dict[str, float]], max_false_hit_rate: float = 0.0) -> float | None:
    """Lowest threshold whose guarded false-hit rate is within the limit (most true hits)."""
    eligible = [row for row in rows if row["false_hit_rate_with_guard"] <= max_false_hit_rate]
    if not eligible:
        return None
    best = max(eligible, key=lambda row: (row["true_hit_rate_with_guard"], -row["threshold"]))
    return best["threshold"]


def render_markdown(report: dict[str, object]) -> str:
    rows = report["thresholds"]
    lines = [
        f"# Semantic cache threshold report ({report['date']})",
        "",
        f"- Dataset: `{report['dataset']}` ({report['paraphrase_pairs']} paraphrase pairs, "
        f"{report['near_miss_pairs']} near-miss pairs; self-written, labels fixed before measuring)",
        f"- Embedding model: `{report['embedding_model']}`",
        "- True-hit rate: share of paraphrase pairs that would be served from the cache.",
        "- False-hit rate: share of near-miss pairs that would be served a wrong cached answer.",
        "",
        "| Threshold | True hits, no guard | False hits, no guard | True hits, guard | False hits, guard |",
        "| --- | --- | --- | --- | --- |",
    ]
    for row in rows:
        lines.append(
            f"| {row['threshold']:.2f} | {row['true_hit_rate_no_guard']:.1%} | "
            f"{row['false_hit_rate_no_guard']:.1%} | {row['true_hit_rate_with_guard']:.1%} | "
            f"{row['false_hit_rate_with_guard']:.1%} |"
        )
    recommendation = report["recommended_threshold"]
    lines += [
        "",
        "## Recommendation",
        "",
        (
            f"Lowest-risk threshold with no guarded false hits on this set: **{recommendation:.2f}**."
            if recommendation is not None
            else "No threshold in the range avoided every guarded false hit on this set."
        ),
        "The default in `.env.example` is unchanged; this set is small, so treat it as a guide.",
        "",
        "## Near misses the guard cannot catch (similarity >= 0.80)",
        "",
        "| Pair | Similarity | Cached | Incoming |",
        "| --- | --- | --- | --- |",
    ]
    for item in report["pairs"]:
        if item["label"] == "near_miss" and item["guard_compatible"] and item["similarity"] >= 0.8:
            lines.append(
                f"| {item['pair_id']} | {item['similarity']:.3f} | {item['cached']} | "
                f"{item['incoming']} |"
            )
    lines += [
        "",
        "## Paraphrases the guard rejects",
        "",
        "| Pair | Similarity | Reasons | Cached | Incoming |",
        "| --- | --- | --- | --- | --- |",
    ]
    for item in report["pairs"]:
        if item["label"] == "paraphrase" and not item["guard_compatible"]:
            lines.append(
                f"| {item['pair_id']} | {item['similarity']:.3f} | "
                f"{', '.join(item['guard_reasons'])} | {item['cached']} | {item['incoming']} |"
            )
    return "\n".join(lines) + "\n"


def main(argv: Sequence[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--dataset", type=Path, default=DEFAULT_DATASET)
    parser.add_argument("--model", default=None, help="Defaults to EMBEDDING_MODEL_NAME.")
    parser.add_argument("--device", default=None)
    parser.add_argument("--output-dir", type=Path, default=Path("evaluation/reports"))
    parser.add_argument("--thresholds", nargs="+", type=float, default=list(DEFAULT_THRESHOLDS))
    args = parser.parse_args(argv)

    from backend.app.core.config import Settings
    from backend.app.services.embeddings import SentenceTransformerEmbedder

    settings = Settings()
    model_name = args.model or settings.embedding_model
    embedder = SentenceTransformerEmbedder(model_name, device=args.device or settings.EMBEDDING_DEVICE)
    data, pairs = load_pairs(args.dataset)
    scored = score_pairs(pairs, embedder.embed_documents)
    rows = threshold_table(scored, args.thresholds)
    today = dt.date.today().isoformat()
    report = {
        "date": today,
        "dataset": data.get("name", args.dataset.stem),
        "embedding_model": model_name,
        "paraphrase_pairs": sum(item.label == "paraphrase" for item in scored),
        "near_miss_pairs": sum(item.label == "near_miss" for item in scored),
        "thresholds": rows,
        "recommended_threshold": recommend(rows),
        "pairs": [item.__dict__ | {"guard_reasons": list(item.guard_reasons)} for item in scored],
    }
    args.output_dir.mkdir(parents=True, exist_ok=True)
    stem = args.output_dir / f"{report['dataset']}-{today}"
    stem.with_suffix(".json").write_text(json.dumps(report, indent=2), encoding="utf-8")
    stem.with_suffix(".md").write_text(render_markdown(report), encoding="utf-8")
    print(render_markdown(report))
    print(f"Saved {stem}.json and {stem}.md")


if __name__ == "__main__":
    main()
