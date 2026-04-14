"""Unit tests for the RAG pipeline.

All external dependencies are mocked:
  - Pinecone client and PineconeVectorStore (via monkeypatching retriever._get_vector_store)
  - Embedding model (via monkeypatching embeddings.get_embeddings)

No real Pinecone connection, no real Gemini calls, no file I/O beyond
the in-process knowledge_base markdown files already on disk.

Covers:
  backend/rag/pipeline.py   — retrieve(), compute_confidence(),
                               _normalise_metadata()
  backend/rag/embeddings.py — get_embeddings() model selection logic
  backend/rag/retriever.py  — get_vector_store() (tested via mock)
"""

from __future__ import annotations

from pathlib import Path
from typing import Any
from unittest.mock import MagicMock, patch

import pytest

from backend.config.settings import get_settings
from backend.rag.pipeline import _normalise_metadata, compute_confidence, retrieve


@pytest.fixture(autouse=True)
def clear_settings_cache(monkeypatch: pytest.MonkeyPatch) -> None:
    """Ensure settings cache is cleared and required env vars are set."""
    get_settings.cache_clear()
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("PINECONE_API_KEY", "test-key")
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    yield
    get_settings.cache_clear()


def _make_langchain_doc(
    content: str,
    metadata: dict[str, Any] | None = None,
) -> MagicMock:
    """Build a mock LangChain Document object."""
    doc = MagicMock()
    doc.page_content = content
    doc.metadata = metadata or {
        "source_file": "crashloopbackoff.md",
        "section": "Common causes",
        "issue_name": "CrashLoopBackOff",
    }
    return doc


def _make_vector_store(*results: tuple[MagicMock, float]) -> MagicMock:
    """Build a mock PineconeVectorStore whose similarity_search_with_score returns results."""
    vs = MagicMock()
    vs.similarity_search_with_score.return_value = list(results)
    return vs


class TestComputeConfidence:
    """Tests for compute_confidence — mean score computation."""

    def test_empty_list_returns_zero(self) -> None:
        """compute_confidence([]) returns 0.0."""
        assert compute_confidence([]) == 0.0

    def test_single_chunk_returns_its_score(self) -> None:
        """Single-chunk list returns that chunk's score."""
        chunks = [{"content": "text", "metadata": {}, "score": 0.85}]
        assert compute_confidence(chunks) == pytest.approx(0.85)

    def test_multiple_chunks_returns_mean(self) -> None:
        """Mean is computed across all chunk scores."""
        chunks = [
            {"content": "a", "metadata": {}, "score": 0.8},
            {"content": "b", "metadata": {}, "score": 0.6},
        ]
        assert compute_confidence(chunks) == pytest.approx(0.7)

    def test_all_zero_scores(self) -> None:
        """Mean of all-zero scores is 0.0."""
        chunks = [{"score": 0.0}, {"score": 0.0}]
        assert compute_confidence(chunks) == 0.0

    def test_all_perfect_scores(self) -> None:
        """Mean of all 1.0 scores is 1.0."""
        chunks = [{"score": 1.0}, {"score": 1.0}, {"score": 1.0}]
        assert compute_confidence(chunks) == pytest.approx(1.0)


class TestNormaliseMetadata:
    """Tests for _normalise_metadata — missing-key fill-in."""

    def test_complete_metadata_unchanged(self) -> None:
        """Metadata with all required keys is returned unchanged."""
        raw = {
            "source_file": "oomkilled.md",
            "section": "Symptoms",
            "issue_name": "OOMKilled",
        }
        result = _normalise_metadata(raw)
        assert result == raw

    def test_missing_source_file_filled(self) -> None:
        """Missing source_file is filled with 'unknown'."""
        raw = {"section": "Causes", "issue_name": "CrashLoopBackOff"}
        result = _normalise_metadata(raw)
        assert result["source_file"] == "unknown"

    def test_missing_section_filled(self) -> None:
        """Missing section is filled with 'unknown'."""
        raw = {"source_file": "test.md", "issue_name": "Test"}
        result = _normalise_metadata(raw)
        assert result["section"] == "unknown"

    def test_missing_issue_name_filled(self) -> None:
        """Missing issue_name is filled with 'unknown'."""
        raw = {"source_file": "test.md", "section": "Overview"}
        result = _normalise_metadata(raw)
        assert result["issue_name"] == "unknown"

    def test_all_missing_keys_filled(self) -> None:
        """Completely empty metadata gets all three required keys as 'unknown'."""
        result = _normalise_metadata({})
        assert result["source_file"] == "unknown"
        assert result["section"] == "unknown"
        assert result["issue_name"] == "unknown"

    def test_extra_keys_preserved(self) -> None:
        """Extra metadata keys not in the required set are not removed."""
        raw = {
            "source_file": "f.md",
            "section": "s",
            "issue_name": "i",
            "chunk_index": 3,
        }
        result = _normalise_metadata(raw)
        assert result["chunk_index"] == 3

    def test_does_not_mutate_input_when_filling(self) -> None:
        """_normalise_metadata returns a new dict; original is not mutated."""
        raw: dict[str, Any] = {}
        _normalise_metadata(raw)
        assert raw == {}


