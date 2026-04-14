"""Memory package — persistent per-session storage helpers.

Re-exports ``TodoManager`` for convenient single-import access::

    from backend.memory import TodoManager
"""

from backend.memory.todo import TodoManager

__all__ = ["TodoManager"]
