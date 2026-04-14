"""RAG query pipeline.

Single public entry point: ``retrieve(query, top_k)`` which executes the
full retrieval flow:

  1. Receive natural-language query string
  2. Embed the query via ``get_embeddings()``
  3. Run similarity search against the Pinecone index via ``get_vector_store()``
  4. Return ranked chunks with confidence score

Returned list schema (each element is a plain ``dict``)::

    {
        "content" : str,          # chunk text
        "metadata": {
            "source_file": str,   # e.g. "crashloopbackoff.md"
            "section"    : str,   # e.g. "Common causes"
            "issue_name" : str,   # e.g. "CrashLoopBackOff"
        },
        "score"   : float,        # cosine similarity, 0.0–1.0
    }

``confidence`` is derived as the mean of all returned ``score`` values so
callers (RAG Agent, evals) can apply a threshold in one place.

Allowed imports: config/ only.
"""

from __future__ import annotations

import logging
from typing import Any

from backend.rag.retriever import get_vector_store

logger = logging.getLogger(__name__)

# Keys expected in every chunk's metadata dict.
_REQUIRED_METADATA_KEYS: tuple[str, ...] = ("source_file", "section", "issue_name")


def retrieve(
    query: str,
    top_k: int = 5,
) -> list[dict[str, Any]]:
    """Run similarity search and return ranked chunks with scores.

    Queries the Pinecone index via ``get_vector_store()``, normalises the
    metadata, and returns a list of chunk dicts sorted by descending score.

    Args:
        query: Natural-language question or symptom description to embed and
            search against.
        top_k: Number of chunks to return.  Defaults to 5.

    Returns:
        A list of at most ``top_k`` dicts, each with keys:
        ``"content"``, ``"metadata"``, and ``"score"``.
        The list is ordered by descending ``score``.
        Returns an empty list if the vector store is unreachable or the index
        is empty.
    """
    if not query or not query.strip():
        logger.warning("retrieve() called with empty query — returning []")
        return []

    try:
        vector_store = get_vector_store()
        raw_results = vector_store.similarity_search_with_score(query, k=top_k)
    except Exception:
        logger.exception("Pinecone similarity search failed for query: %r", query)
        return []

    chunks: list[dict[str, Any]] = []
    for doc, score in raw_results:
        metadata = _normalise_metadata(doc.metadata)
        chunks.append(
            {
                "content": doc.page_content,
                "metadata": metadata,
                "score": float(score),
            }
        )

    # Sort descending by score (Pinecone may already return sorted, but enforce)
    chunks.sort(key=lambda c: c["score"], reverse=True)

    logger.debug(
        "retrieve() query=%r top_k=%d → %d chunks (confidence=%.3f)",
        query[:80],
        top_k,
        len(chunks),
        compute_confidence(chunks),
    )
    return chunks


def compute_confidence(chunks: list[dict[str, Any]]) -> float:
    """Compute a scalar confidence score from a list of retrieved chunks.

    Defined as the arithmetic mean of the individual chunk scores.
    Returns ``0.0`` for an empty list.

    Args:
        chunks: Output of ``retrieve()`` — each element must have a
            ``"score"`` key with a float value.

    Returns:
        Mean similarity score in the range [0.0, 1.0].
    """
    if not chunks:
        return 0.0
    return sum(c["score"] for c in chunks) / len(chunks)


def _normalise_metadata(raw: dict[str, Any]) -> dict[str, Any]:
    """Ensure all required metadata keys are present in a chunk's metadata.

    Missing keys are filled with ``"unknown"`` so downstream callers never
    encounter ``KeyError``.

    Args:
        raw: Raw metadata dict from the LangChain ``Document``.

    Returns:
        Metadata dict guaranteed to contain ``source_file``, ``section``, and
        ``issue_name``.
    """
    normalised = dict(raw)
    for key in _REQUIRED_METADATA_KEYS:
        if key not in normalised:
            normalised[key] = "unknown"
    return normalised
