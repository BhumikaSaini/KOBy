"""LangChain tool wrappers for KOBy agents.

Exports the two agent-facing tools:

* :class:`PineconeTool`  — searches the Kubernetes troubleshooting knowledge
  base stored in Pinecone via :func:`backend.rag.pipeline.retrieve`.
* :class:`TavilyTool`    — thin wrapper around :class:`TavilySearchResults`
  that normalises results into a consistent dict schema.

Both tools are compatible with LangChain's ``create_react_agent`` and any
other LangChain / LangGraph construct that accepts :class:`~langchain_core.tools.BaseTool`
instances.

Allowed imports: rag/, config/ only.
"""

from backend.tools.pinecone_tool import PineconeTool
from backend.tools.tavily_tool import TavilyTool

__all__: list[str] = [
    "PineconeTool",
    "TavilyTool",
]
