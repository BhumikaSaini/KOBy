import { useCallback } from "react";

import { useResetMutation, useResumeMutation } from "@/lib/api";
import { useAgentStore } from "@/store/agentStore";
import { useSessionStore } from "@/store/sessionStore";
import { useSSE } from "./useSSE";

// Inline UUID v4 (avoids adding the uuid package as a dep)

/**
 * Generate a simple RFC-4122 v4 UUID.
 *
 * Uses crypto.randomUUID() when available (all modern browsers/Node 14.17+),
 * falling back to a Math.random() implementation for older environments.
 *
 * @returns UUID string, e.g. "550e8400-e29b-41d4-a716-446655440000".
 */
function generateSessionId(): string {
  if (
    typeof crypto !== "undefined" &&
    typeof crypto.randomUUID === "function"
  ) {
    return crypto.randomUUID();
  }
  // Fallback — not cryptographically strong but sufficient for session IDs.
  return "xxxxxxxx-xxxx-4xxx-yxxx-xxxxxxxxxxxx".replace(/[xy]/g, (c) => {
    const r = (Math.random() * 16) | 0;
    const v = c === "x" ? r : (r & 0x3) | 0x8;
    return v.toString(16);
  });
}

// Hook

/**
 * Shape returned by useAgentRun.
 */
export interface UseAgentRunResult {
  /**
   * Start a new agent run.
   *
   * @param symptoms - Free-text description of the cluster problem.
   * @param scenario - Scenario name (e.g. "crashloopbackoff").
   */
  start: (symptoms: string, scenario: string) => void;

  /**
   * Resume execution after the HITL gate.
   *
   * @param decision - "approved" | "edited" | "rejected".
   * @param edits    - Per-step param overrides when decision === "edited".
   */
  resume: (
    decision: string,
    edits?: Record<string, unknown> | null
  ) => Promise<void>;

  /**
   * Reset the cluster state and clear the UI.
   * Disabled (no-op) while a run is in progress.
   */
  reset: () => Promise<void>;
}

export function useAgentRun(): UseAgentRunResult {
  const { openSSE } = useSSE();
  const clearEvents = useAgentStore((s) => s.clearEvents);
  const setSession = useSessionStore((s) => s.setSession);
  const setRunning = useSessionStore((s) => s.setRunning);
  const setHitlPayload = useSessionStore((s) => s.setHitlPayload);
  const sessionId = useSessionStore((s) => s.sessionId);
  const isRunning = useSessionStore((s) => s.isRunning);
  const resetSession = useSessionStore((s) => s.reset);

  const resumeMutation = useResumeMutation();
  const resetMutation = useResetMutation();

  // start

  const start = useCallback(
    (symptoms: string, scenario: string): void => {
      const newSessionId = generateSessionId();

      // Initialise session state first.
      setSession(newSessionId, scenario);

      // Clear any events from a previous run.
      clearEvents();

      // Open the SSE stream. The hook pipes events into Zustand automatically.
      openSSE({
        kind: "run",
        url: "/api/run",
        body: {
          session_id: newSessionId,
          symptoms,
          scenario,
          initial_cluster_info: null,
        },
      });
    },
    [openSSE, setSession, clearEvents]
  );

  // resume

  const resume = useCallback(
    async (
      decision: string,
      edits?: Record<string, unknown> | null
    ): Promise<void> => {
      if (!sessionId) return;

      // Clear the HITL card immediately for responsive feedback.
      setHitlPayload(null);
      setRunning(true);

      // POST the decision to the backend, then open a new SSE stream for
      // the resumed execution.
      await resumeMutation.mutateAsync({
        session_id: sessionId,
        decision,
        edits: edits ?? null,
      });

      // Open a new SSE connection for the resumed run.
      openSSE({
        kind: "resume",
        url: "/api/resume",
        body: {
          session_id: sessionId,
          decision,
          edits: edits ?? null,
        },
      });
    },
    [sessionId, openSSE, resumeMutation, setHitlPayload, setRunning]
  );

  // reset

  const reset = useCallback(async (): Promise<void> => {
    if (isRunning) return; // Guard: disabled while running.

    await resetMutation.mutateAsync();

    // Clear stores after the backend confirms the reset.
    clearEvents();
    resetSession();
  }, [isRunning, resetMutation, clearEvents, resetSession]);

  return { start, resume, reset };
}
