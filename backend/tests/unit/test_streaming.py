"""Unit tests for the SSE streaming layer.

Covers:
  backend/streaming/sse.py       — format_sse SSE wire format
  backend/streaming/_node_meta.py — resolve_agent_name, resolve_team,
                                    node_from_event, extract_token,
                                    make_event, extract_interrupt_payload,
                                    normalise_tool_args, normalise_tool_result,
                                    TRACKED_NODES, THINKING_NODES

No real LangGraph graph is invoked.  All tests use plain dicts and simple
mock objects to simulate the event shapes produced by astream_events.
"""

from __future__ import annotations

import json
from types import SimpleNamespace
from typing import Any
from unittest.mock import MagicMock

import pytest

from backend.models.event import EventType, StatusEvent
from backend.streaming._node_meta import (
    THINKING_NODES,
    TRACKED_NODES,
    extract_interrupt_payload,
    extract_token,
    make_event,
    node_from_event,
    normalise_tool_args,
    normalise_tool_result,
    resolve_agent_name,
    resolve_team,
)
from backend.streaming.sse import format_sse


class TestFormatSSE:
    """Tests for format_sse — SSE wire format compliance."""

    def _make_event(self, **kwargs: Any) -> StatusEvent:
        defaults = dict(
            type=EventType.AGENT_START,
            agent_name="cluster_inspector",
            team="troubleshoot",
            message="Agent started.",
        )
        defaults.update(kwargs)
        return StatusEvent(**defaults)

    def test_output_starts_with_data_prefix(self) -> None:
        """SSE output must start with 'data: '."""
        result = format_sse(self._make_event())
        assert result.startswith("data: ")

    def test_output_ends_with_double_newline(self) -> None:
        """SSE output must end with the standard double newline terminator."""
        result = format_sse(self._make_event())
        assert result.endswith("\n\n")

    def test_body_is_valid_json(self) -> None:
        """The payload between 'data: ' and '\\n\\n' must be valid JSON."""
        result = format_sse(self._make_event())
        body = result[len("data: ") : -2]
        parsed = json.loads(body)
        assert isinstance(parsed, dict)

    def test_json_contains_required_fields(self) -> None:
        """Parsed JSON includes type, agent_name, team, message, timestamp."""
        result = format_sse(self._make_event())
        parsed = json.loads(result[len("data: ") : -2])
        for field in ("type", "agent_name", "team", "message", "timestamp"):
            assert field in parsed

    def test_event_type_serialised_as_string(self) -> None:
        """EventType enum is serialised to its string value, not the enum name."""
        result = format_sse(self._make_event(type=EventType.TOOL_CALL))
        parsed = json.loads(result[len("data: ") : -2])
        assert parsed["type"] == "tool_call"

    def test_payload_included_when_present(self) -> None:
        """Optional payload dict is included in JSON output."""
        event = self._make_event(
            type=EventType.HITL_REQUIRED,
            payload={"plan": "restart pod"},
        )
        result = format_sse(event)
        parsed = json.loads(result[len("data: ") : -2])
        assert parsed["payload"] == {"plan": "restart pod"}

    def test_payload_null_when_absent(self) -> None:
        """payload is null in JSON when not set."""
        result = format_sse(self._make_event())
        parsed = json.loads(result[len("data: ") : -2])
        assert parsed["payload"] is None

    def test_each_call_produces_independent_string(self) -> None:
        """Two calls with different events produce different strings."""
        e1 = format_sse(self._make_event(message="first"))
        e2 = format_sse(self._make_event(message="second"))
        assert e1 != e2


