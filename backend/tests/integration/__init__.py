"""Integration tests for the KOBy backend.

Tests in this package exercise the full agent pipeline end-to-end,
including real LLM calls (Gemini 2.0 Flash) and in-memory cluster
state, with external services (MCP subprocess, Pinecone, Tavily)
replaced by fast in-process mocks.

Running the suite
-----------------
::

    pytest backend/tests/integration/ -v

Requirements
------------
- ``GEMINI_API_KEY`` must be set in the environment.
- No other external API keys are required; Pinecone and Tavily are mocked.
"""
