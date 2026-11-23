"""Local, free embeddings (BAAI/bge-small-en-v1.5, 384 dims) via fastembed."""
from functools import lru_cache
from typing import List

MODEL = "BAAI/bge-small-en-v1.5"
DIM = 384


@lru_cache(maxsize=1)
def _model():
    from fastembed import TextEmbedding
    return TextEmbedding(MODEL)


def embed_passages(texts: List[str]) -> List[List[float]]:
    return [v.tolist() for v in _model().passage_embed(texts)]


def embed_query(text: str) -> List[float]:
    # query_embed adds the bge query instruction prefix.
    return next(iter(_model().query_embed([text]))).tolist()


def to_pgvector(vec: List[float]) -> str:
    return "[" + ",".join(f"{x:.6f}" for x in vec) + "]"
