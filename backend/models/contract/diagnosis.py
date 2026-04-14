"""Pydantic contracts for the Diagnosis team.

These models form the data boundary between the Orchestrator and the
Diagnosis Supervisor subgraph:

- The Orchestrator constructs a DiagnosisRequest and passes it in.
- The Diagnosis Supervisor returns a DiagnosisResult (with embedded
  QualityAssessment) which the Orchestrator's quality gate evaluates.
- DiagnosisStrategy is an internal contract produced by
  diagnosis_supervisor_plan and consumed by rag_agent / web_search_agent.

Allowed imports: only from within models/ (models/ must stay a leaf).
"""

from __future__ import annotations

from pydantic import BaseModel, Field

from backend.models.contract.shared import QualityAssessment


class DiagnosisRequest(BaseModel):
    """Input contract sent from the Orchestrator to the Diagnosis subgraph.

    The Orchestrator constructs this from OrchestratorState on the first
    attempt and enriches retry_context on subsequent attempts so the
    Diagnosis Supervisor knows what gaps to address.

    Attributes:
        symptoms: Free-text description of the observed cluster problem,
            as entered by the user or passed in the trigger request.
        initial_cluster_info: Optional preliminary cluster information
            captured before diagnosis begins (e.g. from a fast read tool).
            None on re-runs where full inspection already happened.
        retry_context: List of gap descriptions from a previous failed
            DiagnosisResult.  Empty on the first attempt.
    """

    symptoms: str
    initial_cluster_info: str | None = None
    retry_context: list[str] = Field(default_factory=list)


class DiagnosisStrategy(BaseModel):
    """Internal strategy plan produced by diagnosis_supervisor_plan.

    The Diagnosis Supervisor's planning node generates this after reviewing
    the cluster snapshot from the Cluster Inspector.  It drives the queries
    sent to the RAG Agent and (conditionally) the Web Search Agent.

    Attributes:
        rag_queries: Ordered list of natural-language queries to issue
            against the Pinecone knowledge base.
        tavily_queries: Ordered list of web search queries, used only if
            RAG confidence falls below confidence_threshold.
        cluster_resources_to_inspect: List of resource identifiers the
            Cluster Inspector should prioritise (e.g. "pod/my-app-xyz").
        confidence_threshold: Minimum RAG confidence score below which
            the web search agent is invoked.  Range 0.0–1.0.
    """

    rag_queries: list[str] = Field(min_length=1)
    tavily_queries: list[str] = Field(default_factory=list)
    cluster_resources_to_inspect: list[str] = Field(default_factory=list)
    confidence_threshold: float = Field(default=0.7, ge=0.0, le=1.0)


class DiagnosisResult(BaseModel):
    """Output contract returned by the Diagnosis subgraph to the Orchestrator.

    The Orchestrator's check_diagnosis_quality node evaluates this model to
    decide whether to proceed to patching or retry diagnosis.

    Attributes:
        diagnosis: Concise human-readable diagnosis of the root cause.
        confidence: Overall confidence in the diagnosis, 0.0–1.0.
        evidence: List of supporting evidence items (log lines, event
            messages, resource states) that justify the diagnosis.
        gaps: Remaining unknowns or unanswered questions.  Empty when
            quality_assessment.passed is True.
        quality_assessment: Self-validation result from the Diagnosis
            Supervisor's self_validate_diagnosis node.
    """

    diagnosis: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence: list[str] = Field(default_factory=list)
    gaps: list[str] = Field(default_factory=list)
    quality_assessment: QualityAssessment
