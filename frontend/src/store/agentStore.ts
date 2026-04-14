import { create } from "zustand";

import { EventType } from "@/constants/events";
import type { StatusEvent } from "@/lib/types";

// Types

export interface AgentStoreState {
  /** Flat ordered list of all events. */
  events: StatusEvent[];
  /**
   * Events grouped by agent_name.
   * Updated atomically with `events` in every write.
   */
  groupedEvents: Map<string, StatusEvent[]>;

  /**
   * Append a new event to both `events` and `groupedEvents`.
   *
   * @param event - The StatusEvent received from the SSE stream.
   */
  addEvent: (event: StatusEvent) => void;

  /**
   * Append a thinking token to the most recent AGENT_THINKING event for
   * the given agent. If no such event exists yet, creates a new one.
   *
   * Batched: the store update is deferred up to 50 ms to prevent a
   * re-render per token.
   *
   * @param agentName - Canonical agent name identifying which entry to append to.
   * @param team      - Team string for the event (used when creating a new entry).
   * @param token     - The text token to append.
   */
  appendThinkingToken: (
    agentName: string,
    team: string,
    token: string
  ) => void;

  /**
   * Mark the AGENT_THINKING entry for the given agent as complete.
   * Removes the blinking-cursor class from the entry's message.
   *
   * @param agentName - Canonical agent name.
   */
  finaliseThinking: (agentName: string) => void;

  /** Clear all events and reset the grouped view. */
  clearEvents: () => void;
}

// Helpers

/**
 * Rebuild groupedEvents from a flat events array.
 *
 * Uses a plain object internally and converts to Map so downstream
 * components can use Map.get() safely.
 *
 * @param events - Flat list of StatusEvents.
 * @returns New Map<agent_name, StatusEvent[]>.
 */
function buildGrouped(events: StatusEvent[]): Map<string, StatusEvent[]> {
  const acc: Record<string, StatusEvent[]> = {};
  for (const ev of events) {
    if (!acc[ev.agent_name]) {
      acc[ev.agent_name] = [];
    }
    acc[ev.agent_name].push(ev);
  }
  return new Map(Object.entries(acc));
}

// Batching state (module-level, outside Zustand)

/**
 * Pending token buffer keyed by agent_name.
 * Drained every BATCH_INTERVAL_MS by the scheduler.
 */
const _pendingTokens: Map<string, { team: string; buffer: string }> = new Map();

/** Flush interval in milliseconds. */
const BATCH_INTERVAL_MS = 50;

/** Whether a flush has been scheduled and not yet fired. */
let _flushScheduled = false;

// Store

export const useAgentStore = create<AgentStoreState>((set, get) => {
  // Internal flush implementation
  /**
   * Flush accumulated token buffers into the Zustand state in one write.
   *
   * Called by the setTimeout scheduler after BATCH_INTERVAL_MS.
   */
  function _flushTokens(): void {
    _flushScheduled = false;
    if (_pendingTokens.size === 0) return;

    const snapshot = new Map(_pendingTokens);
    _pendingTokens.clear();

    set((state) => {
      // Work on a mutable copy of the events array.
      const events = [...state.events];

      for (const [agentName, { team, buffer }] of snapshot) {
        // Find the most recent AGENT_THINKING event for this agent.
        let found = false;
        for (let i = events.length - 1; i >= 0; i--) {
          const ev = events[i];
          if (
            ev.agent_name === agentName &&
            ev.type === EventType.AGENT_THINKING
          ) {
            // Append the buffered text to the existing message.
            events[i] = { ...ev, message: ev.message + buffer };
            found = true;
            break;
          }
        }

        if (!found) {
          // No existing AGENT_THINKING event — create a seed entry.
          const seedEvent: StatusEvent = {
            type: EventType.AGENT_THINKING,
            agent_name: agentName,
            team,
            message: buffer,
            payload: null,
            timestamp: new Date().toISOString(),
          };
          events.push(seedEvent);
        }
      }

      return { events, groupedEvents: buildGrouped(events) };
    });
  }

  return {
    events: [],
    groupedEvents: new Map(),

    addEvent(event) {
      set((state) => {
        const events = [...state.events, event];
        return { events, groupedEvents: buildGrouped(events) };
      });
    },

    appendThinkingToken(agentName, team, token) {
      // Accumulate token in module-level buffer (outside Zustand).
      const existing = _pendingTokens.get(agentName);
      if (existing) {
        existing.buffer += token;
      } else {
        _pendingTokens.set(agentName, { team, buffer: token });
      }

      // Schedule a single flush if one isn't pending.
      if (!_flushScheduled) {
        _flushScheduled = true;
        setTimeout(_flushTokens, BATCH_INTERVAL_MS);
      }
    },

    finaliseThinking(agentName) {
      // Flush any remaining buffer immediately before marking complete.
      if (_pendingTokens.has(_pendingTokens.keys().next().value ?? "")) {
        _flushTokens();
      }

      set((state) => {
        let changed = false;
        const events = state.events.map((ev) => {
          if (
            ev.agent_name === agentName &&
            ev.type === EventType.AGENT_THINKING
          ) {
            changed = true;
            // Payload flag tells AgentThinkingEvent to remove the cursor class.
            return {
              ...ev,
              payload: { ...((ev.payload as Record<string, unknown>) ?? {}), streaming_complete: true },
            };
          }
          return ev;
        });

        if (!changed) return state;
        return { events, groupedEvents: buildGrouped(events) };
      });
    },

    clearEvents() {
      _pendingTokens.clear();
      _flushScheduled = false;
      set({ events: [], groupedEvents: new Map() });
    },
  };
});
