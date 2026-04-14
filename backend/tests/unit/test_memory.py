"""Unit tests for backend.memory.todo.TodoManager.

Covers:
  - write_todos: creates file, atomic write (temp + rename pattern)
  - read_todos: deserialises items; returns [] for missing file
  - update_todo: mutates status; raises KeyError for unknown id
  - Status transitions: pending → in_progress → done / failed
  - File persistence: read after write returns identical data
  - Multiple sessions are isolated (different files)

get_settings().cache_clear() is called in setUp so each test
gets a fresh settings object pointing at an isolated tmp_path.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from backend.config.settings import get_settings
from backend.memory.todo import TodoManager
from backend.models.contract.shared import TodoItem


def _make_item(
    item_id: str = "todo-1",
    description: str = "Diagnose the issue",
    status: str = "pending",
    assigned_to: str = "diagnosis_team",
    result: str | None = None,
) -> TodoItem:
    """Build a TodoItem for tests."""
    return TodoItem(
        id=item_id,
        description=description,
        status=status,
        assigned_to=assigned_to,
        result=result,
    )


@pytest.fixture(autouse=True)
def isolated_settings(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Redirect todo_storage_path to a temp dir and clear the settings cache."""
    get_settings.cache_clear()
    # Patch the env var so pydantic-settings picks it up on next construction
    monkeypatch.setenv("TODO_STORAGE_PATH", str(tmp_path))
    monkeypatch.setenv("GEMINI_API_KEY", "test-key")
    monkeypatch.setenv("PINECONE_API_KEY", "test-key")
    monkeypatch.setenv("TAVILY_API_KEY", "test-key")
    yield
    get_settings.cache_clear()


@pytest.fixture()
def manager() -> TodoManager:
    """Return a fresh TodoManager instance."""
    return TodoManager()


