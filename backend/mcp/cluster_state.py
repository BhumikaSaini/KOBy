"""In-memory cluster state manager for the KOBy MCP server.

This module is the single source of truth for the simulated cluster's state.
The MCP server loads a scenario JSON file into memory at startup and keeps two
views of it:

  baseline_state — frozen deepcopy of the original file; never mutated.
  current_state  — mutable working copy used by all read and write tools.

``reset_cluster_state`` (utility tool) replaces ``current_state`` with a fresh
deepcopy of ``baseline_state``, or loads an entirely new scenario file if a
name is provided.

Also exports ``MCPError`` (the protocol-level error model shared by all tools)
and ``deep_merge`` (the recursive dict-merge helper used by ``apply_patch``).

Allowed imports: models/, config/
"""

from __future__ import annotations

import copy
import json
import logging
import os
from pathlib import Path

from pydantic import BaseModel

logger = logging.getLogger(__name__)

# Shared error type


class MCPError(BaseModel):
    """Protocol-level error returned by any MCP tool instead of raising.

    Tools never raise raw exceptions; they return an ``MCPError`` instance
    so the MCP server can serialise the failure cleanly and the client can
    inspect it without catching exceptions.

    Attributes:
        error: Always ``True``; used by the client to distinguish error
            payloads from normal result payloads.
        code: Machine-readable error class.
            One of ``"NOT_FOUND"``, ``"INVALID_PARAMS"``, ``"STATE_ERROR"``.
        message: Human-readable description of what went wrong.
    """

    error: bool = True
    code: str
    message: str


# Deep-merge helper


def deep_merge(
    target: dict,
    patch: dict,
    depth: int = 0,
    max_depth: int = 3,
) -> tuple[dict, list[str]]:
    """Recursively merge *patch* into *target* up to *max_depth* levels.

    At each level the function walks the patch keys and either recurses into
    nested dicts (when both sides are dicts and depth is below the cap) or
    overwrites the target value outright.  The target dict is mutated in place.

    Args:
        target: The dict to merge into (mutated in place).
        patch: The dict containing new values to apply.
        depth: Current recursion depth (0 = top level).
        max_depth: Maximum nesting depth to recurse into (inclusive of 0).
            Keys at ``depth == max_depth`` are overwritten without further
            recursion even if both values are dicts.

    Returns:
        A 2-tuple of ``(target, modified_fields)`` where ``modified_fields``
        is a list of the top-level keys in *target* that were changed.
    """
    modified: list[str] = []

    for key, value in patch.items():
        if (
            key in target
            and isinstance(target[key], dict)
            and isinstance(value, dict)
            and depth < max_depth
        ):
            _, sub_modified = deep_merge(target[key], value, depth + 1, max_depth)
            if sub_modified:
                modified.append(key)
        else:
            target[key] = value
            modified.append(key)

    return target, modified


# Resource quantity parser (used for quota near-limit calculation)


def _parse_quantity(value: str) -> float:
    """Convert a Kubernetes resource quantity string to a comparable float.

    Memory quantities are normalised to bytes; CPU millicores are kept as-is;
    plain integer counts are returned as floats.  Unknown formats return 0.0
    so comparisons degrade gracefully rather than crash.

    Args:
        value: Kubernetes resource string such as ``"512Mi"``, ``"500m"``,
               ``"4"``, ``"8Gi"``.

    Returns:
        Float in base units (bytes for memory, millicores for CPU, count for
        plain integers).
    """
    v = value.strip()
    memory_suffixes: list[tuple[str, float]] = [
        ("Gi", 1024**3),
        ("Mi", 1024**2),
        ("Ki", 1024.0),
        ("G", 1000**3),
        ("M", 1000**2),
        ("K", 1000.0),
    ]
    for suffix, multiplier in memory_suffixes:
        if v.endswith(suffix):
            try:
                return float(v[: -len(suffix)]) * multiplier
            except ValueError:
                return 0.0

    if v.endswith("m"):
        try:
            return float(v[:-1])
        except ValueError:
            return 0.0

    try:
        # Plain integer (e.g. pod count, CPU cores converted to millicores)
        num = float(v)
        # Heuristic: if small (<= 128) treat as cores → millicores
        return num * 1000 if num <= 128 else num
    except ValueError:
        return 0.0


