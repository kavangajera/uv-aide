"""Optional mini-RAG semantic vector search with pure-Python cosine similarity."""

from __future__ import annotations

import array
import json
import math
from dataclasses import dataclass
from functools import cache
from importlib.resources import files
from typing import Any

EMBEDDING_MODEL = "BAAI/bge-small-en-v1.5"
EMBEDDINGS_FILE = "embeddings.bin"
EMBEDDINGS_META_FILE = "embeddings_meta.json"
DEFAULT_RRF_K = 60


@dataclass(frozen=True, slots=True)
class EmbeddingIndex:
    """Compact int8-quantized unit-vector index bundled with the package."""

    model: str
    dim: int
    names: tuple[str, ...]
    scales: tuple[float, ...]
    vectors: memoryview


def quantize_unit_vector(
    vector: list[float] | tuple[float, ...],
) -> tuple[bytes, float]:
    """Normalize and quantize a float vector into int8 bytes plus scale."""
    norm = math.sqrt(sum(v * v for v in vector))
    if norm <= 0:
        return bytes(len(vector)), 0.0
    unit = [v / norm for v in vector]
    max_abs = max(abs(v) for v in unit)
    if max_abs <= 0:
        return bytes(len(vector)), 0.0
    scale = max_abs / 127.0
    arr = array.array("b", (max(-127, min(127, round(v / scale))) for v in unit))
    return arr.tobytes(), scale


def has_fastembed() -> bool:
    """Return True when the optional fastembed encoder is installed."""
    try:
        import fastembed  # noqa: F401
    except ImportError:
        return False
    return True


def has_bundled_embeddings() -> bool:
    """Return True when the precomputed int8 embedding index exists."""
    data_dir = files("uv_aide.data")
    return (
        data_dir.joinpath(EMBEDDINGS_FILE).is_file()
        and data_dir.joinpath(EMBEDDINGS_META_FILE).is_file()
    )


@cache
def load_embedding_index() -> EmbeddingIndex | None:
    """Load the bundled int8 embedding index once per process."""
    if not has_bundled_embeddings():
        return None
    data_dir = files("uv_aide.data")
    meta = json.loads(data_dir.joinpath(EMBEDDINGS_META_FILE).read_text("utf-8"))
    raw = data_dir.joinpath(EMBEDDINGS_FILE).read_bytes()
    dim = int(meta["dim"])
    names = tuple(str(name) for name in meta["names"])
    scales = tuple(float(s) for s in meta["scales"])
    if len(raw) != len(names) * dim:
        return None
    signed = array.array("b")
    signed.frombytes(raw)
    return EmbeddingIndex(
        model=str(meta["model"]),
        dim=dim,
        names=names,
        scales=scales,
        vectors=memoryview(signed),
    )


@cache
def _load_encoder(model_name: str = EMBEDDING_MODEL) -> Any:
    """Lazily construct the fastembed ONNX query encoder."""
    from fastembed import TextEmbedding

    return TextEmbedding(model_name=model_name)


def encode_query(query: str, *, model_name: str = EMBEDDING_MODEL) -> list[float]:
    """Encode one user query into a float embedding via fastembed."""
    encoder = _load_encoder(model_name)
    vec = next(iter(encoder.embed([query])))
    return [float(x) for x in vec]


def cosine_search_vectors(
    query_vector: list[float] | tuple[float, ...],
    index: EmbeddingIndex,
    *,
    limit: int = 10,
) -> list[tuple[str, float]]:
    """Compute top-k cosine similarity against quantized unit vectors."""
    q_norm = math.sqrt(sum(v * v for v in query_vector))
    if q_norm <= 0 or len(query_vector) != index.dim:
        return []
    q_unit = [v / q_norm for v in query_vector]
    dim = index.dim

    # Use numpy when installed (fastembed pulls it in) for ~1ms vector search
    try:
        import numpy as np

        mat = np.frombuffer(index.vectors, dtype=np.int8).reshape(len(index.names), dim)
        q_arr = np.asarray(q_unit, dtype=np.float32)
        dots = mat.astype(np.float32) @ q_arr
        scales = np.asarray(index.scales, dtype=np.float32)
        sims = dots * scales
        top_n = min(max(1, limit), len(index.names))
        top_idx = np.argpartition(sims, -top_n)[-top_n:]
        top_idx = top_idx[np.argsort(sims[top_idx])[::-1]]
        return [(index.names[int(i)], float(sims[int(i)])) for i in top_idx]
    except ImportError:
        pass

    scored: list[tuple[float, str]] = []
    vecs = index.vectors
    for i, name in enumerate(index.names):
        scale = index.scales[i]
        if scale <= 0:
            continue
        offset = i * dim
        dot = 0.0
        for j in range(dim):
            dot += vecs[offset + j] * q_unit[j]
        scored.append((dot * scale, name))
    scored.sort(key=lambda item: -item[0])
    return [(name, sim) for sim, name in scored[: max(1, limit)]]


def semantic_search(
    query: str,
    *,
    limit: int = 10,
    query_vector: list[float] | None = None,
) -> list[tuple[str, float]]:
    """Return top-k (package_name, cosine_score) hits using the bundled RAG index."""
    index = load_embedding_index()
    if index is None:
        return []
    if query_vector is None:
        if not has_fastembed():
            return []
        query_vector = encode_query(query, model_name=index.model)
    return cosine_search_vectors(query_vector, index, limit=limit)


def rrf_fuse(
    ranked_lists: list[list[str]],
    *,
    k: int = DEFAULT_RRF_K,
    limit: int = 10,
) -> list[str]:
    """Merge multiple ranked name lists via Reciprocal Rank Fusion."""
    scores: dict[str, float] = {}
    for names in ranked_lists:
        for rank, name in enumerate(names):
            scores[name] = scores.get(name, 0.0) + 1.0 / (k + rank + 1)
    ordered = sorted(scores.items(), key=lambda item: (-item[1], item[0]))
    return [name for name, _ in ordered[: max(1, limit)]]
