"""Embedding model factory.

Two back-ends, selected by LOCAL_EMBEDDINGS env var:
  - Production (default): Google text-embedding-004 via the v1 REST API
    using httpx directly. 768-dimensional vectors. We bypass langchain-google-genai
    because it routes embeddings through gRPC to v1beta where text-embedding-004
    returns 404.
  - Dev/offline: sentence-transformers/all-MiniLM-L6-v2 via HuggingFaceEmbeddings.
    384-dimensional vectors, no API keys needed.
"""
from __future__ import annotations

import logging
from functools import lru_cache
from typing import List

import httpx
from langchain_core.embeddings import Embeddings

from backend.config.settings import get_settings

logger = logging.getLogger(__name__)


_EMBED_URL = (
    "https://generativelanguage.googleapis.com"
    "/v1beta/models/text-embedding-004:batchEmbedContents"
)


class _GoogleRestEmbeddings(Embeddings):
    """LangChain Embeddings wrapper around the Google v1 REST API.

    Calls ``batchEmbedContents`` on the v1 endpoint directly via
    ``httpx``.  Produces 768-dimensional vectors.

    Args:
        api_key: Google AI Studio API key (value of GEMINI_API_KEY).
    """

    def __init__(self, api_key: str) -> None:
        self._api_key = api_key

    def embed_documents(self, texts: List[str]) -> List[List[float]]:
        """Embed a batch of documents using RETRIEVAL_DOCUMENT task type."""
        requests = [
            {
                "model": "models/text-embedding-004",
                "content": {"parts": [{"text": t}]},
                "taskType": "RETRIEVAL_DOCUMENT",
            }
            for t in texts
        ]
        response = httpx.post(
            _EMBED_URL,
            params={"key": self._api_key},
            json={"requests": requests},
            timeout=60.0,
        )
        response.raise_for_status()
        return [item["values"] for item in response.json()["embeddings"]]

    def embed_query(self, text: str) -> List[float]:
        """Embed a single query string using RETRIEVAL_QUERY task type."""
        response = httpx.post(
            _EMBED_URL,
            params={"key": self._api_key},
            json={
                "requests": [
                    {
                        "model": "models/text-embedding-004",
                        "content": {"parts": [{"text": text}]},
                        "taskType": "RETRIEVAL_QUERY",
                    }
                ]
            },
            timeout=60.0,
        )
        response.raise_for_status()
        return response.json()["embeddings"][0]["values"]


@lru_cache(maxsize=1)
def get_embeddings() -> Embeddings:
    """Return the active embedding model as a cached singleton.

    LOCAL_EMBEDDINGS=false (default) → _GoogleRestEmbeddings (768 dims)
    LOCAL_EMBEDDINGS=true → HuggingFaceEmbeddings/MiniLM (384 dims)

    Call get_embeddings.cache_clear() in tests to force re-initialisation.
    """
    settings = get_settings()

    if settings.local_embeddings:
        return _build_local_embeddings()
    return _build_google_embeddings()


def _build_google_embeddings() -> Embeddings:
    settings = get_settings()
    logger.info("Initialising Google text-embedding-004 via v1 REST (prod mode)")
    return _GoogleRestEmbeddings(api_key=settings.groq_api_key)


def _build_local_embeddings() -> Embeddings:
    try:
        from langchain_community.embeddings import HuggingFaceEmbeddings
    except ImportError as exc:
        raise ImportError(
            "langchain-community and sentence-transformers are required for "
            "local embeddings.  Run: pip install langchain-community "
            "sentence-transformers"
        ) from exc

    logger.info(
        "Initialising sentence-transformers/all-MiniLM-L6-v2 (dev/offline mode)"
    )
    return HuggingFaceEmbeddings(
        model_name="sentence-transformers/all-MiniLM-L6-v2",
        encode_kwargs={"normalize_embeddings": True},
    )


def get_embedding_dimension() -> int:
    """Return 768 for Google text-embedding-004, 384 for local MiniLM."""
    settings = get_settings()
    return 384 if settings.local_embeddings else 768