# State manager


class ClusterStateManager:
    """Manages the frozen baseline and mutable current cluster state.

    A single instance lives in the MCP server process for its entire lifetime.
    Agents interact with the cluster by calling MCP tools, which in turn call
    methods on this manager via the server module.

    Attributes:
        baseline_state: Immutable deepcopy of the loaded scenario.  Never
            modified after the scenario is loaded.
        current_state: Mutable working copy.  Read tools read from here;
            write tools mutate here.
        _scenario_name: Name of the currently loaded scenario, or ``None``
            when no scenario has been loaded yet.
        _scenarios_path: Directory containing scenario JSON files.
    """

    def __init__(self, scenarios_path: str) -> None:
        """Initialise the manager with the path to scenario JSON files.

        No scenario is loaded yet; ``current_state`` and ``baseline_state``
        are both empty dicts until ``load_scenario`` is called.

        Args:
            scenarios_path: Absolute path to the directory that contains
                ``<scenario>.json`` files (e.g. ``/app/cluster_simulation/scenarios``).
        """
        self._scenarios_path: str = scenarios_path
        self.baseline_state: dict = {}
        self.current_state: dict = {}
        self._scenario_name: str | None = None

    # Public interface

    @property
    def has_scenario(self) -> bool:
        """Return ``True`` when a scenario has been successfully loaded."""
        return bool(self.current_state)

    @property
    def active_scenario(self) -> str | None:
        """Name of the currently loaded scenario, or ``None``."""
        return self._scenario_name

    def load_scenario(self, scenario_name: str) -> None:
        """Load a scenario JSON file and initialise both state copies.

        Args:
            scenario_name: Base name of the scenario file without extension,
                e.g. ``"crashloopbackoff"``.

        Raises:
            FileNotFoundError: If the JSON file does not exist.
            ValueError: If the JSON file cannot be parsed.
        """
        path = Path(self._scenarios_path) / f"{scenario_name}.json"
        if not path.exists():
            raise FileNotFoundError(
                f"Scenario file not found: {path}. "
                f"Available scenarios: {self._list_available()}"
            )

        with path.open(encoding="utf-8") as fh:
            data: dict = json.load(fh)

        self.baseline_state = data
        self.current_state = copy.deepcopy(data)
        self._scenario_name = scenario_name
        logger.info("Loaded scenario %r from %s", scenario_name, path)

    def reset_to_baseline(self) -> None:
        """Restore ``current_state`` to a fresh deepcopy of ``baseline_state``.

        Idempotent — safe to call multiple times.  If no scenario has been
        loaded this is a no-op.
        """
        self.current_state = copy.deepcopy(self.baseline_state)
        logger.info("Reset current_state to baseline for scenario %r", self._scenario_name)

    # Internal helpers

    def _list_available(self) -> list[str]:
        """Return sorted list of available scenario names (no extension)."""
        try:
            return sorted(
                p.stem
                for p in Path(self._scenarios_path).glob("*.json")
            )
        except OSError:
            return []


# Module-level singleton

_state_manager: ClusterStateManager | None = None


def init_state_manager(scenarios_path: str) -> ClusterStateManager:
    """Create (or replace) the module-level singleton.

    Called once at MCP server startup.

    Args:
        scenarios_path: Path to the scenario JSON directory.

    Returns:
        The newly created ``ClusterStateManager`` instance.
    """
    global _state_manager
    _state_manager = ClusterStateManager(scenarios_path=scenarios_path)
    logger.debug("ClusterStateManager initialised, scenarios_path=%s", scenarios_path)
    return _state_manager


def get_state_manager() -> ClusterStateManager:
    """Return the module-level singleton.

    Raises:
        RuntimeError: If ``init_state_manager`` has not been called yet.

    Returns:
        The singleton ``ClusterStateManager``.
    """
    if _state_manager is None:
        raise RuntimeError(
            "ClusterStateManager has not been initialised. "
            "Call init_state_manager() before using MCP tools."
        )
    return _state_manager