class TestResolveAgentName:
    """Tests for resolve_agent_name — node-name aliasing."""

    def test_supervisor_plan_node_maps_to_shared_name(self) -> None:
        """diagnosis_supervisor_plan → diagnosis_supervisor."""
        assert resolve_agent_name("diagnosis_supervisor_plan") == "diagnosis_supervisor"

    def test_supervisor_synthesize_node_maps_to_shared_name(self) -> None:
        """diagnosis_supervisor_synthesize → diagnosis_supervisor."""
        assert (
            resolve_agent_name("diagnosis_supervisor_synthesize")
            == "diagnosis_supervisor"
        )

    def test_patch_supervisor_plan_maps_to_shared_name(self) -> None:
        """patch_supervisor_plan → patch_supervisor."""
        assert resolve_agent_name("patch_supervisor_plan") == "patch_supervisor"

    def test_patch_supervisor_revise_maps_to_shared_name(self) -> None:
        """patch_supervisor_revise → patch_supervisor."""
        assert resolve_agent_name("patch_supervisor_revise") == "patch_supervisor"

    def test_patch_supervisor_evaluate_maps_to_shared_name(self) -> None:
        """patch_supervisor_evaluate → patch_supervisor."""
        assert resolve_agent_name("patch_supervisor_evaluate") == "patch_supervisor"

    def test_non_aliased_node_returns_itself(self) -> None:
        """Nodes with no alias return their own name unchanged."""
        for node in ("cluster_inspector", "rag_agent", "patch_executor", "hitl_gate"):
            assert resolve_agent_name(node) == node

    def test_unknown_node_returns_itself(self) -> None:
        """An unknown node name is returned verbatim."""
        assert resolve_agent_name("some_future_node") == "some_future_node"


class TestResolveTeam:
    """Tests for resolve_team — node-to-team routing."""

    def test_orchestrator_nodes(self) -> None:
        """Orchestrator nodes resolve to 'orchestrator'."""
        for node in (
            "receive_trigger",
            "create_todo",
            "check_diagnosis_quality",
            "prepare_retry_context",
            "cannot_diagnose",
            "update_todo_and_summarize",
        ):
            assert resolve_team(node) == "orchestrator", f"Failed for {node}"

    def test_diagnosis_nodes(self) -> None:
        """Diagnosis team nodes resolve to 'troubleshoot'."""
        for node in (
            "cluster_inspector",
            "rag_agent",
            "web_search_agent",
            "diagnosis_supervisor_plan",
            "diagnosis_supervisor_synthesize",
            "self_validate_diagnosis",
        ):
            assert resolve_team(node) == "troubleshoot", f"Failed for {node}"

    def test_patching_nodes(self) -> None:
        """Patching team nodes resolve to 'patching'."""
        for node in (
            "patch_supervisor_plan",
            "hitl_gate",
            "patch_supervisor_revise",
            "patch_executor",
            "patch_validator",
            "patch_supervisor_evaluate",
        ):
            assert resolve_team(node) == "patching", f"Failed for {node}"

    def test_unknown_node_defaults_to_orchestrator(self) -> None:
        """Nodes not in the mapping default to 'orchestrator'."""
        assert resolve_team("completely_unknown_node") == "orchestrator"


class TestNodeSets:
    """Tests for TRACKED_NODES and THINKING_NODES classification sets."""

    def test_thinking_nodes_subset_of_tracked_nodes(self) -> None:
        """Every THINKING_NODE must also be in TRACKED_NODES."""
        assert THINKING_NODES.issubset(TRACKED_NODES)

    def test_all_expected_tracked_nodes_present(self) -> None:
        """Key nodes from all three teams are in TRACKED_NODES."""
        expected = {
            "receive_trigger",
            "cluster_inspector",
            "rag_agent",
            "patch_executor",
            "hitl_gate",
            "patch_validator",
            "update_todo_and_summarize",
        }
        assert expected.issubset(TRACKED_NODES)

    def test_subgraph_wrappers_not_in_tracked_nodes(self) -> None:
        """Subgraph container node names must not be in TRACKED_NODES."""
        assert "diagnosis_subgraph" not in TRACKED_NODES
        assert "patching_subgraph" not in TRACKED_NODES

    def test_supervisor_nodes_in_thinking_nodes(self) -> None:
        """Supervisor LLM nodes are in THINKING_NODES."""
        expected = {
            "diagnosis_supervisor_plan",
            "diagnosis_supervisor_synthesize",
            "patch_supervisor_plan",
            "patch_supervisor_evaluate",
        }
        assert expected.issubset(THINKING_NODES)

    def test_react_agents_not_in_thinking_nodes(self) -> None:
        """ReAct tool-calling agents must not be in THINKING_NODES."""
        for node in ("cluster_inspector", "rag_agent", "web_search_agent", "patch_executor"):
            assert node not in THINKING_NODES