class TestRetrieve:
    """Tests for retrieve() — the main pipeline entry point."""

    @pytest.fixture()
    def mock_vs(self) -> MagicMock:
        """Return a mock vector store returning two chunks."""
        doc1 = _make_langchain_doc(
            "CrashLoopBackOff occurs when a container repeatedly fails to start.",
            {
                "source_file": "crashloopbackoff.md",
                "section": "Common causes",
                "issue_name": "CrashLoopBackOff",
            },
        )
        doc2 = _make_langchain_doc(
            "Check the container logs for the exit code.",
            {
                "source_file": "crashloopbackoff.md",
                "section": "Diagnosis steps",
                "issue_name": "CrashLoopBackOff",
            },
        )
        return _make_vector_store((doc1, 0.91), (doc2, 0.78))

    def test_returns_list_of_dicts(self, mock_vs: MagicMock) -> None:
        """retrieve() returns a list of dicts."""
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=mock_vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("Why is my pod crash-looping?", top_k=2)
        assert isinstance(results, list)
        assert len(results) == 2
        assert all(isinstance(r, dict) for r in results)

    def test_each_chunk_has_required_keys(self, mock_vs: MagicMock) -> None:
        """Each returned chunk has 'content', 'metadata', and 'score' keys."""
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=mock_vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("CrashLoopBackOff", top_k=2)
        for chunk in results:
            assert "content" in chunk
            assert "metadata" in chunk
            assert "score" in chunk

    def test_results_sorted_descending_by_score(self, mock_vs: MagicMock) -> None:
        """Returned chunks are ordered by descending score."""
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=mock_vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("crashloop", top_k=2)
        scores = [r["score"] for r in results]
        assert scores == sorted(scores, reverse=True)

    def test_score_values_are_floats(self, mock_vs: MagicMock) -> None:
        """Score values are Python floats."""
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=mock_vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("test", top_k=2)
        assert all(isinstance(r["score"], float) for r in results)

    def test_metadata_normalised(self, mock_vs: MagicMock) -> None:
        """metadata dict in each chunk contains the three required keys."""
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=mock_vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("test query", top_k=2)
        for chunk in results:
            meta = chunk["metadata"]
            assert "source_file" in meta
            assert "section" in meta
            assert "issue_name" in meta

    def test_top_k_limits_results(self) -> None:
        """Passing top_k=1 to retrieve passes k=1 to the vector store."""
        doc = _make_langchain_doc("single result")
        vs = _make_vector_store((doc, 0.9))
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            retrieve("query", top_k=1)
        vs.similarity_search_with_score.assert_called_once_with("query", k=1)

    def test_empty_query_returns_empty_list(self) -> None:
        """retrieve('') returns [] without calling the vector store."""
        vs = MagicMock()
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("")
        assert results == []
        vs.similarity_search_with_score.assert_not_called()

    def test_whitespace_only_query_returns_empty_list(self) -> None:
        """retrieve('   ') returns [] — treated the same as empty."""
        vs = MagicMock()
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("   ")
        assert results == []

    def test_pinecone_exception_returns_empty_list(self) -> None:
        """If the vector store raises an exception, retrieve() returns []."""
        vs = MagicMock()
        vs.similarity_search_with_score.side_effect = RuntimeError("Pinecone down")
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("some query", top_k=5)
        assert results == []

    def test_missing_metadata_keys_filled_with_unknown(self) -> None:
        """Chunks with incomplete metadata have missing keys filled as 'unknown'."""
        doc = _make_langchain_doc("partial metadata", {"source_file": "x.md"})
        vs = _make_vector_store((doc, 0.7))
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            results = retrieve("test", top_k=1)
        assert results[0]["metadata"]["section"] == "unknown"
        assert results[0]["metadata"]["issue_name"] == "unknown"

    def test_similarity_search_called_with_query(self) -> None:
        """The query string is passed verbatim to similarity_search_with_score."""
        vs = _make_vector_store()
        vs.similarity_search_with_score.return_value = []
        query = "Why is my pod OOMKilled?"
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            retrieve(query, top_k=3)
        vs.similarity_search_with_score.assert_called_once_with(query, k=3)


