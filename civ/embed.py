"""Local, free embeddings (BAAI/bge-small-en-v1.5, 384 dims) via fastembed."""
from threading import Lock
from typing import List

MODEL = "BAAI/bge-small-en-v1.5"
DIM = 384


class EmbeddingModelError(RuntimeError):
    """The local embedding model could not be initialized."""


_model_instance = None
_model_lock = Lock()


def _model():
    """Load one model per process; serialize cold starts to avoid duplicate downloads."""
    global _model_instance
    if _model_instance is None:
        with _model_lock:
            if _model_instance is None:
                try:
                    from fastembed import TextEmbedding
                    _model_instance = TextEmbedding(MODEL)
                except Exception as exc:
                    raise EmbeddingModelError(
                        f"Could not load the document embedding model {MODEL}: {exc}"
                    ) from exc
    return _model_instance


def embed_passages(texts: List[str]) -> List[List[float]]:
    return [v.tolist() for v in _model().passage_embed(texts)]


def embed_query(text: str) -> List[float]:
    # query_embed adds the bge query instruction prefix.
    return next(iter(_model().query_embed([text]))).tolist()


def to_pgvector(vec: List[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
