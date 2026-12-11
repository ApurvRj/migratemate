"""Embedding providers (Gemini + local hash fallback) for Harness RAG."""

from __future__ import annotations

import hashlib
import os
import re
from typing import Any, Protocol

import numpy as np

_WORD_RE = re.compile(r"[A-Za-z0-9_]+")
_CAMEL_SPLIT_RE = re.compile(r"(?<=[a-z0-9])(?=[A-Z])|(?<=[A-Z])(?=[A-Z][a-z])")

DEFAULT_GEMINI_EMBEDDING_MODEL = "gemini-embedding-001"
DEFAULT_EMBEDDING_DIM = 384


class EmbeddingProvider(Protocol):
    """Protocol for text embedding backends."""

    dim: int

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        """Embed a batch of texts into unit-length float vectors."""


def _tokenize(text: str) -> list[str]:
    """Tokenize text into normalized unigrams, camelCase subtokens, and bigrams."""
    tokens: list[str] = []
    raw_words = _WORD_RE.findall(text)
    for word in raw_words:
        lower = word.lower()
        tokens.append(lower)
        if "_" in lower:
            tokens.extend(part for part in lower.split("_") if part)
        camel_parts = _CAMEL_SPLIT_RE.split(word)
        if len(camel_parts) > 1:
            tokens.extend(part.lower() for part in camel_parts if part)

    bigrams = [f"{tokens[i]}::{tokens[i + 1]}" for i in range(len(tokens) - 1)]
    return tokens + bigrams


class HashEmbeddingProvider:
    """Deterministic local feature-hashing embedder (384-dim, zero API keys)."""

    def __init__(self, dim: int = DEFAULT_EMBEDDING_DIM) -> None:
        self.dim = dim

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        vectors: list[list[float]] = []
        for text in texts:
            vec = np.zeros(self.dim, dtype=np.float32)
            for token in _tokenize(text):
                digest = hashlib.blake2b(token.encode("utf-8"), digest_size=8).digest()
                idx = int.from_bytes(digest[:4], "little") % self.dim
                sign = 1.0 if (digest[4] & 1) == 0 else -1.0
                vec[idx] += sign

            norm = float(np.linalg.norm(vec))
            if norm > 0.0:
                vec /= norm
            vectors.append(vec.tolist())
        return vectors


class GeminiEmbeddingProvider:
    """Embedding provider backed by Google Gemini (`google-genai`)."""

    def __init__(
        self,
        api_key: str,
        model: str = DEFAULT_GEMINI_EMBEDDING_MODEL,
        dim: int = DEFAULT_EMBEDDING_DIM,
        client: Any = None,
    ) -> None:
        from google.genai import types

        if client is None:
            from google import genai

            client = genai.Client(api_key=api_key)

        self.client = client
        self.model = model
        self.dim = dim
        self._types = types

    def embed_texts(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []

        response = self.client.models.embed_content(
            model=self.model,
            contents=texts,
            config=self._types.EmbedContentConfig(output_dimensionality=self.dim),
        )
        embeddings = getattr(response, "embeddings", None) or []
        vectors: list[list[float]] = []
        for item in embeddings:
            arr = np.asarray(item.values, dtype=np.float32)
            norm = float(np.linalg.norm(arr))
            if norm > 0.0:
                arr = arr / norm
            vectors.append(arr.tolist())
        return vectors


def _resolve_gemini_api_key(api_key: str | None) -> str:
    if api_key is not None:
        return api_key.strip()
    return (os.getenv("GEMINI_API_KEY") or os.getenv("GOOGLE_API_KEY") or "").strip()


def get_embedding_provider(
    provider: str | None = None,
    api_key: str | None = None,
    model: str | None = None,
) -> EmbeddingProvider:
    """Return GeminiEmbeddingProvider when GEMINI_API_KEY is configured, else HashEmbeddingProvider."""
    resolved_provider = (provider or os.getenv("EMBEDDING_PROVIDER", "auto")).lower()
    resolved_key = _resolve_gemini_api_key(api_key)
    resolved_model = model or os.getenv(
        "GEMINI_EMBEDDING_MODEL",
        os.getenv("EMBEDDING_MODEL", DEFAULT_GEMINI_EMBEDDING_MODEL),
    )

    if resolved_provider == "gemini":
        if not resolved_key:
            raise ValueError("GEMINI_API_KEY is required when EMBEDDING_PROVIDER='gemini'.")
        return GeminiEmbeddingProvider(api_key=resolved_key, model=resolved_model)

    if (
        resolved_provider == "auto"
        and resolved_key
        and not resolved_key.startswith("your-")
    ):
        return GeminiEmbeddingProvider(api_key=resolved_key, model=resolved_model)

    return HashEmbeddingProvider()