class TestNodeFromEvent:
    """Tests for node_from_event — LangGraph event → node name extraction."""

    def test_chain_event_uses_name_field(self) -> None:
        """on_chain_start events carry the node in event['name']."""
        event = {"event": "on_chain_start", "name": "cluster_inspector", "metadata": {}}
        assert node_from_event(event) == "cluster_inspector"

    def test_tool_event_prefers_metadata_langgraph_node(self) -> None:
        """on_tool_start events carry the node in metadata.langgraph_node."""
        event = {
            "event": "on_tool_start",
            "name": "get_pod_status",
            "metadata": {"langgraph_node": "cluster_inspector"},
        }
        assert node_from_event(event) == "cluster_inspector"

    def test_model_stream_event_uses_metadata(self) -> None:
        """on_chat_model_stream events carry the node in metadata.langgraph_node."""
        event = {
            "event": "on_chat_model_stream",
            "name": "__root__",
            "metadata": {"langgraph_node": "diagnosis_supervisor_plan"},
        }
        assert node_from_event(event) == "diagnosis_supervisor_plan"

    def test_missing_metadata_falls_back_to_name(self) -> None:
        """Falls back to event['name'] when metadata has no langgraph_node."""
        event = {"event": "on_chain_end", "name": "patch_executor", "metadata": {}}
        assert node_from_event(event) == "patch_executor"

    def test_entirely_missing_metadata_handled(self) -> None:
        """No KeyError when metadata key is absent from the event dict."""
        event = {"event": "on_chain_start", "name": "hitl_gate"}
        assert node_from_event(event) == "hitl_gate"

    def test_empty_event_returns_empty_string(self) -> None:
        """Returns empty string when neither name nor metadata is present."""
        assert node_from_event({}) == ""


class TestExtractToken:
    """Tests for extract_token — pulling text from on_chat_model_stream events."""

    def _chunk(self, content: Any) -> Any:
        """Build a mock chunk object with a content attribute."""
        obj = MagicMock()
        obj.content = content
        return obj

    def test_string_content_returned_directly(self) -> None:
        """When chunk.content is a plain string, it is returned as-is."""
        event = {"data": {"chunk": self._chunk("Hello world")}}
        assert extract_token(event) == "Hello world"

    def test_list_content_joined(self) -> None:
        """List content blocks are concatenated into one string."""
        event = {"data": {"chunk": self._chunk(["foo", " ", "bar"])}}
        assert extract_token(event) == "foo bar"

    def test_list_with_dict_blocks_extracts_text(self) -> None:
        """Dict blocks with 'text' key are extracted correctly."""
        event = {"data": {"chunk": self._chunk([{"text": "hello"}, {"text": " world"}])}}
        assert extract_token(event) == "hello world"

    def test_missing_chunk_returns_empty(self) -> None:
        """Returns '' when data.chunk is absent."""
        assert extract_token({"data": {}}) == ""

    def test_missing_data_returns_empty(self) -> None:
        """Returns '' when the event has no 'data' key."""
        assert extract_token({}) == ""

    def test_none_content_returns_empty(self) -> None:
        """Returns '' when chunk.content is None."""
        chunk = MagicMock()
        chunk.content = None
        assert extract_token({"data": {"chunk": chunk}}) == ""

    def test_empty_string_content_returns_empty(self) -> None:
        """Returns '' when chunk.content is an empty string."""
        event = {"data": {"chunk": self._chunk("")}}
        assert extract_token(event) == ""


class TestMakeEvent:
    """Tests for make_event — StatusEvent construction from node name."""

    def test_creates_status_event(self) -> None:
        """make_event returns a StatusEvent instance."""
        event = make_event(EventType.AGENT_START, "cluster_inspector", "Started.")
        assert isinstance(event, StatusEvent)

    def test_resolves_agent_name(self) -> None:
        """Agent name is resolved via resolve_agent_name."""
        event = make_event(
            EventType.AGENT_START, "diagnosis_supervisor_plan", "Planning."
        )
        assert event.agent_name == "diagnosis_supervisor"

    def test_resolves_team(self) -> None:
        """Team is resolved via resolve_team."""
        event = make_event(EventType.TOOL_CALL, "cluster_inspector", "Calling tool.")
        assert event.team == "troubleshoot"

    def test_patching_team_resolution(self) -> None:
        """patch_executor resolves to team='patching'."""
        event = make_event(EventType.TOOL_CALL, "patch_executor", "Executing.")
        assert event.team == "patching"

    def test_payload_included_when_provided(self) -> None:
        """Payload is included in the constructed event."""
        payload = {"plan": {"steps": []}}
        event = make_event(EventType.HITL_REQUIRED, "hitl_gate", "HITL.", payload)
        assert event.payload == payload

    def test_payload_defaults_to_none(self) -> None:
        """payload is None by default."""
        event = make_event(EventType.AGENT_COMPLETE, "rag_agent", "Done.")
        assert event.payload is None

    def test_timestamp_is_set(self) -> None:
        """timestamp is populated automatically."""
        event = make_event(EventType.AGENT_START, "rag_agent", "Started.")
        assert event.timestamp is not None


