"""Text embeddings. Anthropic has no embeddings endpoint, so we run a small local model (free, no key).

- fastembed: BAAI/bge-small-en-v1.5, 384 dims, ONNX on CPU. Real semantic similarity.
- hash: signed feature hashing of word unigrams/bigrams. Lexical only, but instant and
  deterministic, which is what unit tests need.
"""
import hashlib
import math
import re
import threading
from functools import lru_cache

from app.config import get_settings
from app.models import EMBEDDING_DIM

_lock = threading.Lock()
_WORD = re.compile(r"[a-z0-9]+")


def _hash_embed(text: str) -> list[float]:
    vec = [0.0] * EMBEDDING_DIM
    words = _WORD.findall(text.lower())
    for tok in words + [f"{a}_{b}" for a, b in zip(words, words[1:])]:
        h = int.from_bytes(hashlib.blake2b(tok.encode(), digest_size=8).digest(), "big")
        vec[h % EMBEDDING_DIM] += 1.0 if (h >> 32) & 1 else -1.0
    norm = math.sqrt(sum(v * v for v in vec)) or 1.0
    return [v / norm for v in vec]


@lru_cache
def _fastembed_model():
    from fastembed import TextEmbedding  # heavy import, only when actually used

    return TextEmbedding("BAAI/bge-small-en-v1.5")


def embed_texts(texts: list[str]) -> list[list[float]]:
    if not texts:
        return []
    if get_settings().embedding_provider == "hash":
        return [_hash_embed(t) for t in texts]
    with _lock:  # the ONNX session is shared between worker threads
        return [v.tolist() for v in _fastembed_model().embed(texts)]


def embed_query(text: str) -> list[float]:
    if get_settings().embedding_provider == "hash":
        return _hash_embed(text)
    # bge models are trained with this prefix for retrieval queries
    return embed_texts(["Represent this sentence for searching relevant passages: " + text])[0]
