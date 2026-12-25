import threading
from collections.abc import Sequence
from typing import Any

# Embedding batches are encoded one lock acquisition at a time, so a large ingestion does not
# stop other tenants' query embeddings for its whole duration.
_LOCKED_BATCH_SIZE = 64


class _LockedTokenizer:
    """Serialize calls to a Hugging Face fast tokenizer.

    Fast tokenizers are not safe to share between threads: changing truncation or padding
    while another thread encodes raises "Already borrowed". Every caller (the model, the
    chunker and token counting) goes through one lock.
    """

    def __init__(self, tokenizer: Any, lock: threading.RLock) -> None:
        self._tokenizer = tokenizer
        self._lock = lock

    def __getattr__(self, name: str) -> Any:
        attribute = getattr(self._tokenizer, name)
        if not callable(attribute):
            return attribute

        def locked(*args: Any, **kwargs: Any) -> Any:
            with self._lock:
                return attribute(*args, **kwargs)

        return locked

    def __call__(self, *args: Any, **kwargs: Any) -> Any:
        with self._lock:
            return self._tokenizer(*args, **kwargs)


class SentenceTransformerEmbedder:
    def __init__(self, model_name: str, device: str | None = None) -> None:
        from sentence_transformers import SentenceTransformer

        self.model = SentenceTransformer(model_name, device=device)
        max_positions = getattr(
            self.model[0].auto_model.config,
            "max_position_embeddings",
            self.model.max_seq_length,
        )
        self.max_seq_length = min(int(max_positions), 512)
        self.model.max_seq_length = self.max_seq_length
        self._lock = threading.RLock()
        self._tokenizer = _LockedTokenizer(self.model.tokenizer, self._lock)

    @property
    def tokenizer(self):
        return self._tokenizer

    @property
    def dimension(self) -> int:
        # Renamed in newer sentence-transformers releases; older supported ones keep the old name.
        get_dimension = getattr(self.model, "get_embedding_dimension", None) or (
            self.model.get_sentence_embedding_dimension
        )
        dimension = get_dimension()
        if dimension is None:
            raise RuntimeError("The configured embedding model does not expose a vector size.")
        return dimension

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        items = list(texts)
        vectors: list[list[float]] = []
        for start in range(0, len(items), _LOCKED_BATCH_SIZE):
            with self._lock:
                encoded = self.model.encode(
                    items[start : start + _LOCKED_BATCH_SIZE],
                    normalize_embeddings=True,
                    convert_to_numpy=True,
                    show_progress_bar=False,
                    batch_size=16,
                )
            vectors.extend(encoded.tolist())
        return vectors

    def embed_query(self, text: str) -> list[float]:
        return self.embed_documents([text])[0]
