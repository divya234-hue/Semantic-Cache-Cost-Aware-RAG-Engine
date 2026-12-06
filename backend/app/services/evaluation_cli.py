import argparse
import hashlib
import json
import math
import re
from pathlib import Path

from backend.app.core.config import Settings
from backend.app.services.evaluation import (
    DatasetRegistry,
    EvaluationRunner,
    render_markdown_report,
)
from backend.app.services.evaluation_store import EvaluationStore


class DemoTokenizer:
    def decode(self, token_ids: list[int], **kwargs: object) -> str:
        del kwargs
        return " ".join(self._words[index] for index in token_ids)

    def __init__(self) -> None:
        self._words: list[str] = []

    def encode(self, text: str, **kwargs: object) -> list[int]:
        del kwargs
        self._words = text.split()
        return list(range(len(self._words)))


class DemoHashEmbedder:
    """Offline deterministic embedder for the synthetic demo dataset only."""

    name = "deterministic-demo-hash"
    dimension = 96

    def __init__(self) -> None:
        self.tokenizer = DemoTokenizer()

    def embed_documents(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    def _embed(self, text: str) -> list[float]:
        vector = [0.0] * self.dimension
        for token in re.findall(r"[^\W_]+", text.casefold(), flags=re.UNICODE):
            digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
            index = int.from_bytes(digest[:4], "big") % self.dimension
            sign = 1.0 if digest[4] & 1 else -1.0
            vector[index] += sign
        norm = math.sqrt(sum(value * value for value in vector))
        return [value / norm for value in vector] if norm else vector


def main() -> None:
    parser = argparse.ArgumentParser(description="Run an isolated RAG evaluation dataset.")
    parser.add_argument("--dataset", default="synthetic-rag-v1")
    parser.add_argument("--k", nargs="+", type=int, default=[1, 3, 5])
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=Path("data/evaluation-reports"),
    )
    parser.add_argument(
        "--compare-retrieval",
        action="store_true",
        help="Measure baseline retrieval against the opt-in retrieval-intelligence pipeline.",
    )
    arguments = parser.parse_args()

    settings = Settings()
    registry = DatasetRegistry(
        settings.EVALUATION_DATASET_DIR,
        settings.EVALUATION_MAX_DATASET_BYTES,
        settings.EVALUATION_MAX_CASES,
    )
    dataset = registry.load(arguments.dataset)
    if not dataset.synthetic:
        raise SystemExit(
            "The offline CLI embedder is restricted to datasets explicitly marked synthetic."
        )
    store = EvaluationStore(settings.evaluation_db_path, settings.EVALUATION_RETENTION_RUNS)
    try:
        runner = EvaluationRunner(
            settings,
            store,
            embedder=DemoHashEmbedder(),
            allow_provider_calls=False,
        )
        result = runner.run(
            dataset,
            "evaluation-cli",
            k_values=arguments.k,
            compare_cache=True,
            compare_retrieval=arguments.compare_retrieval,
        )
        arguments.output_dir.mkdir(parents=True, exist_ok=True)
        json_path = arguments.output_dir / f"{result['run_id']}.json"
        markdown_path = arguments.output_dir / f"{result['run_id']}.md"
        json_path.write_text(
            json.dumps(result, ensure_ascii=True, indent=2, allow_nan=False),
            encoding="utf-8",
        )
        markdown_path.write_text(render_markdown_report(result), encoding="utf-8")
        print(f"Evaluation completed: {result['run_id']}")
        print(f"JSON report: {json_path}")
        print(f"Markdown report: {markdown_path}")
    finally:
        store.close()


if __name__ == "__main__":
    main()
