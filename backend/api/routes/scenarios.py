"""GET /api/scenarios — list available cluster simulation scenario names.

Reads CLUSTER_SCENARIOS_PATH, strips .json suffixes, and returns a sorted
list of scenario name strings for the frontend ScenarioSelect dropdown.
"""

from __future__ import annotations

import logging
import os

from fastapi import APIRouter, HTTPException

from backend.config.settings import get_settings

logger = logging.getLogger(__name__)
router = APIRouter()


@router.get(
    "/scenarios",
    response_model=list[str],
    summary="List available cluster simulation scenarios",
)
async def list_scenarios() -> list[str]:
    """Return a sorted list of available scenario names."""
    settings = get_settings()
    scenarios_dir: str = settings.cluster_scenarios_path

    try:
        entries = os.listdir(scenarios_dir)
    except OSError as exc:
        logger.error("list_scenarios: cannot read scenarios directory %r: %s.", scenarios_dir, exc)
        raise HTTPException(
            status_code=500,
            detail=f"Cannot read scenarios directory: {exc}",
        ) from exc

    names: list[str] = sorted(
        entry[: -len(".json")]
        for entry in entries
        if entry.endswith(".json") and not entry.startswith(".")
    )

    logger.debug("list_scenarios: found %d scenarios.", len(names))
    return names
