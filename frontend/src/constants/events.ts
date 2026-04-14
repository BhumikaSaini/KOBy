export enum EventType {
  /** An agent has begun executing. */
  AGENT_START = "agent_start",

  /**
   * A streaming LLM token chunk from a supervisor or agent.
   * These are NOT added as new timeline entries — the frontend appends
   * each token to the existing AGENT_THINKING entry for that agent.
   */
  AGENT_THINKING = "agent_thinking",

  /** An agent is about to invoke a tool (MCP or LangChain). */
  TOOL_CALL = "tool_call",

  /** A tool returned a result to an agent. */
  TOOL_RESULT = "tool_result",

  /** An agent has finished and produced its output. */
  AGENT_COMPLETE = "agent_complete",

  /**
   * The HITL gate has fired; execution is suspended pending human input.
   * The event payload carries the serialised PatchPlan for the approval UI.
   */
  HITL_REQUIRED = "hitl_required",

  /**
   * An unrecoverable error occurred.
   * Always visible in the UI — never collapsed by group state.
   */
  ERROR = "error",

  /** The cluster state has been reset to baseline. */
  RESET_COMPLETE = "reset_complete",
}

/** Ordered list used by the router component to map EventType → component. */
export const ALL_EVENT_TYPES = Object.values(EventType) as EventType[];
