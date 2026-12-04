"""Local, free embeddings (BAAI/bge-small-en-v1.5, 384 dims) via fastembed."""
import logging
from functools import lru_cache
from typing import List

MODEL = "BAAI/bge-small-en-v1.5"
DIM = 384
logger = logging.getLogger(__name__)


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding

    try:
        # Keep ONNX Runtime's worker pool within serverless CPU/thread limits.
        return TextEmbedding(MODEL, threads=1)
    except Exception:
        # Preserve the original traceback in Vercel logs; model initialization failures
        # otherwise surface only as a generic document-search error to the user.
        logger.exception("Failed to initialize document embedding model %s", MODEL)
        raise


def embed_passages(texts: List[str]) -> List[List[float]]:
    return [v.tolist() for v in _model().passage_embed(texts)]


def embed_query(query: str) -> List[float]:
    # query_embed adds the bge query instruction prefix.
    return next(iter(_model().query_embed([query]))).tolist()


def to_pgvector(vec: List[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
