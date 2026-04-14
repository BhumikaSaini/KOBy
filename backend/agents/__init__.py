"""Agents package for KOBy.

Contains three compiled LangGraph subgraphs:
  - diagnosis_team: Cluster Inspector + RAG/Web Search + Diagnosis Supervisor
  - patching_team:  Patch Supervisor + Patch Executor + Patch Validator
  - orchestrator:   Top-level coordinator that calls the two subgraphs

Module dependency rule: agents/ may import from prompts/, models/, tools/,
mcp/client, and config/ only.  It must NOT import from api/ or mcp/server.
"""
