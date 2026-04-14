"""Unit tests for all Pydantic data-contract models.

Covers field validation (including constraint rejection) and full
JSON serialisation round-trips for every public model in:

  backend/models/contract/shared.py
  backend/models/contract/diagnosis.py
  backend/models/contract/patching.py
  backend/models/event.py

No external I/O or LLM calls.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

import pytest
from pydantic import ValidationError

from backend.models.contract.diagnosis import (
    DiagnosisRequest,
    DiagnosisResult,
    DiagnosisStrategy,
)
from backend.models.contract.patching import PatchPlan, PatchStep, ValidationResult
from backend.models.contract.shared import QualityAssessment, TodoItem
from backend.models.event import EventType, StatusEvent


class TestQualityAssessment:
    """Tests for QualityAssessment model."""

    def test_valid_passed(self) -> None:
        """QualityAssessment with passed=True and no gaps round-trips cleanly."""
        qa = QualityAssessment(
            passed=True,
            confidence=0.95,
            gaps=[],
            recommendation="proceed",
        )
        assert qa.passed is True
        assert qa.confidence == 0.95
        assert qa.recommendation == "proceed"

    def test_valid_failed(self) -> None:
        """QualityAssessment with passed=False and gaps round-trips cleanly."""
        qa = QualityAssessment(
            passed=False,
            confidence=0.4,
            gaps=["Missing pod logs", "No events found"],
            recommendation="retry",
        )
        assert len(qa.gaps) == 2

    def test_confidence_lower_bound(self) -> None:
        """confidence=0.0 is accepted at the lower boundary."""
        qa = QualityAssessment(
            passed=False, confidence=0.0, gaps=[], recommendation="escalate"
        )
        assert qa.confidence == 0.0

    def test_confidence_upper_bound(self) -> None:
        """confidence=1.0 is accepted at the upper boundary."""
        qa = QualityAssessment(
            passed=True, confidence=1.0, gaps=[], recommendation="proceed"
        )
        assert qa.confidence == 1.0

    def test_confidence_above_upper_bound_rejected(self) -> None:
        """confidence > 1.0 raises ValidationError."""
        with pytest.raises(ValidationError):
            QualityAssessment(
                passed=True, confidence=1.1, gaps=[], recommendation="proceed"
            )

    def test_confidence_below_lower_bound_rejected(self) -> None:
        """confidence < 0.0 raises ValidationError."""
        with pytest.raises(ValidationError):
            QualityAssessment(
                passed=False, confidence=-0.1, gaps=[], recommendation="retry"
            )

    def test_json_round_trip(self) -> None:
        """QualityAssessment survives a JSON serialise / deserialise cycle."""
        qa = QualityAssessment(
            passed=True, confidence=0.8, gaps=["minor gap"], recommendation="proceed"
        )
        raw = qa.model_dump_json()
        restored = QualityAssessment.model_validate_json(raw)
        assert restored == qa


class TestTodoItem:
    """Tests for TodoItem model."""

    def test_default_status_is_pending(self) -> None:
        """status defaults to 'pending' when not supplied."""
        item = TodoItem(
            id="todo-1", description="Diagnose issue", assigned_to="diagnosis_team"
        )
        assert item.status == "pending"

    def test_result_defaults_to_none(self) -> None:
        """result defaults to None."""
        item = TodoItem(
            id="todo-1", description="Diagnose", assigned_to="diagnosis_team"
        )
        assert item.result is None

    def test_all_fields_set(self) -> None:
        """All fields accepted and stored correctly."""
        item = TodoItem(
            id="todo-2",
            description="Apply patch",
            status="done",
            assigned_to="patching_team",
            result="Patch applied successfully.",
        )
        assert item.status == "done"
        assert item.result == "Patch applied successfully."

    def test_json_round_trip(self) -> None:
        """TodoItem survives a JSON round-trip."""
        item = TodoItem(
            id="todo-3",
            description="Validate fix",
            status="in_progress",
            assigned_to="patching_team",
        )
        restored = TodoItem.model_validate_json(item.model_dump_json())
        assert restored == item


class TestDiagnosisRequest:
    """Tests for DiagnosisRequest model."""

    def test_minimal(self) -> None:
        """Only symptoms is required; others default."""
        req = DiagnosisRequest(symptoms="Pod is crash-looping.")
        assert req.initial_cluster_info is None
        assert req.retry_context == []

    def test_with_retry_context(self) -> None:
        """retry_context is accepted as a list of strings."""
        req = DiagnosisRequest(
            symptoms="Pod is crash-looping.",
            retry_context=["Missing database logs", "Env vars not inspected"],
        )
        assert len(req.retry_context) == 2

    def test_json_round_trip(self) -> None:
        """DiagnosisRequest survives a JSON round-trip."""
        req = DiagnosisRequest(
            symptoms="OOMKilled pod",
            initial_cluster_info="Node has 2Gi free",
            retry_context=["Missing memory metrics"],
        )
        assert DiagnosisRequest.model_validate_json(req.model_dump_json()) == req


class TestDiagnosisStrategy:
    """Tests for DiagnosisStrategy model."""

    def test_rag_queries_min_length(self) -> None:
        """rag_queries requires at least one element."""
        with pytest.raises(ValidationError):
            DiagnosisStrategy(rag_queries=[])

    def test_confidence_threshold_bounds(self) -> None:
        """confidence_threshold must be in [0.0, 1.0]."""
        with pytest.raises(ValidationError):
            DiagnosisStrategy(rag_queries=["q"], confidence_threshold=1.5)

    def test_valid_strategy(self) -> None:
        """Valid DiagnosisStrategy is constructed correctly."""
        strat = DiagnosisStrategy(
            rag_queries=["CrashLoopBackOff causes"],
            tavily_queries=["kubernetes pod crash loop fix"],
            cluster_resources_to_inspect=["pod/payment-api-xyz"],
            confidence_threshold=0.7,
        )
        assert strat.confidence_threshold == 0.7
        assert len(strat.rag_queries) == 1

    def test_json_round_trip(self) -> None:
        """DiagnosisStrategy survives a JSON round-trip."""
        strat = DiagnosisStrategy(rag_queries=["test query"], confidence_threshold=0.8)
        assert DiagnosisStrategy.model_validate_json(strat.model_dump_json()) == strat


class TestDiagnosisResult:
    """Tests for DiagnosisResult model."""

    @pytest.fixture()
    def qa_passed(self) -> QualityAssessment:
        """Return a passing QualityAssessment."""
        return QualityAssessment(
            passed=True, confidence=0.9, gaps=[], recommendation="proceed"
        )

    def test_valid_result(self, qa_passed: QualityAssessment) -> None:
        """DiagnosisResult is constructed correctly."""
        result = DiagnosisResult(
            diagnosis="Stale DATABASE_URL secret causes CrashLoopBackOff.",
            confidence=0.92,
            evidence=["BackOff events", "Exit code 1 in logs"],
            gaps=[],
            quality_assessment=qa_passed,
        )
        assert result.confidence == 0.92
        assert len(result.evidence) == 2

    def test_confidence_out_of_range(self, qa_passed: QualityAssessment) -> None:
        """confidence > 1.0 raises ValidationError on DiagnosisResult."""
        with pytest.raises(ValidationError):
            DiagnosisResult(
                diagnosis="x",
                confidence=1.5,
                evidence=[],
                gaps=[],
                quality_assessment=qa_passed,
            )

    def test_json_round_trip(self, qa_passed: QualityAssessment) -> None:
        """DiagnosisResult survives a JSON round-trip."""
        result = DiagnosisResult(
            diagnosis="Root cause found.",
            confidence=0.85,
            evidence=["Event log"],
            gaps=[],
            quality_assessment=qa_passed,
        )
        assert DiagnosisResult.model_validate_json(result.model_dump_json()) == result


class TestPatchPlan:
    """Tests for PatchStep and PatchPlan models."""

    def test_patch_step_valid(self) -> None:
        """PatchStep with all fields is constructed correctly."""
        step = PatchStep(
            tool_name="restart_pod",
            params={"namespace": "production", "pod_name": "payment-api-xyz"},
            description="Restart the crash-looping pod.",
        )
        assert step.tool_name == "restart_pod"
        assert step.params["namespace"] == "production"

    def test_patch_plan_requires_at_least_one_step(self) -> None:
        """PatchPlan with empty steps list raises ValidationError."""
        with pytest.raises(ValidationError):
            PatchPlan(steps=[], rationale="No steps provided.")

    def test_patch_plan_valid(self) -> None:
        """PatchPlan with one step is accepted."""
        plan = PatchPlan(
            steps=[
                PatchStep(
                    tool_name="restart_pod",
                    params={"namespace": "production", "pod_name": "payment-api-xyz"},
                    description="Restart pod.",
                )
            ],
            rationale="Pod is crash-looping due to stale secret.",
        )
        assert len(plan.steps) == 1

    def test_json_round_trip(self) -> None:
        """PatchPlan survives a JSON round-trip."""
        plan = PatchPlan(
            steps=[
                PatchStep(
                    tool_name="apply_patch",
                    params={"namespace": "production", "resource_kind": "configmap"},
                    description="Update configmap.",
                )
            ],
            rationale="Fix the configmap.",
        )
        assert PatchPlan.model_validate_json(plan.model_dump_json()) == plan


class TestValidationResult:
    """Tests for ValidationResult model."""

    @pytest.fixture()
    def qa(self) -> QualityAssessment:
        """Return a passing QualityAssessment."""
        return QualityAssessment(
            passed=True, confidence=0.95, gaps=[], recommendation="proceed"
        )

    def test_passed_result(self, qa: QualityAssessment) -> None:
        """ValidationResult with passed=True is constructed correctly."""
        vr = ValidationResult(
            passed=True,
            symptoms_resolved=["CrashLoopBackOff resolved"],
            symptoms_remaining=[],
            evidence="Pod is now Running with restart_count=0.",
            quality_assessment=qa,
        )
        assert vr.passed is True
        assert vr.symptoms_remaining == []

    def test_failed_result(self, qa: QualityAssessment) -> None:
        """ValidationResult with passed=False stores remaining symptoms."""
        vr = ValidationResult(
            passed=False,
            symptoms_resolved=[],
            symptoms_remaining=["Pod still crash-looping"],
            evidence="restart_count still incrementing.",
            quality_assessment=qa,
        )
        assert len(vr.symptoms_remaining) == 1

    def test_json_round_trip(self, qa: QualityAssessment) -> None:
        """ValidationResult survives a JSON round-trip."""
        vr = ValidationResult(
            passed=True,
            symptoms_resolved=["resolved"],
            symptoms_remaining=[],
            evidence="All good.",
            quality_assessment=qa,
        )
        assert ValidationResult.model_validate_json(vr.model_dump_json()) == vr


class TestStatusEvent:
    """Tests for EventType enum and StatusEvent model."""

    def test_event_type_values(self) -> None:
        """EventType values are the correct snake_case strings."""
        assert EventType.AGENT_START == "agent_start"
        assert EventType.AGENT_THINKING == "agent_thinking"
        assert EventType.TOOL_CALL == "tool_call"
        assert EventType.TOOL_RESULT == "tool_result"
        assert EventType.AGENT_COMPLETE == "agent_complete"
        assert EventType.HITL_REQUIRED == "hitl_required"
        assert EventType.ERROR == "error"
        assert EventType.RESET_COMPLETE == "reset_complete"

    def test_status_event_minimal(self) -> None:
        """StatusEvent with required fields populates defaults."""
        event = StatusEvent(
            type=EventType.AGENT_START,
            agent_name="cluster_inspector",
            team="troubleshoot",
            message="Cluster Inspector started.",
        )
        assert event.payload is None
        assert isinstance(event.timestamp, datetime)
        # Timestamp should be timezone-aware UTC
        assert event.timestamp.tzinfo is not None

    def test_status_event_with_payload(self) -> None:
        """StatusEvent with payload dict round-trips correctly."""
        event = StatusEvent(
            type=EventType.TOOL_CALL,
            agent_name="cluster_inspector",
            team="troubleshoot",
            message="Calling get_pod_status",
            payload={"tool": "get_pod_status", "namespace": "production"},
        )
        assert event.payload is not None
        assert event.payload["tool"] == "get_pod_status"

    def test_json_serialisation_uses_string_event_type(self) -> None:
        """JSON output uses the string value 'agent_start', not the enum name."""
        event = StatusEvent(
            type=EventType.AGENT_START,
            agent_name="orchestrator",
            team="orchestrator",
            message="Started.",
        )
        raw = json.loads(event.model_dump_json())
        assert raw["type"] == "agent_start"

    def test_json_round_trip(self) -> None:
        """StatusEvent survives a JSON round-trip including timestamp."""
        ts = datetime(2024, 1, 15, 8, 30, 0, tzinfo=timezone.utc)
        event = StatusEvent(
            type=EventType.HITL_REQUIRED,
            agent_name="hitl_gate",
            team="patching",
            message="HITL gate triggered.",
            payload={"plan": "restart pod"},
            timestamp=ts,
        )
        restored = StatusEvent.model_validate_json(event.model_dump_json())
        assert restored.type == EventType.HITL_REQUIRED
        assert restored.agent_name == "hitl_gate"
