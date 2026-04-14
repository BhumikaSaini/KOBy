"""Shared helpers for Orchestrator node modules.

Extracted to break the circular import between nodes.py and nodes_llm.py.
Both modules import from here; neither imports from the other.
"""

from __future__ import annotations

import json
import logging
import os
from datetime import datetime, timezone
from typing import Any

from backend.models.contract.shared import TodoItem
from backend.models.event import EventType, StatusEvent

logger = logging.getLogger(__name__)

_TEAM = "orchestrator"

# Sentinel prefix written by check_diagnosis_quality into failure_reason so
# the routing edge and prepare_retry_context can detect a failed quality gate
# without a dedicated OrchestratorState field.
_RETRY_GAPS_MARKER = "__retry_gaps__:"


def _make_event(
    node: str,
    event_type: EventType,
    message: str,
    payload: dict[str, Any] | None = None,
) -> StatusEvent:
    """Construct a StatusEvent for an Orchestrator node."""
    return StatusEvent(
        type=event_type,
        agent_name=node,
        team=_TEAM,
        message=message,
        payload=payload,
        timestamp=datetime.now(tz=timezone.utc),
    )


def _ensure_todo_dir(path: str) -> None:
    os.makedirs(path, exist_ok=True)


def _write_todos(file_path: str, items: list[TodoItem]) -> None:
    payload = [item.model_dump() for item in items]
    with open(file_path, "w", encoding="utf-8") as fh:
        json.dump(payload, fh, indent=2, default=str)
