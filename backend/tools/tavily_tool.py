from __future__ import annotations

import logging
from typing import Any, Type

from langchain_community.tools.tavily_search import TavilySearchResults
from langchain_core.tools import BaseTool
from pydantic import BaseModel, Field

logger = logging.getLogger(__name__)

# Number of results requested from Tavily per call.
_MAX_RESULTS: int = 5


# Input schema


class _TavilySearchInput(BaseModel):
    """Validated input schema for :class:`TavilyTool`.

    Attributes:
        query: Search query string to send to Tavily.
    """

    query: str = Field(
        ...,
        description="Web search query string.",
        min_length=1,
    )


# Tool


class TavilyTool(BaseTool):
    """Search the web for Kubernetes troubleshooting information via Tavily.

    This tool wraps :class:`TavilySearchResults` and returns normalised
    result dicts.  It is invoked by the Web Search Agent when RAG confidence
    is below the supervisor-configured threshold, providing access to recent
    blog posts, GitHub issues, official documentation, and Stack Overflow
    threads not yet in the knowledge base.

    Input (via :class:`_TavilySearchInput`):
        ``query`` — a natural-language web search query.

    Output:
        A list of result dicts, each with keys:
        ``title``   (str)   — page title (empty string if unavailable).
        ``url``     (str)   — page URL.
        ``content`` (str)   — excerpt / snippet from the page.
        ``score``   (float) — relevance score returned by Tavily (0.0–1.0).

    Results are ordered by descending relevance score.

    Example result::

        [
            {
                "title":   "Debugging CrashLoopBackOff in Kubernetes — Medium",
                "url":     "https://medium.com/...",
                "content": "CrashLoopBackOff typically indicates ...",
                "score":   0.94,
            },
            ...
        ]
    """

    name: str = "tavily_search"
    description: str = (
        "Search the web for Kubernetes troubleshooting information. "
        "Use this tool when the knowledge base does not contain sufficient "
        "information for the current symptoms (i.e. RAG confidence is low). "
        "Input: a natural-language web search query targeting the specific "
        "Kubernetes error, component, or configuration topic. "
        "Output: a list of result dicts, each with 'title', 'url', 'content', "
        "and 'score' keys.  Evaluate results for actionability and relevance "
        "before surfacing them to the supervisor.  Reformulate the query and "
        "retry if results are not sufficiently specific."
    )
    args_schema: Type[BaseModel] = _TavilySearchInput

    # Internal Tavily client — initialised lazily on first call so that
    # TAVILY_API_KEY does not need to be present at import time (e.g. during
    # unit-test collection without secrets).
    _tavily_client: TavilySearchResults | None = None

    def _get_client(self) -> TavilySearchResults:
        """Return (or lazily initialise) the Tavily client.

        Returns:
            A :class:`TavilySearchResults` instance configured with
            ``max_results=5``.
        """
        if self._tavily_client is None:
            object.__setattr__(
                self,
                "_tavily_client",
                TavilySearchResults(max_results=_MAX_RESULTS),
            )
        return self._tavily_client  # type: ignore[return-value]

    def _run(
        self,
        query: str,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """Execute a Tavily web search and return normalised results.

        Args:
            query: Web search query string.
            **kwargs: Ignored — present to satisfy BaseTool variance.

        Returns:
            List of result dicts with keys ``title``, ``url``, ``content``,
            ``score``.  Sorted by descending score.  Returns an empty list if
            Tavily returns no results or an error occurs.
        """
        logger.debug("TavilyTool._run query=%r", query[:120])

        client = self._get_client()

        try:
            raw_results: list[dict[str, Any]] = client.invoke(query)
        except Exception:
            logger.exception("Tavily search failed for query: %r", query[:120])
            return []

        if not isinstance(raw_results, list):
            logger.warning(
                "TavilyTool: unexpected response type %s — returning []",
                type(raw_results).__name__,
            )
            return []

        normalised = [_normalise_result(r) for r in raw_results]

        # Sort descending by score (Tavily typically returns sorted results, but enforce).
        normalised.sort(key=lambda r: r["score"], reverse=True)

        logger.debug("TavilyTool._run → %d results", len(normalised))
        return normalised

    async def _arun(
        self,
        query: str,
        **kwargs: Any,
    ) -> list[dict[str, Any]]:
        """Async passthrough — delegates to the synchronous implementation.

        :class:`TavilySearchResults` provides an async implementation; this
        wrapper uses the sync path for simplicity.  Replace with
        ``client.ainvoke`` when true async throughput matters.

        Args:
            query: Web search query string.
            **kwargs: Ignored.

        Returns:
            Same structure as :meth:`_run`.
        """
        return self._run(query=query, **kwargs)


# Helpers


def _normalise_result(raw: dict[str, Any]) -> dict[str, Any]:
    """Normalise a single Tavily result dict into the canonical schema.

    Tavily's raw response uses varying key names across API versions.  This
    function maps the known variants to the stable schema used by agents.

    Args:
        raw: A single result dict as returned by :class:`TavilySearchResults`.

    Returns:
        Dict with keys ``title`` (str), ``url`` (str), ``content`` (str),
        ``score`` (float).  Missing fields default to empty strings / 0.0.
    """
    # Tavily uses "url" in current versions; guard against alternatives.
    url: str = (
        raw.get("url")
        or raw.get("link")
        or raw.get("href")
        or ""
    )

    # Tavily may return "content" or "snippet" depending on the response mode.
    content: str = (
        raw.get("content")
        or raw.get("snippet")
        or raw.get("description")
        or ""
    )

    title: str = raw.get("title") or raw.get("name") or ""

    # Score may be "score", "relevance_score", or absent.
    raw_score = raw.get("score") or raw.get("relevance_score") or 0.0
    try:
        score = float(raw_score)
    except (TypeError, ValueError):
        score = 0.0

    return {
        "title": str(title),
        "url": str(url),
        "content": str(content),
        "score": score,
    }
