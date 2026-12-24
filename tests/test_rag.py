"""Tests for optional mini-RAG cosine similarity and RRF fusion."""

from uv_aide.rag import (
    EmbeddingIndex,
    cosine_search_vectors,
    quantize_unit_vector,
    rrf_fuse,
)


def test_quantize_and_cosine_search_ranks_closest_vector_first() -> None:
    vectors = [
        [1.0, 0.0, 0.0, 0.0],
        [0.0, 1.0, 0.0, 0.0],
        [0.7, 0.7, 0.0, 0.0],
    ]
    blob = bytearray()
    scales: list[float] = []
    for vec in vectors:
        q_bytes, scale = quantize_unit_vector(vec)
        blob.extend(q_bytes)
        scales.append(scale)

    import array

    arr = array.array("b")
    arr.frombytes(bytes(blob))
    index = EmbeddingIndex(
        model="test",
        dim=4,
        names=("alpha", "beta", "gamma"),
        scales=tuple(scales),
        vectors=memoryview(arr),
    )

    hits = cosine_search_vectors([0.95, 0.1, 0.0, 0.0], index, limit=3)

    assert [name for name, _ in hits] == ["alpha", "gamma", "beta"]
    assert hits[0][1] > hits[1][1] > hits[2][1]


def test_rrf_fuse_merges_keyword_and_semantic_lists() -> None:
    fused = rrf_fuse(
        [
            ["pipecat-ai", "vocode", "deepgram-sdk"],
            ["livekit-agents", "pipecat-ai", "sarvamai"],
        ],
        limit=4,
    )

    assert fused[0] == "pipecat-ai"
    assert set(fused) == {"pipecat-ai", "livekit-agents", "vocode", "deepgram-sdk"}
