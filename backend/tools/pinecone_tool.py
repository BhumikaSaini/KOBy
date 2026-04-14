from __future__ import annotations

import logging
from typing import Any, Type

from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

from backend.rag.pipeline import compute_confidence, retrieve

logger = logging.getLogger(__name__)


# Input schema


class _PineconeQueryInput(BaseModel):
    """Validated input schema for :class:`PineconeTool`.

    Attributes:
        query: Natural-language question or symptom description to search for
            in the Kubernetes troubleshooting knowledge base.
        top_k: Maximum number of chunks to return.  Callers may lower this to
            reduce token consumption or raise it for broader coverage.  Pinecone
            free-tier has no meaningful limit at this scale.
    """

    query: str = Field(
        ...,
        description=(
            "Natural-language query describing the Kubernetes symptom or "
            "issue to look up in the knowledge base."
        ),
        min_length=1,
    )
    top_k: int = Field(
        default=5,
        description="Number of knowledge-base chunks to return (default 5).",
        ge=1,
        le=20,
    )


# Tool


class PineconeTool(BaseTool):
    """Search the Kubernetes troubleshooting knowledge base stored in Pinecone.

    This tool executes a semantic similarity search against the project's
    Pinecone vector index.  The index is populated by
    ``scripts/ingest_knowledge_base.py`` from the Markdown files in
    ``knowledge_base/`` — one document per common Kubernetes failure pattern.

    Input  (via :class:`_PineconeQueryInput`):
        ``query``  — natural-language symptom description or diagnostic question.
        ``top_k``  — number of chunks to retrieve (default 5, max 20).

    Output (dict):
        ``chunks``     — list of chunk dicts, each with keys:
                         ``content`` (str), ``metadata`` (dict),
                         ``score`` (float 0.0–1.0).  Sorted by descending score.
        ``confidence`` — scalar float (mean of chunk scores, 0.0–1.0).
                         The RAG Agent uses this to decide whether to
                         reformulate the query or accept the results.

    Example result::

        {
            "chunks": [
                {
                    "content": "CrashLoopBackOff occurs when ...",
                    "metadata": {
                        "source_file": "crashloopbackoff.md",
                        "section":     "Common causes",
                        "issue_name":  "CrashLoopBackOff",
                    },
                    "score": 0.91,
                },
                ...
            ],
            "confidence": 0.87,
        }
    """

    name: str = "pinecone_query"
    description: str = (
        "Search the Kubernetes troubleshooting knowledge base. "
        "Use this tool to look up symptoms, root causes, and remediation "
        "steps for known Kubernetes failure patterns (e.g. CrashLoopBackOff, "
        "OOMKilled, ImagePullBackOff, PVC binding failures, node NotReady). "
        "Input: a natural-language query describing the observed symptoms or "
        "the specific topic to research. "
        "Output: a dict with 'chunks' (list of matching knowledge-base excerpts "
        "with content, metadata, and similarity score) and 'confidence' (mean "
        "similarity score across all returned chunks, 0.0–1.0). "
        "If confidence is low, reformulate the query and try again."
    )
    args_schema: Type[BaseModel] = _PineconeQueryInput

    def _run(
        self,
        query: str,
        top_k: int = 5,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Execute a Pinecone similarity search and return chunks + confidence.

        Args:
            query: Natural-language symptom description or diagnostic question.
            top_k: Number of chunks to return.
            **kwargs: Ignored — present to satisfy BaseTool variance.

        Returns:
            A dict with two keys:
            ``"chunks"`` — list of dicts (content, metadata, score), sorted
            by descending score.
            ``"confidence"`` — float mean similarity score (0.0–1.0).
        """
        logger.debug("PineconeTool._run query=%r top_k=%d", query[:80], top_k)

        chunks = retrieve(query=query, top_k=top_k)
        confidence = compute_confidence(chunks)

        logger.debug(
            "PineconeTool._run → %d chunks confidence=%.3f",
            len(chunks),
            confidence,
        )

        return {
            "chunks": chunks,
            "confidence": confidence,
        }

    async def _arun(
        self,
        query: str,
        top_k: int = 5,
        **kwargs: Any,
    ) -> dict[str, Any]:
        """Async passthrough — delegates to the synchronous implementation.

        Pinecone's LangChain integration is synchronous; running it in an
        async context is safe because the I/O cost is in a thread pool managed
        by the LangChain runtime.  For production workloads, replace with a
        true async Pinecone client when available.

        Args:
            query: Natural-language symptom description or diagnostic question.
            top_k: Number of chunks to return.
            **kwargs: Ignored.

        Returns:
            Same structure as :meth:`_run`.
        """
        return self._run(query=query, top_k=top_k, **kwargs)