class TestExtractInterruptPayload:
    """Tests for extract_interrupt_payload — HITL interrupt value unwrapping."""

    def test_raw_dict_with_hitl_type(self) -> None:
        """Direct dict with type='hitl_required' is returned as-is."""
        value = {"type": "hitl_required", "plan": {"steps": []}}
        result = extract_interrupt_payload(value)
        assert result == value

    def test_tuple_wrapped_dict(self) -> None:
        """Dict wrapped in a tuple is unwrapped correctly."""
        inner = {"type": "hitl_required", "plan": {}}
        result = extract_interrupt_payload((inner,))
        assert result == inner

    def test_list_wrapped_dict(self) -> None:
        """Dict wrapped in a list is unwrapped correctly."""
        inner = {"type": "hitl_required", "plan": {}}
        result = extract_interrupt_payload([inner])
        assert result == inner

    def test_interrupt_object_with_value_attribute(self) -> None:
        """Interrupt object with .value containing the dict is unwrapped."""
        inner = {"type": "hitl_required", "plan": {}}
        interrupt_obj = SimpleNamespace(value=inner)
        result = extract_interrupt_payload(interrupt_obj)
        assert result == inner

    def test_interrupt_object_wrapping_tuple(self) -> None:
        """Interrupt object wrapping a tuple is doubly unwrapped."""
        inner = {"type": "hitl_required", "plan": {}}
        interrupt_obj = SimpleNamespace(value=(inner,))
        result = extract_interrupt_payload(interrupt_obj)
        assert result == inner

    def test_wrong_type_value_returns_none(self) -> None:
        """Dict with type != 'hitl_required' returns None."""
        result = extract_interrupt_payload({"type": "something_else"})
        assert result is None

    def test_non_dict_inner_returns_none(self) -> None:
        """Non-dict inner value returns None."""
        assert extract_interrupt_payload("not a dict") is None
        assert extract_interrupt_payload(42) is None
        assert extract_interrupt_payload(None) is None

    def test_empty_tuple_returns_none(self) -> None:
        """Empty tuple returns None (no inner element to unwrap)."""
        assert extract_interrupt_payload(()) is None


class TestNormaliseToolHelpers:
    """Tests for normalise_tool_args and normalise_tool_result."""

    # normalise_tool_args

    def test_dict_input_returned_unchanged(self) -> None:
        """A dict input is returned as-is."""
        args = {"namespace": "production", "pod_name": "my-pod"}
        assert normalise_tool_args(args) == args

    def test_string_input_wrapped_in_query_key(self) -> None:
        """A string input is wrapped as {'query': <string>}."""
        result = normalise_tool_args("crashloopbackoff symptoms")
        assert result == {"query": "crashloopbackoff symptoms"}

    def test_none_input_returns_dict_with_empty_string(self) -> None:
        """None input produces {'input': ''}."""
        result = normalise_tool_args(None)
        assert result == {"input": ""}

    def test_arbitrary_object_wrapped(self) -> None:
        """Non-dict non-string values are stringified."""
        result = normalise_tool_args(42)
        assert isinstance(result, dict)

    # normalise_tool_result

    def test_dict_result_preserved(self) -> None:
        """Dict result is included under 'result' key."""
        raw = {"pods": ["pod-1"]}
        out = normalise_tool_result("get_pod_status", raw)
        assert out["tool_name"] == "get_pod_status"
        assert out["result"] == raw

    def test_string_result_preserved(self) -> None:
        """String result is included under 'result' key."""
        out = normalise_tool_result("pinecone_query", "some result text")
        assert out["result"] == "some result text"

    def test_object_with_content_attr(self) -> None:
        """Objects with .content attribute use content as the result."""
        msg = MagicMock()
        msg.content = "tool returned this"
        out = normalise_tool_result("tavily_search", msg)
        assert out["result"] == "tool returned this"

    def test_tool_name_always_present(self) -> None:
        """tool_name is always present in the returned dict."""
        out = normalise_tool_result("restart_pod", {"ok": True})
        assert out["tool_name"] == "restart_pod"
