"""Shared Pydantic contracts used across both the Diagnosis and Patching teams.

These models are purposely kept separate from team-specific contracts to avoid
circular imports: DiagnosisResult and ValidationResult both embed
QualityAssessment, and both live in sibling modules that must not import
from each other.

Allowed imports: nothing from this project (models/ must stay a leaf).
"""

from __future__ import annotations

from pydantic import BaseModel, Field


class QualityAssessment(BaseModel):
    """Self-evaluation result produced by every agent and supervisor.

    Every agent calls a self-validation step as its final node before
    returning to its parent supervisor.  Supervisors produce a
    QualityAssessment for the level above them.  The Orchestrator uses
    the assessment on DiagnosisResult to decide whether to retry or
    proceed to patching.

    Attributes:
        passed: Whether the output meets the quality bar for the next step.
        confidence: Numeric confidence in the output, 0.0 (none) to 1.0 (full).
        gaps: Free-text list of what is missing, uncertain, or low-quality.
            Empty when passed=True.
        recommendation: Next-action hint for the caller.
            One of "proceed", "retry", or "escalate".
    """

    passed: bool
    confidence: float = Field(ge=0.0, le=1.0)
    gaps: list[str] = Field(default_factory=list)
    recommendation: str = Field(
        description='One of "proceed", "retry", or "escalate".'
    )


class TodoItem(BaseModel):
    """A single task in the Orchestrator's per-session TODO list.

    The Orchestrator writes the list to a JSON file at the start of a
    session (create_todo node) and updates individual items as teams
    complete or fail their assignments.

    Attributes:
        id: Unique identifier for the item within this session, e.g. "todo-1".
        description: Human-readable description of the task.
        status: Lifecycle state of the item.
            One of "pending", "in_progress", "done", or "failed".
        assigned_to: Name of the agent or team responsible for this item.
        result: Optional summary written back when the item is marked done
            or failed.  None while the item is pending or in progress.
    """

    id: str
    description: str
    status: str = Field(
        default="pending",
        description='One of "pending", "in_progress", "done", or "failed".',
    )
    assigned_to: str
    result: str | None = None
