"""RAG pipeline package.

Exports the three primary entry points used by the rest of the codebase:
- ``get_embeddings`` — returns the active embedding model (prod or dev)
- ``get_retriever``  — returns a configured PineconeVectorStore retriever
- ``retrieve``       — the main query function used by agents and evals

Allowed imports: config/ only.  Must NOT import from agents/ or tools/.
"""

from backend.rag.embeddings import get_embeddings
from backend.rag.pipeline import retrieve
from backend.rag.retriever import get_retriever

__all__ = ["get_embeddings", "get_retriever", "retrieve"]
