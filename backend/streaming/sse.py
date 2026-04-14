"""SSE streaming layer — async generator that wraps LangGraph astream_events.

This module provides two public symbols:

``format_sse(event: StatusEvent) -> str``
    Serialises a ``StatusEvent`` as a newline-delimited SSE string.

``stream_graph_events(graph, input_state, config) -> AsyncIterator[str]``
    Streams a compiled LangGraph run as SSE-formatted ``StatusEvent``
    strings yielded one at a time to the caller (FastAPI ``StreamingResponse``).

LangGraph event → StatusEvent mapping
--------------------------------------

============================  =============================================
LangGraph event kind          StatusEvent type emitted
============================  =============================================
on_chain_start                AGENT_START    (tracked nodes only)
on_chat_model_stream          AGENT_THINKING (supervisor nodes only)
on_chain_end                  AGENT_COMPLETE (tracked nodes only)
on_chain_stream __interrupt__ HITL_REQUIRED
on_tool_start                 TOOL_CALL
on_tool_end                   TOOL_RESULT
GraphInterrupt exception      HITL_REQUIRED
(loop end — normal run)       AGENT_COMPLETE (final)
============================  =============================================

HITL interrupt detection
------------------------
LangGraph surfaces ``interrupt()`` in ``astream_events`` in one of three ways
depending on the installed version and graph topology:

1. An ``on_chain_stream`` event whose ``data["chunk"]`` contains
   ``{"__interrupt__": <interrupt_tuple>}``.
2. An ``on_chain_end`` event whose ``data["output"]`` contains the interrupt
   payload dict or a ``{"__interrupt__": ...}`` key.
3. A ``GraphInterrupt`` / ``NodeInterrupt`` exception propagated from the
   iterator after the stream drains.

All three are handled.  A ``_hitl_emitted`` flag prevents duplicate events.

Events already in state["events"]
----------------------------------
Node functions append ``StatusEvent`` objects directly to state as they
execute.  Those pre-accumulated events are **not** re-emitted here.  The SSE
layer only maps the live ``astream_events`` output it observes.

Allowed imports: models/ only (hard rule — do NOT import from agents/).
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, AsyncIterator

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
)

logger = logging.getLogger(__name__)

# Exception type names that represent a HITL interrupt

_INTERRUPT_EXC_NAMES: frozenset[str] = frozenset(
    {"GraphInterrupt", "NodeInterrupt"}
)


# Public helpers


def format_sse(event: StatusEvent) -> str:
    """Serialise a ``StatusEvent`` as a newline-delimited SSE string.

    Produces the standard ``data: <json>\\n\\n`` format consumed by
    ``@microsoft/fetch-event-source`` on the frontend.

    Args:
        event: A fully populated ``StatusEvent`` instance.

    Returns:
        A string of the form ``"data: {<json>}\\n\\n"``.
    """
    return f"data: {event.model_dump_json()}\n\n"


# Public async generator


async def stream_graph_events(
    graph: Any,
    input_state: Any,
    config: dict[str, Any],
) -> AsyncIterator[str]:
    """Stream a compiled LangGraph run as SSE-formatted ``StatusEvent`` strings.

    Wraps ``graph.astream_events(input_state, config, version="v2")`` and
    maps each LangGraph event to zero or one SSE string.

    Sends an SSE keepalive comment (`: ping`) every 15 seconds when no
    events are flowing (e.g. during LLM provider retry back-off) to
    prevent the client from dropping the connection.

    Emits a final ``AGENT_COMPLETE`` from the orchestrator when the graph
    loop ends cleanly (i.e. not via HITL interrupt or an error).

    Args:
        graph: A compiled LangGraph ``CompiledStateGraph`` supporting
            ``astream_events``.
        input_state: The initial state dict passed to the graph.
        config: LangGraph run config; must include
            ``{"configurable": {"thread_id": <session_id>}}``.

    Yields:
        Newline-delimited SSE strings (``"data: {<json>}\\n\\n"``).
    """
    import asyncio

    _hitl_emitted: bool = False
    _final_complete_emitted: bool = False

    # Sentinel object pushed into the queue when the producer finishes.
    _DONE = object()

    # Queue that decouples the LangGraph producer from the SSE consumer.
    # maxsize=0 means unbounded — we never want the producer to block.
    queue: asyncio.Queue = asyncio.Queue()

    async def _producer() -> None:
        """Run the LangGraph event stream and push events into the queue."""
        try:
            async for raw_event in graph.astream_events(
                input_state,
                config,
                version="v2",
            ):
                await queue.put(("event", raw_event, None))
        except Exception as exc:  # noqa: BLE001
            await queue.put(("error", None, exc))
        finally:
            await queue.put(("done", None, None))

    # Start the producer as a background task.
    producer_task = asyncio.create_task(_producer())

    try:
        while True:
            try:
                # Wait up to 15 seconds for the next event.
                tag, raw_event, exc = await asyncio.wait_for(
                    queue.get(), timeout=15.0
                )
            except asyncio.TimeoutError:
                # No event arrived — send a keepalive comment so the
                # TCP connection stays open during LLM provider retries.
                yield ": ping\n\n"
                continue

            if tag == "done":
                break

            if tag == "error":
                raise exc  # type: ignore[misc]

            # --- Process the raw_event (same logic as before) ---
            kind: str = raw_event.get("event", "")
            name: str = raw_event.get("name", "")
            data: dict[str, Any] = raw_event.get("data") or {}

            # ── on_chain_start → AGENT_START ──────────────────────────────
            if kind == "on_chain_start" and name in TRACKED_NODES:
                yield format_sse(
                    make_event(
                        EventType.AGENT_START,
                        name,
                        f"{name.replace('_', ' ').title()} started.",
                    )
                )
                logger.debug("SSE AGENT_START: node=%s", name)

            # on_chat_model_stream → AGENT_THINKING
            elif kind == "on_chat_model_stream":
                node = node_from_event(raw_event)
                if node in THINKING_NODES:
                    token = extract_token(raw_event)
                    if token:
                        yield format_sse(
                            make_event(
                                EventType.AGENT_THINKING,
                                node,
                                token,
                                payload={"token": token},
                            )
                        )

            # on_chain_end → AGENT_COMPLETE (or HITL_REQUIRED)
            elif kind == "on_chain_end":
                output: Any = data.get("output")

                if not _hitl_emitted and isinstance(output, dict):
                    interrupt_payload = extract_interrupt_payload(output)
                    if interrupt_payload is None:
                        raw_int = output.get("__interrupt__")
                        if raw_int is not None:
                            interrupt_payload = extract_interrupt_payload(raw_int)

                    if interrupt_payload is not None:
                        _hitl_emitted = True
                        yield format_sse(
                            make_event(
                                EventType.HITL_REQUIRED,
                                "hitl_gate",
                                "Human approval required before patch "
                                "execution.",
                                payload=interrupt_payload,
                            )
                        )
                        logger.info("SSE HITL_REQUIRED via on_chain_end.")
                        continue

                if name in TRACKED_NODES:
                    if name == "cannot_diagnose":
                        yield format_sse(
                            make_event(
                                EventType.AGENT_COMPLETE,
                                name,
                                "Unable to produce an actionable diagnosis "
                                "after maximum retries.",
                                payload={"terminal": True, "outcome": "failed"},
                            )
                        )
                        _final_complete_emitted = True
                    else:
                        yield format_sse(
                            make_event(
                                EventType.AGENT_COMPLETE,
                                name,
                                f"{name.replace('_', ' ').title()} completed.",
                            )
                        )
                    logger.debug("SSE AGENT_COMPLETE: node=%s", name)

            # on_chain_stream → HITL_REQUIRED (__interrupt__ chunk)
            elif kind == "on_chain_stream":
                if not _hitl_emitted:
                    chunk: Any = data.get("chunk")
                    if isinstance(chunk, dict):
                        raw_int = chunk.get("__interrupt__")
                        if raw_int is not None:
                            interrupt_payload = extract_interrupt_payload(raw_int)
                            if interrupt_payload is not None:
                                _hitl_emitted = True
                                yield format_sse(
                                    make_event(
                                        EventType.HITL_REQUIRED,
                                        "hitl_gate",
                                        "Human approval required before patch "
                                        "execution.",
                                        payload=interrupt_payload,
                                    )
                                )
                                logger.info(
                                    "SSE HITL_REQUIRED via on_chain_stream "
                                    "__interrupt__."
                                )

            # on_tool_start → TOOL_CALL
            elif kind == "on_tool_start":
                node = node_from_event(raw_event)
                yield format_sse(
                    make_event(
                        EventType.TOOL_CALL,
                        node or "unknown",
                        f"Calling tool: {name}.",
                        payload={
                            "tool_name": name,
                            "args": normalise_tool_args(data.get("input")),
                        },
                    )
                )
                logger.debug("SSE TOOL_CALL: tool=%s node=%s", name, node)

            # on_tool_end → TOOL_RESULT
            elif kind == "on_tool_end":
                node = node_from_event(raw_event)
                yield format_sse(
                    make_event(
                        EventType.TOOL_RESULT,
                        node or "unknown",
                        f"Tool {name} returned a result.",
                        payload=normalise_tool_result(name, data.get("output")),
                    )
                )
                logger.debug("SSE TOOL_RESULT: tool=%s node=%s", name, node)

    except Exception as exc:  # noqa: BLE001
        exc_type = type(exc).__name__
        if exc_type in _INTERRUPT_EXC_NAMES:
            if not _hitl_emitted:
                _hitl_emitted = True
                raw_val = getattr(exc, "value", None) or (
                    exc.args[0] if exc.args else None
                )
                interrupt_payload = (
                    extract_interrupt_payload(raw_val)
                    if raw_val is not None
                    else None
                )
                yield format_sse(
                    make_event(
                        EventType.HITL_REQUIRED,
                        "hitl_gate",
                        "Human approval required before patch execution.",
                        payload=interrupt_payload
                        or {
                            "type": "hitl_required",
                            "patch_plan": {},
                            "session_id": "",
                        },
                    )
                )
                logger.info("SSE HITL_REQUIRED via %s exception.", exc_type)
            return

        logger.exception(
            "stream_graph_events: unhandled exception: %s", exc
        )
        yield format_sse(
            StatusEvent(
                type=EventType.ERROR,
                agent_name="orchestrator",
                team="orchestrator",
                message=f"Unhandled error during graph execution: {exc}",
                payload={"error": str(exc), "error_type": type(exc).__name__},
                timestamp=datetime.now(tz=timezone.utc),
            )
        )
        return

    finally:
        producer_task.cancel()
        try:
            await producer_task
        except asyncio.CancelledError:
            pass

    if not _final_complete_emitted and not _hitl_emitted:
        yield format_sse(
            StatusEvent(
                type=EventType.AGENT_COMPLETE,
                agent_name="orchestrator",
                team="orchestrator",
                message="KOBy run complete.",
                payload={"terminal": True, "outcome": "success"},
                timestamp=datetime.now(tz=timezone.utc),
            )
        )
        logger.info("SSE final AGENT_COMPLETE emitted for completed run.")
