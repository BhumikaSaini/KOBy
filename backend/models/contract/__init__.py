"""Contract sub-package.  Re-exports all Pydantic data contracts.

Consumers can import from the package root for clean one-liner imports::

    from backend.models.contract import (
        QualityAssessment,
        TodoItem,
        DiagnosisRequest,
        DiagnosisStrategy,
        DiagnosisResult,
        PatchStep,
        PatchPlan,
        ValidationResult,
    )

Internal module layout:
- shared.py    — QualityAssessment, TodoItem  (no internal dependencies)
- diagnosis.py — DiagnosisRequest, DiagnosisStrategy, DiagnosisResult
- patching.py  — PatchStep, PatchPlan, ValidationResult
"""

from backend.models.contract.diagnosis import (
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisStrategy,
)
from backend.models.contract.patching import (
    PatchPlan,
    PatchStep,
    ValidationResult,
)
from backend.models.contract.shared import QualityAssessment, TodoItem

__all__ = [
    # shared
    "QualityAssessment",
    "TodoItem",
    # diagnosis
    "DiagnosisRequest",
    "DiagnosisStrategy",
    "DiagnosisResult",
    # patching
    "PatchStep",
    "PatchPlan",
    "ValidationResult",
]
