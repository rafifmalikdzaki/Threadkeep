"""Local Mem0 ranking process. No HTTP listener, provider credentials or durable note copies."""

from __future__ import annotations

import contextlib
import hashlib
import json
import os
import sys
from decimal import Decimal
from functools import cache
from pathlib import Path
from uuid import uuid4

MODEL = "BAAI/bge-small-en-v1.5"
ANSWER_MODEL = "onnx-community/mobilebert-uncased-squad-v2-ONNX"
REVISION = "a8d7291835b8b6481505577f2aa98db0d3a4f601"
FILES = {
    "tokenizer.json": "d241a60d5e8f04cc1b2b3e9ef7a4921b27bf526d9f6050ab90f9267a1f9e5c66",
    "onnx/model_int8.onnx": "a59cc2b740b9ad10299e3280bc9e7ef325a3fa98b9e39f1d9a8ebfb9d2384083",
}


def answer_files(*, install: bool = False) -> Path:
    root = Path(os.environ["MEM0_DIR"]) / "answerability" / REVISION
    for name, expected in FILES.items():
        path = root / name
        if install:
            from huggingface_hub import hf_hub_download

            hf_hub_download(ANSWER_MODEL, name, revision=REVISION, local_dir=root, token=False)
        with path.open("rb") as file:
            if hashlib.file_digest(file, "sha256").hexdigest() != expected:
                raise ValueError("Invalid answerability model checksum")
    return root


@cache
def load_reader():
    """Cache only the model and tokenizer. Older installations may lack the files."""
    import onnxruntime as ort
    from tokenizers import Tokenizer

    try:
        root = answer_files()
    except (OSError, ValueError):
        return None
    config = ort.SessionOptions()
    # Single, short snippets do not need additional spinning worker threads.
    config.intra_op_num_threads = 1
    config.inter_op_num_threads = 1
    model = ort.InferenceSession(
        str(root / "onnx/model_int8.onnx"),
        sess_options=config,
        providers=["CPUExecutionProvider"],
    )
    return model, Tokenizer.from_file(str(root / "tokenizer.json"))


def answer_margin(reader, question: str, snippet: str) -> int | None:
    """Best contiguous answer span versus no answer, in thousandths of a logit."""
    import numpy as np

    model, tokenizer = reader
    pair = tokenizer.encode(question, snippet)
    # Never reject a note on the strength of a truncated input.
    if len(pair.ids) > 512:
        return None
    start, end = model.run(
        None,
        {
            "input_ids": np.asarray([pair.ids], dtype=np.int64),
            "token_type_ids": np.asarray([pair.type_ids], dtype=np.int64),
            "attention_mask": np.asarray([pair.attention_mask], dtype=np.int64),
        },
    )
    # The leading token represents no answer. Only the second sequence
    # contains possible answers. A running maximum avoids quadratic work.
    best_start = best = None
    for i, segment in enumerate(pair.sequence_ids):
        if segment != 1:
            continue
        value = Decimal(str(start[0, i]))
        best_start = value if best_start is None else max(best_start, value)
        span = best_start + Decimal(str(end[0, i]))
        best = span if best is None else max(best, span)
    if best is None:
        return None
    null = Decimal(str(start[0, 0])) + Decimal(str(end[0, 0]))
    # Quantized inference can produce finite margins outside the wire range.
    # Saturate only past +/-100 logits. All policy cutoffs are within +/-10.
    margin = round((best - null) * 1000)
    return max(-100_000, min(margin, 100_000))


def assess(question: str, snippets: list[str]) -> list[int] | None:
    reader = load_reader()
    if reader is None:
        return None
    # Separate passes avoid cross-note quantization effects. Return only scores.
    margins = []
    for text in snippets:
        margin = answer_margin(reader, question, text)
        if margin is None:
            return None
        margins.append(margin)
    return margins


def offline(event, args):
    if event in {"socket.connect", "socket.getaddrinfo", "socket.sendto", "socket.bind"}:
        raise PermissionError("Network access is disabled during retrieval")


def warm_cache():
    """The installer alone can download public model files. It receives no notes."""
    from fastembed import SparseTextEmbedding, TextEmbedding

    for encoder in (TextEmbedding(MODEL, threads=2), SparseTextEmbedding("Qdrant/bm25")):
        next(encoder.embed(["workspace memory"]))
    answer_files(install=True)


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
    memory.embedding_model.dense_model = TextEmbedding(MODEL, threads=2)
    try:
        for line in sys.stdin:
            request = json.loads(line)
            if "question" in request:
                result = assess(request["question"], request["snippets"])
            else:
                result = rank(memory, request["queries"], request["notes"])
            print(json.dumps(result), file=output, flush=True)
            del request, line, result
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