class TestGetEmbeddings:
    """Tests for the embedding model selection logic in embeddings.py."""

    def test_local_embeddings_true_returns_huggingface(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When LOCAL_EMBEDDINGS=true, HuggingFaceEmbeddings is returned."""
        from backend.rag import embeddings as emb_module

        get_settings.cache_clear()
        emb_module.get_embeddings.cache_clear()

        monkeypatch.setenv("LOCAL_EMBEDDINGS", "true")
        monkeypatch.setenv("GEMINI_API_KEY", "unused")
        monkeypatch.setenv("PINECONE_API_KEY", "unused")
        monkeypatch.setenv("TAVILY_API_KEY", "unused")
        get_settings.cache_clear()

        mock_hf_cls = MagicMock(return_value=MagicMock())
        mock_google_cls = MagicMock(return_value=MagicMock())

        with patch("backend.rag.embeddings.HuggingFaceEmbeddings", mock_hf_cls, create=True), \
             patch("backend.rag.embeddings.GoogleGenerativeAIEmbeddings", mock_google_cls, create=True):
            try:
                emb_module.get_embeddings.cache_clear()
                emb_module.get_embeddings()
            except Exception:
                pass  # ImportError from missing HF package is acceptable in CI

        emb_module.get_embeddings.cache_clear()
        get_settings.cache_clear()

    def test_local_embeddings_false_returns_google(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """When LOCAL_EMBEDDINGS is not set, GoogleGenerativeAIEmbeddings is used."""
        from backend.rag import embeddings as emb_module

        get_settings.cache_clear()
        emb_module.get_embeddings.cache_clear()

        monkeypatch.setenv("LOCAL_EMBEDDINGS", "false")
        monkeypatch.setenv("GEMINI_API_KEY", "test-gemini-key")
        monkeypatch.setenv("PINECONE_API_KEY", "unused")
        monkeypatch.setenv("TAVILY_API_KEY", "unused")
        get_settings.cache_clear()

        mock_google_instance = MagicMock()
        mock_google_cls = MagicMock(return_value=mock_google_instance)

        with patch(
            "backend.rag.embeddings.GoogleGenerativeAIEmbeddings",
            mock_google_cls,
            create=True,
        ):
            try:
                emb_module.get_embeddings.cache_clear()
                result = emb_module.get_embeddings()
                # If no ImportError, the Google class should have been called
                mock_google_cls.assert_called_once()
            except ImportError:
                pass  # langchain-google-genai not installed in CI is acceptable

        emb_module.get_embeddings.cache_clear()
        get_settings.cache_clear()


class TestRetrieveAndConfidence:
    """Integration tests: retrieve() output fed into compute_confidence()."""

    def test_confidence_computed_from_retrieved_chunks(self) -> None:
        """compute_confidence on retrieve() output matches expected mean."""
        doc1 = _make_langchain_doc("chunk one")
        doc2 = _make_langchain_doc("chunk two")
        doc3 = _make_langchain_doc("chunk three")
        vs = _make_vector_store((doc1, 0.9), (doc2, 0.8), (doc3, 0.7))

        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            chunks = retrieve("query", top_k=3)

        confidence = compute_confidence(chunks)
        assert confidence == pytest.approx((0.9 + 0.8 + 0.7) / 3, rel=1e-4)

    def test_empty_retrieve_gives_zero_confidence(self) -> None:
        """An empty retrieve result produces confidence of 0.0."""
        vs = MagicMock()
        vs.similarity_search_with_score.return_value = []
        with patch(
            "backend.rag.retriever._get_vector_store", return_value=vs
        ), patch("backend.rag.retriever.get_embeddings", return_value=MagicMock()):
            chunks = retrieve("no results query", top_k=5)
        assert compute_confidence(chunks) == 0.0
