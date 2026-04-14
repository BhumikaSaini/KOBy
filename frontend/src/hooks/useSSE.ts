import { fetchEventSource } from "@microsoft/fetch-event-source";
import { useCallback, useRef } from "react";

import { EventType } from "@/constants/events";
import type { PatchPlan, StatusEvent } from "@/lib/types";
import { useAgentStore } from "@/store/agentStore";
import { useSessionStore } from "@/store/sessionStore";

// Types

/** The URL path to stream events from. */
type SSESource =
  | { kind: "run"; url: "/api/run"; body: object }
  | { kind: "resume"; url: "/api/resume"; body: object };

/** Function returned by openSSE that closes the connection. */
type CloseSSEFn = () => void;

// Constants

/**
 * The orchestrator AGENT_COMPLETE event agent name.
 * The SSE stream is closed when this specific agent completes.
 */
const ORCHESTRATOR_AGENT = "orchestrator";

// Hook

/**
 * useSSE provides the openSSE function used by useAgentRun to open
 * and manage the SSE connection lifecycle.
 *
 * @returns Object with { openSSE } function.
 */
export function useSSE(): { openSSE: (source: SSESource) => CloseSSEFn } {
  const addEvent = useAgentStore((s) => s.addEvent);
  const appendThinkingToken = useAgentStore((s) => s.appendThinkingToken);
  const finaliseThinking = useAgentStore((s) => s.finaliseThinking);
  const clearEvents = useAgentStore((s) => s.clearEvents);
  const setHitlPayload = useSessionStore((s) => s.setHitlPayload);
  const setRunning = useSessionStore((s) => s.setRunning);

  // AbortController ref so we can cancel the fetch from outside.
  const abortRef = useRef<AbortController | null>(null);

  const openSSE = useCallback(
    (source: SSESource): CloseSSEFn => {
      // Cancel any existing open connection first.
      if (abortRef.current) {
        abortRef.current.abort();
      }
      const ctrl = new AbortController();
      abortRef.current = ctrl;

      /**
       * Process a single parsed StatusEvent.
       * Routes to the appropriate store action based on EventType.
       */
      function handleEvent(event: StatusEvent): void {
        switch (event.type) {
          case EventType.AGENT_THINKING: {
            // Append token to existing entry — do NOT add a new event.
            appendThinkingToken(event.agent_name, event.team, event.message);
            break;
          }

          case EventType.HITL_REQUIRED: {
            // Surface the PatchPlan payload to the approval UI.
            const plan = event.payload?.patch_plan as PatchPlan | undefined;
            if (plan) {
              setHitlPayload(plan);
            }
            // Also add the event to the timeline so the HITL card renders
            // at the correct position in the feed.
            addEvent(event);
            break;
          }

          case EventType.AGENT_COMPLETE: {
            // Remove the blinking cursor for this agent's thinking entry.
            finaliseThinking(event.agent_name);
            addEvent(event);
            // Close the stream when the top-level orchestrator completes.
            if (event.agent_name === ORCHESTRATOR_AGENT) {
              setRunning(false);
              ctrl.abort();
            }
            break;
          }

          case EventType.ERROR: {
            addEvent(event);
            setRunning(false);
            ctrl.abort();
            break;
          }

          case EventType.RESET_COMPLETE: {
            clearEvents();
            addEvent(event);
            setRunning(false);
            break;
          }

          default: {
            addEvent(event);
          }
        }
      }

      // Open the SSE connection.
      void fetchEventSource(source.url, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify(source.body),
        signal: ctrl.signal,
        openWhenHidden: true, // Keep streaming when tab is backgrounded.

        async onopen(response) {
          if (!response.ok) {
            // Do not reconnect — surface error to the user instead.
            const detail = await response.text();
            const errEvent: StatusEvent = {
              type: EventType.ERROR,
              agent_name: "system",
              team: "orchestrator",
              message: `Failed to start run: HTTP ${response.status} — ${detail}`,
              payload: null,
              timestamp: new Date().toISOString(),
            };
            addEvent(errEvent);
            setRunning(false);
            throw new Error(errEvent.message);
          }
        },

        onmessage(msg) {
          if (!msg.data) return;
          try {
            const event = JSON.parse(msg.data) as StatusEvent;
            handleEvent(event);
          } catch (parseErr) {
            console.error("useSSE: failed to parse SSE message", msg.data, parseErr);
          }
        },

        onerror(err) {
          // fetchEventSource retries on network errors by default.
          // We override: if the connection was intentionally aborted, do nothing.
          // For unexpected errors, surface to timeline and stop.
          if (ctrl.signal.aborted) return;
          console.error("useSSE: connection error", err);
          const errEvent: StatusEvent = {
            type: EventType.ERROR,
            agent_name: "system",
            team: "orchestrator",
            message: `SSE connection lost: ${err instanceof Error ? err.message : String(err)}`,
            payload: null,
            timestamp: new Date().toISOString(),
          };
          addEvent(errEvent);
          setRunning(false);
          // Throw to prevent fetchEventSource from auto-reconnecting.
          throw err;
        },

        onclose() {
          // Called when the server closes the connection gracefully.
          setRunning(false);
        },
      });

      // Return a close function that the caller can use to cancel.
      return () => {
        ctrl.abort();
        setRunning(false);
      };
    },
    [addEvent, appendThinkingToken, finaliseThinking, clearEvents, setHitlPayload, setRunning]
  );

  return { openSSE };
}
