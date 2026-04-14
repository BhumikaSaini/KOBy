"""Process-level session registry shared across API routes.

Kept in its own module to avoid circular imports between
backend.api.__init__ and the route modules that import it.
"""
from typing import Any

SESSION_REGISTRY: dict[str, Any] = {}
