"""Pinecone vector store retriever.

Connects to the Pinecone index specified in ``Settings`` and wraps it as a
LangChain ``VectorStoreRetriever``.  The ``PineconeVectorStore`` instance is
cached so the Pinecone connection is established only once per process.

The retriever is the canonical way to run similarity search in KOBy.
``pipeline.py`` calls ``get_retriever()`` and then invokes
``similarity_search_with_score`` directly for fine-grained control over the
returned chunks and their scores.

Allowed imports: config/ only.
"""

from __future__ import annotations

import logging
from functools import lru_cache

from langchain_core.vectorstores import VectorStoreRetriever

from backend.config.settings import get_settings
from backend.rag.embeddings import get_embeddings

logger = logging.getLogger(__name__)

# Default number of documents returned per query.
_DEFAULT_TOP_K: int = 5


@lru_cache(maxsize=1)
def _get_vector_store():  # type: ignore[return]
    """Build and cache the PineconeVectorStore instance.

    The store is initialised from the existing Pinecone index specified by
    ``PINECONE_INDEX_NAME`` and ``PINECONE_NAMESPACE`` env vars.
    The index must already exist (created by ``ingest_knowledge_base.py``).

    Returns:
        A ``PineconeVectorStore`` connected to the configured index.

    Raises:
        ImportError: If ``langchain-pinecone`` or ``pinecone`` is not installed.
        pinecone.exceptions.NotFoundException: If the index does not exist.
    """
    try:
        from langchain_pinecone import PineconeVectorStore
        from pinecone import Pinecone  # type: ignore[import-untyped]
    except ImportError as exc:
        raise ImportError(
            "langchain-pinecone and pinecone are required. "
            "Run: pip install langchain-pinecone pinecone-client"
        ) from exc

    settings = get_settings()
    embeddings = get_embeddings()

    logger.info(
        "Connecting to Pinecone index '%s' namespace '%s'",
        settings.pinecone_index_name,
        settings.pinecone_namespace,
    )

    pc = Pinecone(api_key=settings.pinecone_api_key)
    index = pc.Index(settings.pinecone_index_name)

    return PineconeVectorStore(
        index=index,
        embedding=embeddings,
        namespace=settings.pinecone_namespace,
    )


def get_retriever(top_k: int = _DEFAULT_TOP_K) -> VectorStoreRetriever:
    """Return a configured LangChain ``VectorStoreRetriever``.

    The retriever wraps the cached ``PineconeVectorStore`` and is ready for
    use in LangChain chains or agent tool wrappers.

    Args:
        top_k: Number of documents to retrieve per query.
            Defaults to ``_DEFAULT_TOP_K`` (5).

    Returns:
        A ``VectorStoreRetriever`` configured for similarity search.
    """
    vector_store = _get_vector_store()
    return vector_store.as_retriever(
        search_type="similarity",
        search_kwargs={"k": top_k},
    )


def get_vector_store():  # type: ignore[return]
    """Return the cached ``PineconeVectorStore`` for direct access.

    Callers that need ``similarity_search_with_score`` (e.g. ``pipeline.py``)
    should use this rather than going through the retriever interface.

    Returns:
        The cached ``PineconeVectorStore`` instance.
    """
    return _get_vector_store()
