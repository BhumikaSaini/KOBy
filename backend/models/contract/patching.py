"""Pydantic contracts for the Patching team.

These models form the data boundary between the Orchestrator and the
Patching Supervisor subgraph:

- The Orchestrator passes a DiagnosisResult in; the Patching Supervisor
  returns a ValidationResult (with embedded QualityAssessment).
- PatchPlan and PatchStep are internal contracts produced by
  patch_supervisor_plan and consumed by the HITL gate, the frontend
  approval card, and the Patch Executor.

Allowed imports: only from within models/ (models/ must stay a leaf).
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field

from backend.models.contract.shared import QualityAssessment


class PatchStep(BaseModel):
    """A single step in an approved remediation plan.

    Each step maps 1-to-1 to one MCP write tool call.  The Patch Executor
    iterates the ordered list of steps and calls the MCP tool for each.

    The frontend renders PatchStep objects inside the HITL approval card.
    In "edit" mode, users may change params values but not tool_name.

    Attributes:
        tool_name: Exact MCP write tool name to invoke, e.g. "restart_pod".
        params: Keyword arguments passed verbatim to the MCP tool.
        description: Human-readable explanation of what this step does,
            shown in the HITL approval UI.
    """

    tool_name: str
    params: dict[str, Any] = Field(default_factory=dict)
    description: str


class PatchPlan(BaseModel):
    """An ordered remediation plan produced by patch_supervisor_plan.

    The plan is surfaced to the user via the HITL gate before any write
    tools are executed.  Users may approve it as-is, edit individual
    step params, or reject it entirely.

    Attributes:
        steps: Ordered list of patch steps to execute sequentially.
            Must contain at least one step.
        rationale: Human-readable explanation of why this plan addresses
            the diagnosed root cause.  Shown in the HITL approval card.
    """

    steps: list[PatchStep] = Field(min_length=1)
    rationale: str


class ValidationResult(BaseModel):
    """Output contract returned by the Patching subgraph to the Orchestrator.

    The Patch Validator produces this after inspecting the updated in-memory
    cluster state to confirm that the original symptoms are no longer present.

    Attributes:
        passed: True if all original symptoms have been resolved.
        symptoms_resolved: List of symptoms from the original diagnosis
            that are no longer present in the cluster state.
        symptoms_remaining: List of symptoms that are still observable.
            Empty when passed=True.
        evidence: Narrative summary of the cluster state evidence that
            supports the validation conclusion.
        quality_assessment: Self-validation result from the Patch Supervisor's
            patch_supervisor_evaluate node.
    """

    passed: bool
    symptoms_resolved: list[str] = Field(default_factory=list)
    symptoms_remaining: list[str] = Field(default_factory=list)
    evidence: str
    quality_assessment: QualityAssessment
