"""Build compact int8-quantized catalog embeddings using BAAI/bge-small-en-v1.5."""

from __future__ import annotations

import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src"))

from uv_aide.catalog import load_catalog  # noqa: E402
from uv_aide.rag import (  # noqa: E402
    EMBEDDING_MODEL,
    EMBEDDINGS_FILE,
    EMBEDDINGS_META_FILE,
    quantize_unit_vector,
)


def main() -> None:
    from fastembed import TextEmbedding

    packages = load_catalog()
    texts = [
        f"{pkg.name} [{pkg.category}]: {pkg.summary}"
        for pkg in packages
    ]
    print(f"Embedding {len(texts)} packages with {EMBEDDING_MODEL}...")
    encoder = TextEmbedding(model_name=EMBEDDING_MODEL)
    raw_vectors = list(encoder.embed(texts))
    dim = len(raw_vectors[0])

    blob = bytearray()
    names: list[str] = []
    scales: list[float] = []
    for pkg, vec in zip(packages, raw_vectors, strict=True):
        q_bytes, scale = quantize_unit_vector([float(x) for x in vec])
        blob.extend(q_bytes)
        names.append(pkg.name)
        scales.append(round(scale, 8))

    out_dir = ROOT / "src" / "uv_aide" / "data"
    bin_path = out_dir / EMBEDDINGS_FILE
    meta_path = out_dir / EMBEDDINGS_META_FILE
    bin_path.write_bytes(bytes(blob))
    meta_path.write_text(
        json.dumps(
            {
                "model": EMBEDDING_MODEL,
                "dim": dim,
                "count": len(names),
                "names": names,
                "scales": scales,
            },
            separators=(",", ":"),
        )
        + "\n",
        encoding="utf-8",
    )
    print(
        f"Wrote {bin_path} ({len(blob) / 1024:.1f} KB) and "
        f"{meta_path} ({meta_path.stat().st_size / 1024:.1f} KB)"
    )


if __name__ == "__main__":
    main()
