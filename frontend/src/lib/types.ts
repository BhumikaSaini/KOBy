/**
 * TypeScript type mirrors for all Pydantic backend models.
 *
 * These types match the JSON shapes emitted by the backend exactly.
 * EventType is imported from constants/events.ts — not redefined here.
 *
 * Keep in sync with:
 *   backend/models/event.py
 *   backend/models/contract/shared.py
 *   backend/models/contract/diagnosis.py
 *   backend/models/contract/patching.py
 */
import { EventType } from "@/constants/events";

// Shared contracts

/**
 * Self-evaluation result produced by any quality-gate node.
 * Mirrors backend QualityAssessment.
 */
export interface QualityAssessment {
  passed: boolean;
  /** Confidence score in [0, 1]. */
  confidence: number;
  /** Aspects that are missing or uncertain. */
  gaps: string[];
  /** One of "proceed" | "retry" | "escalate". */
  recommendation: string;
}

/**
 * A single item in the orchestrator's TODO list.
 * Mirrors backend TodoItem.
 */
export interface TodoItem {
  id: string;
  description: string;
  /** "pending" | "in_progress" | "done" | "failed" */
  status: string;
  assigned_to: string;
  result: string | null;
}

// Event models

/**
 * A single SSE event emitted by the agent system.
 * Mirrors backend StatusEvent.
 */
export interface StatusEvent {
  type: EventType;
  /** Canonical agent name, e.g. "cluster_inspector". */
  agent_name: string;
  /** One of "orchestrator" | "troubleshoot" | "patching". */
  team: string;
  /** Human-readable summary shown in the timeline. */
  message: string;
  /** Optional structured data. HITL_REQUIRED carries the PatchPlan here. */
  payload: Record<string, unknown> | null;
  /** ISO 8601 datetime string (UTC). */
  timestamp: string;
}

// Diagnosis contracts

/** Mirrors backend DiagnosisResult. */
export interface DiagnosisResult {
  diagnosis: string;
  confidence: number;
  evidence: string[];
  gaps: string[];
  quality_assessment: QualityAssessment;
}

// Patching contracts

/**
 * A single step in a remediation plan.
 * Mirrors backend PatchStep.
 */
export interface PatchStep {
  /** Exact MCP write tool name, e.g. "restart_pod". */
  tool_name: string;
  /** Keyword arguments passed verbatim to the MCP tool. */
  params: Record<string, unknown>;
  /** Human-readable description shown in the HITL UI. */
  description: string;
}

/**
 * An ordered remediation plan.
 * Mirrors backend PatchPlan.
 * Surfaced in the HITL approval card.
 */
export interface PatchPlan {
  steps: PatchStep[];
  rationale: string;
}

/** Mirrors backend ValidationResult. */
export interface ValidationResult {
  passed: boolean;
  symptoms_resolved: string[];
  symptoms_remaining: string[];
  evidence: string;
  quality_assessment: QualityAssessment;
}

// API request/response shapes

/** Body sent to POST /api/run. */
export interface RunRequest {
  session_id: string;
  symptoms: string;
  scenario: string;
  initial_cluster_info?: string | null;
}

/** Body sent to POST /api/resume. */
export interface ResumeRequest {
  session_id: string;
  /** "approved" | "edited" | "rejected" */
  decision: string;
  edits?: Record<string, unknown> | null;
}

/** Response from POST /api/reset. */
export interface ResetResponse {
  status: string;
}

// UI helpers

/**
 * Colour tokens for each team, used by timeline components.
 * team → Tailwind class objects.
 */
export type TeamColorSet = {
  bg: string;
  text: string;
  border: string;
  dot: string;
  badge: string;
};

/** Maps team name → Tailwind colour classes. */
export const TEAM_COLORS: Record<string, TeamColorSet> = {
  orchestrator: {
    bg: "bg-purple-50",
    text: "text-purple-700",
    border: "border-purple-200",
    dot: "bg-purple-500",
    badge: "bg-purple-100 text-purple-700 border-purple-200",
  },
  troubleshoot: {
    bg: "bg-blue-50",
    text: "text-blue-700",
    border: "border-blue-200",
    dot: "bg-blue-500",
    badge: "bg-blue-100 text-blue-700 border-blue-200",
  },
  patching: {
    bg: "bg-orange-50",
    text: "text-orange-700",
    border: "border-orange-200",
    dot: "bg-orange-500",
    badge: "bg-orange-100 text-orange-700 border-orange-200",
  },
  hitl: {
    bg: "bg-amber-50",
    text: "text-amber-700",
    border: "border-amber-200",
    dot: "bg-amber-500",
    badge: "bg-amber-100 text-amber-700 border-amber-200",
  },
  error: {
    bg: "bg-red-50",
    text: "text-red-700",
    border: "border-red-200",
    dot: "bg-red-500",
    badge: "bg-red-100 text-red-700 border-red-200",
  },
  default: {
    bg: "bg-gray-50",
    text: "text-gray-700",
    border: "border-gray-200",
    dot: "bg-gray-400",
    badge: "bg-gray-100 text-gray-700 border-gray-200",
  },
};

/**
 * Get colour tokens for a given team name.
 *
 * @param team - Team string from StatusEvent ("orchestrator" | "troubleshoot" | "patching")
 * @returns Tailwind class set for that team.
 */
export function getTeamColors(team: string): TeamColorSet {
  return TEAM_COLORS[team] ?? TEAM_COLORS.default;
}
