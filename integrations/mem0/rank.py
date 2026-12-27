"""Local Mem0 ranking process. No HTTP listener, provider credentials or durable note copies."""

from __future__ import annotations

import contextlib
import json
import os
import sys
from decimal import Decimal
from uuid import uuid4

MODEL = "BAAI/bge-small-en-v1.5"


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"}:
        raise PermissionError("Network access is disabled during retrieval")


def warm_cache():
    """The installer alone can download public model files. It receives no notes."""
    from fastembed import SparseTextEmbedding, TextEmbedding

    for encoder in (TextEmbedding(MODEL, threads=2), SparseTextEmbedding("Qdrant/bm25")):
        next(encoder.embed(["workspace memory"]))


def rank(memory, queries: list[str], notes: list[str]) -> list[list[tuple[int, int]]]:
    # Random for each call, even across identical requests. No tenant names or IDs.
    scope = uuid4().hex
    try:
        for index, note in enumerate(notes):
            memory.add(note, user_id=scope, metadata={"index": index}, infer=False)
        rankings = []
        for query in queries:
            results = memory.search(
                query,
                filters={"user_id": scope},
                top_k=min(len(notes), 8),
                threshold=0.57,
                explain=True,
            )["results"]
            # Mem0's final score is normalized differently when keyword hits
            # exist. Compare the dense component on the same scale across calls.
            rankings.append(
                [
                    (
                        hit["metadata"]["index"],
                        round(Decimal(str(hit["score_details"]["semantic_score"])) * 1000),
                    )
                    for hit in results
                ]
            )
        return rankings
    finally:
        # The pinned SDK recreates both in-memory stores, retaining only the encoder.
        # A failure terminates this process before a new scope can be served.
        memory.reset()


def serve(output):
    import logging

    os.environ.update(HF_HUB_OFFLINE="1", MEM0_TELEMETRY="false")
    sys.addaudithook(offline)
    logging.disable(logging.CRITICAL)
    from fastembed import TextEmbedding
    from mem0 import Memory
    from qdrant_client import QdrantClient

    client = QdrantClient(":memory:")
    memory = Memory.from_config(
        {
            "history_db_path": ":memory:",
            "vector_store": {
                "provider": "qdrant",
                "config": {
                    "client": client,
                    "path": ":memory:",
                    "embedding_model_dims": 384,
                },
            },
            "embedder": {
                "provider": "fastembed",
                "config": {"model": MODEL, "embedding_dims": 384},
            },
            # Memory requires an LLM config even with infer=False. It is never invoked.
            "llm": {
                "provider": "openai",
                "config": {
                    "api_key": "disabled",
                    "openai_base_url": "http://127.0.0.1:1/v1",
                },
            },
        }
    )
    # Mem0 2.2.1 does not forward a thread limit to FastEmbed. Replace the
    # default encoder once per child so ONNX does not spin on every CPU core.
    memory.embedding_model.dense_model = TextEmbedding(MODEL, threads=4)
    try:
        for line in sys.stdin:
            request = json.loads(line)
            result = rank(memory, request["queries"], request["notes"])
            print(json.dumps(result), file=output, flush=True)
    finally:
        memory.db.close()
        memory.llm.client.close()
        client.close()


if __name__ == "__main__":
    if sys.argv[1:] == ["--install"]:
        warm_cache()
    else:
        # Third-party notices never share the protocol pipe.
        output = sys.stdout
        with contextlib.redirect_stdout(sys.stderr):
            serve(output)
