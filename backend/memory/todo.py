"""TodoManager — per-session TODO file persistence.

Stores each session's TodoItem list as a JSON file at:
    {TODO_STORAGE_PATH}/{session_id}.json

Writes are atomic (write-to-temp-then-rename) so partial writes are never
visible to concurrent readers.
"""

from __future__ import annotations

import json
import logging
import os
import tempfile
from typing import List

from backend.config.settings import get_settings
from backend.models.contract.shared import TodoItem

logger = logging.getLogger(__name__)


class TodoManager:
    """Reads and writes per-session TODO JSON files to disk.

    All methods resolve the storage path from settings at call time, so
    tests can override via get_settings.cache_clear() without re-instantiating.
    """

    def _storage_path(self) -> str:
        return get_settings().todo_storage_path

    def _file_path(self, session_id: str) -> str:
        return os.path.join(self._storage_path(), f"{session_id}.json")

    @staticmethod
    def _ensure_dir(path: str) -> None:
        os.makedirs(path, exist_ok=True)

    def write_todos(self, session_id: str, items: List[TodoItem]) -> None:
        """Persist *items* as the canonical TODO list for *session_id*."""
        storage_dir = self._storage_path()
        self._ensure_dir(storage_dir)

        file_path = self._file_path(session_id)
        payload = [item.model_dump() for item in items]

        fd, tmp_path = tempfile.mkstemp(dir=storage_dir, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                json.dump(payload, fh, indent=2, default=str)
            os.replace(tmp_path, file_path)
        except Exception:
            try:
                os.unlink(tmp_path)
            except OSError:
                pass
            raise

        logger.debug("TodoManager.write_todos: wrote %d items to %s.", len(items), file_path)

    def read_todos(self, session_id: str) -> List[TodoItem]:
        """Load the TODO list for *session_id* from disk. Returns [] if not found."""
        file_path = self._file_path(session_id)
        if not os.path.exists(file_path):
            logger.debug("TodoManager.read_todos: file not found for session %s.", session_id)
            return []

        with open(file_path, encoding="utf-8") as fh:
            raw: list[dict] = json.load(fh)

        items = [TodoItem(**entry) for entry in raw]
        logger.debug("TodoManager.read_todos: loaded %d items for session %s.", len(items), session_id)
        return items

    def update_todo(self, session_id: str, item_id: str, status: str) -> List[TodoItem]:
        """Update the status of a single TODO item and persist the change.

        Raises:
            KeyError: If no item with id == item_id exists.
        """
        items = self.read_todos(session_id)

        matched = False
        updated: List[TodoItem] = []
        for item in items:
            if item.id == item_id:
                updated.append(
                    TodoItem(
                        id=item.id,
                        description=item.description,
                        status=status,
                        assigned_to=item.assigned_to,
                        result=item.result,
                    )
                )
                matched = True
            else:
                updated.append(item)

        if not matched:
            raise KeyError(
                f"TodoItem with id={item_id!r} not found in session {session_id!r}."
            )

        self.write_todos(session_id, updated)
        logger.debug(
            "TodoManager.update_todo: session=%s item=%s status=%s.",
            session_id, item_id, status,
        )
        return updated
