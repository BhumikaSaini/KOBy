"""Models package.  Re-exports all public types for clean imports.

Consumers may import from the sub-packages directly for specificity, or
from this top-level package for convenience::

    # Fine-grained (preferred in agent files for clarity):
    from backend.models.contract import DiagnosisResult, PatchPlan
    from backend.models.event import StatusEvent, EventType
    from backend.models.state import OrchestratorState

    # Convenience (useful in tests or thin wrappers):
    from backend.models import (
        DiagnosisResult, PatchPlan, StatusEvent, OrchestratorState
    )
"""

from backend.models.contract import (
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisStrategy,
    PatchPlan,
    PatchStep,
    QualityAssessment,
    TodoItem,
    ValidationResult,
)
from backend.models.event import EventType, StatusEvent
from backend.models.state import (
    DiagnosisSubgraphState,
    OrchestratorState,
    PatchingSubgraphState,
)

__all__ = [
    # shared contracts
    "QualityAssessment",
    "TodoItem",
    # diagnosis contracts
    "DiagnosisRequest",
    "DiagnosisStrategy",
    "DiagnosisResult",
    # patching contracts
    "PatchStep",
    "PatchPlan",
    "ValidationResult",
    # events
    "EventType",
    "StatusEvent",
    # state schemas
    "OrchestratorState",
    "DiagnosisSubgraphState",
    "PatchingSubgraphState",
]
