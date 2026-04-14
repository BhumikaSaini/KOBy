import { create } from "zustand";

import type { PatchPlan } from "@/lib/types";

// Types

export interface SessionStoreState {
  /** Caller-generated UUID for the current run. Null when no run is active. */
  sessionId: string | null;

  /** Whether the agent system is currently running (SSE stream is open). */
  isRunning: boolean;

  /**
   * Current orchestration phase.
   * Mirrors OrchestratorState.current_phase on the backend.
   * One of: "idle" | "diagnosing" | "patching" | "done" | "failed".
   */
  currentPhase: string;

  /**
   * HITL patch plan payload.
   * Non-null while the HITL gate is suspended and awaiting user input.
   * Set on HITL_REQUIRED event; cleared after resume() is called.
   */
  hitlPayload: PatchPlan | null;

  /** The scenario name selected by the user. */
  activeScenario: string;

  /**
   * Initialise a new session.
   *
   * @param sessionId - Unique string ID for this run.
   * @param scenario  - Scenario name loaded for this run.
   */
  setSession: (sessionId: string, scenario: string) => void;

  /**
   * Update the current orchestration phase.
   *
   * @param phase - New phase string.
   */
  setPhase: (phase: string) => void;

  /**
   * Store the HITL payload when the gate fires.
   *
   * @param plan - The PatchPlan to show in the approval UI, or null to clear.
   */
  setHitlPayload: (plan: PatchPlan | null) => void;

  /**
   * Mark the run as running or not running.
   *
   * @param running - True when the SSE stream is open and events are flowing.
   */
  setRunning: (running: boolean) => void;

  /**
   * Reset all session state to initial values.
   * Called when the user presses Reset or starts a new run.
   */
  reset: () => void;
}

// Initial state

const INITIAL_STATE: Pick<
  SessionStoreState,
  | "sessionId"
  | "isRunning"
  | "currentPhase"
  | "hitlPayload"
  | "activeScenario"
> = {
  sessionId: null,
  isRunning: false,
  currentPhase: "idle",
  hitlPayload: null,
  activeScenario: "",
};

// Store

export const useSessionStore = create<SessionStoreState>((set) => ({
  ...INITIAL_STATE,

  setSession(sessionId, scenario) {
    set({
      sessionId,
      activeScenario: scenario,
      isRunning: true,
      currentPhase: "diagnosing",
      hitlPayload: null,
    });
  },

  setPhase(phase) {
    set({ currentPhase: phase });
  },

  setHitlPayload(plan) {
    set({ hitlPayload: plan });
  },

  setRunning(running) {
    set({ isRunning: running });
  },

  reset() {
    set({ ...INITIAL_STATE });
  },
}));
