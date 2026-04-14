"""LangGraph TypedDict state schemas for the three graphs in KOBy.

Each graph has its own state class so that information from inner
subgraphs does not leak upward (subgraph boundaries are information
barriers per the architectural principle).

State classes use TypedDict rather than Pydantic BaseModel because
LangGraph's state management requires TypedDict for its internal
reducer and checkpointing machinery.

Import order notes:
- All imports are from within backend/models/ — no other project modules.
- contract/ models are imported by path to keep the dependency explicit.
- Pydantic models stored inside TypedDict fields are treated as opaque
  values by LangGraph; type-checking is the caller's responsibility.

Allowed imports: only from within models/ (models/ must stay a leaf).
"""

from __future__ import annotations

from typing import TypedDict

from backend.models.contract.diagnosis import DiagnosisResult, DiagnosisStrategy
from backend.models.contract.patching import PatchPlan, ValidationResult
from backend.models.contract.shared import QualityAssessment, TodoItem
from backend.models.event import StatusEvent


class OrchestratorState(TypedDict):
    """Top-level graph state for the Orchestrator.

    Carries the full session lifecycle from trigger ingestion through to
    the final summary or failure surface.

    Fields:
        session_id: Unique identifier for this run, set by receive_trigger.
        symptoms: User-supplied description of the cluster problem.
        initial_cluster_info: Optional pre-flight cluster info gathered
            before the Diagnosis subgraph runs.  None initially.
        todo_file_path: Filesystem path to the per-session TODO JSON file
            written by create_todo.
        todo_items: In-memory mirror of the TODO list for quick field access.
        diagnosis_result: Populated after the Diagnosis subgraph completes.
            None until then.
        patch_plan: The approved PatchPlan returned by the Patching subgraph.
            None until HITL approval is confirmed.
        validation_result: ValidationResult from the Patch Validator.
            None until patching is complete.
        diagnosis_retries: Number of times the Diagnosis subgraph has been
            retried.  Max 2 per session.
        current_phase: Current lifecycle phase of the session.
            One of "diagnosing", "patching", "done", or "failed".
        failure_reason: Human-readable reason set when current_phase=="failed".
            None otherwise.
        events: Accumulated list of all SSE events emitted this session.
    """

    session_id: str
    symptoms: str
    initial_cluster_info: str | None
    todo_file_path: str
    todo_items: list[TodoItem]
    diagnosis_result: DiagnosisResult | None
    patch_plan: PatchPlan | None
    validation_result: ValidationResult | None
    diagnosis_retries: int
    current_phase: str
    failure_reason: str | None
    events: list[StatusEvent]


class DiagnosisSubgraphState(TypedDict):
    """State for the Diagnosis Supervisor subgraph.

    Scoped to a single diagnosis attempt.  All fields are reset when the
    Orchestrator retries diagnosis; retry_context carries the gaps from
    the previous attempt.

    Fields:
        session_id: Propagated from OrchestratorState for logging.
        symptoms: Propagated from OrchestratorState.
        retry_context: Gaps from a previous failed DiagnosisResult.
            Empty list on the first attempt.
        cluster_snapshot: Raw cluster data assembled by the Cluster Inspector.
            Stored as a dict to avoid coupling to MCP schema at the model layer.
            None until cluster_inspector completes.
        diagnosis_strategy: Query plan produced by diagnosis_supervisor_plan.
            None until that node runs.
        rag_results: Chunks returned by the RAG Agent.  Each entry is a dict
            with at minimum {"content": str, "metadata": dict}.
            None until rag_agent completes.
        rag_confidence: Scalar confidence score assigned by the RAG Agent.
            None until rag_agent completes.
        web_search_results: Results from the Web Search Agent.  Each entry
            is a dict with {"title": str, "url": str, "content": str}.
            None if web search was not invoked (RAG confidence was sufficient).
        diagnosis_result: Final output of this subgraph, populated by
            diagnosis_supervisor_synthesize.  None until then.
        quality_assessment: Self-validation output from self_validate_diagnosis.
            None until that node runs.
        events: SSE events emitted within this subgraph run.
    """

    session_id: str
    symptoms: str
    retry_context: list[str]
    cluster_snapshot: dict | None
    diagnosis_strategy: DiagnosisStrategy | None
    rag_results: list[dict] | None
    rag_confidence: float | None
    web_search_results: list[dict] | None
    diagnosis_result: DiagnosisResult | None
    quality_assessment: QualityAssessment | None
    events: list[StatusEvent]


class PatchingSubgraphState(TypedDict):
    """State for the Patching Supervisor subgraph.

    Carries the full patching lifecycle: plan generation → HITL gate →
    optional edit/revision → execution → validation → evaluation.

    Fields:
        session_id: Propagated from OrchestratorState for logging.
        diagnosis_result: DiagnosisResult from the Orchestrator.
            Always present; drives patch_supervisor_plan.
        patch_plan: PatchPlan generated by patch_supervisor_plan.
            None until that node runs.
        hitl_decision: User's decision at the HITL gate.
            One of "approved", "edited", or "rejected".  None until decided.
        user_edits: Dict of user-supplied edits when hitl_decision=="edited".
            Keyed by step index; values are dicts of updated params.
            None when not applicable.
        execution_results: One dict per PatchStep describing execution outcome.
            Each entry contains {"step_index": int, "status": str, "detail": str}.
        validation_result: ValidationResult from the Patch Validator.
            None until patch_validator completes.
        quality_assessment: Supervisor-level quality gate result from
            patch_supervisor_evaluate.  None until that node runs.
        events: SSE events emitted within this subgraph run.
    """

    session_id: str
    diagnosis_result: DiagnosisResult
    patch_plan: PatchPlan | None
    hitl_decision: str | None
    user_edits: dict | None
    execution_results: list[dict]
    validation_result: ValidationResult | None
    quality_assessment: QualityAssessment | None
    events: list[StatusEvent]