class TestWriteTodos:
    """Tests for TodoManager.write_todos."""

    def test_creates_json_file(self, manager: TodoManager, tmp_path: Path) -> None:
        """write_todos creates a JSON file in the storage directory."""
        items = [_make_item()]
        manager.write_todos("session-abc", items)
        expected = tmp_path / "session-abc.json"
        assert expected.exists()

    def test_file_contains_valid_json(
        self, manager: TodoManager, tmp_path: Path
    ) -> None:
        """The written file is valid JSON containing the serialised items."""
        import json

        items = [_make_item("todo-1"), _make_item("todo-2", assigned_to="patching_team")]
        manager.write_todos("session-1", items)
        raw = (tmp_path / "session-1.json").read_text(encoding="utf-8")
        parsed = json.loads(raw)
        assert isinstance(parsed, list)
        assert len(parsed) == 2

    def test_overwrites_existing_file(self, manager: TodoManager) -> None:
        """A second write_todos call replaces the previous file content."""
        manager.write_todos("s1", [_make_item("todo-1")])
        manager.write_todos("s1", [_make_item("todo-2"), _make_item("todo-3")])
        items = manager.read_todos("s1")
        assert len(items) == 2
        assert items[0].id == "todo-2"

    def test_no_tmp_files_left_behind(
        self, manager: TodoManager, tmp_path: Path
    ) -> None:
        """No .tmp files remain after a successful write."""
        manager.write_todos("session-clean", [_make_item()])
        tmp_files = list(tmp_path.glob("*.tmp"))
        assert tmp_files == []

    def test_empty_list_is_written(self, manager: TodoManager) -> None:
        """write_todos with an empty list creates an empty JSON array file."""
        manager.write_todos("empty-session", [])
        items = manager.read_todos("empty-session")
        assert items == []

    def test_creates_storage_dir_if_absent(
        self, manager: TodoManager, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """Storage directory is created automatically if it does not exist."""
        nested = tmp_path / "nested" / "todos"
        get_settings.cache_clear()
        monkeypatch.setenv("TODO_STORAGE_PATH", str(nested))
        manager.write_todos("s", [_make_item()])
        assert nested.exists()


class TestReadTodos:
    """Tests for TodoManager.read_todos."""

    def test_returns_empty_list_for_missing_file(
        self, manager: TodoManager
    ) -> None:
        """read_todos returns [] when no file exists for the session."""
        items = manager.read_todos("nonexistent-session-xyz")
        assert items == []

    def test_returns_correct_items(self, manager: TodoManager) -> None:
        """read_todos deserialises the written items correctly."""
        original = [
            _make_item("todo-1", "Diagnose", "pending", "diagnosis_team"),
            _make_item("todo-2", "Patch", "in_progress", "patching_team"),
        ]
        manager.write_todos("session-r", original)
        loaded = manager.read_todos("session-r")

        assert len(loaded) == 2
        assert loaded[0].id == "todo-1"
        assert loaded[1].id == "todo-2"

    def test_all_fields_preserved(self, manager: TodoManager) -> None:
        """All TodoItem fields survive the write-then-read cycle."""
        original = _make_item(
            "todo-full",
            "Full field test",
            "done",
            "diagnosis_team",
            "Successfully diagnosed.",
        )
        manager.write_todos("session-full", [original])
        loaded = manager.read_todos("session-full")

        assert len(loaded) == 1
        item = loaded[0]
        assert item.id == "todo-full"
        assert item.description == "Full field test"
        assert item.status == "done"
        assert item.assigned_to == "diagnosis_team"
        assert item.result == "Successfully diagnosed."

    def test_returns_list_of_todo_items(self, manager: TodoManager) -> None:
        """Returned values are TodoItem instances, not raw dicts."""
        manager.write_todos("session-types", [_make_item()])
        loaded = manager.read_todos("session-types")
        assert all(isinstance(i, TodoItem) for i in loaded)

    def test_order_preserved(self, manager: TodoManager) -> None:
        """Items are returned in the same order as they were written."""
        items = [_make_item(f"todo-{i}") for i in range(5)]
        manager.write_todos("session-order", items)
        loaded = manager.read_todos("session-order")
        assert [i.id for i in loaded] == [f"todo-{i}" for i in range(5)]


class TestUpdateTodo:
    """Tests for TodoManager.update_todo."""

    def test_updates_status_of_target_item(self, manager: TodoManager) -> None:
        """update_todo changes the status of the matching item."""
        items = [_make_item("todo-1", status="pending")]
        manager.write_todos("session-u", items)

        updated = manager.update_todo("session-u", "todo-1", "in_progress")

        assert updated[0].status == "in_progress"

    def test_updated_status_persisted_to_disk(self, manager: TodoManager) -> None:
        """Status change is persisted — subsequent read_todos sees new status."""
        manager.write_todos("session-persist", [_make_item("todo-1")])
        manager.update_todo("session-persist", "todo-1", "done")
        reloaded = manager.read_todos("session-persist")
        assert reloaded[0].status == "done"

    def test_other_items_unchanged(self, manager: TodoManager) -> None:
        """update_todo does not mutate other items in the list."""
        items = [
            _make_item("todo-1", status="pending"),
            _make_item("todo-2", status="pending"),
        ]
        manager.write_todos("session-other", items)
        manager.update_todo("session-other", "todo-1", "done")

        reloaded = manager.read_todos("session-other")
        todo2 = next(i for i in reloaded if i.id == "todo-2")
        assert todo2.status == "pending"

    def test_returns_full_updated_list(self, manager: TodoManager) -> None:
        """update_todo returns the complete updated list, not just the changed item."""
        items = [_make_item("todo-1"), _make_item("todo-2")]
        manager.write_todos("session-list", items)
        result = manager.update_todo("session-list", "todo-1", "done")
        assert len(result) == 2

    def test_raises_key_error_for_unknown_id(self, manager: TodoManager) -> None:
        """KeyError raised when item_id does not exist."""
        manager.write_todos("session-err", [_make_item("todo-1")])
        with pytest.raises(KeyError):
            manager.update_todo("session-err", "no-such-id", "done")

    def test_status_transition_pending_to_in_progress(
        self, manager: TodoManager
    ) -> None:
        """pending → in_progress transition is accepted."""
        manager.write_todos("s", [_make_item("t1", status="pending")])
        result = manager.update_todo("s", "t1", "in_progress")
        assert result[0].status == "in_progress"

    def test_status_transition_in_progress_to_done(
        self, manager: TodoManager
    ) -> None:
        """in_progress → done transition is accepted."""
        manager.write_todos("s2", [_make_item("t1", status="in_progress")])
        result = manager.update_todo("s2", "t1", "done")
        assert result[0].status == "done"

    def test_status_transition_in_progress_to_failed(
        self, manager: TodoManager
    ) -> None:
        """in_progress → failed transition is accepted."""
        manager.write_todos("s3", [_make_item("t1", status="in_progress")])
        result = manager.update_todo("s3", "t1", "failed")
        assert result[0].status == "failed"


class TestSessionIsolation:
    """Tests that different session IDs produce independent files."""

    def test_two_sessions_do_not_share_data(self, manager: TodoManager) -> None:
        """Writing to session-A does not affect session-B."""
        manager.write_todos("session-A", [_make_item("todo-A")])
        manager.write_todos("session-B", [_make_item("todo-B"), _make_item("todo-C")])

        a_items = manager.read_todos("session-A")
        b_items = manager.read_todos("session-B")

        assert len(a_items) == 1
        assert len(b_items) == 2
        assert a_items[0].id == "todo-A"
        assert b_items[0].id == "todo-B"

    def test_update_session_a_does_not_affect_session_b(
        self, manager: TodoManager
    ) -> None:
        """Updating session-A does not change session-B files."""
        manager.write_todos("sa", [_make_item("t1")])
        manager.write_todos("sb", [_make_item("t1")])

        manager.update_todo("sa", "t1", "done")
        sb_items = manager.read_todos("sb")
        assert sb_items[0].status == "pending"

    def test_missing_session_returns_empty_not_error(
        self, manager: TodoManager
    ) -> None:
        """Reading a session that was never written returns [] without error."""
        items = manager.read_todos("totally-new-session-99")
        assert items == []
