import {
  useMutation,
  useQuery,
  type UseMutationResult,
  type UseQueryResult,
} from "@tanstack/react-query";

import type { ResetResponse, ResumeRequest } from "@/lib/types";

// Base URL

/** All API calls go through Next.js rewrites → /api/... → backend:8000/api/... */
const API_BASE = "/api";

// Raw fetch helpers

/**
 * Fetch the list of available cluster simulation scenarios.
 *
 * @returns Sorted list of scenario name strings.
 * @throws Error if the request fails or the response is not OK.
 */
async function fetchScenarios(): Promise<string[]> {
  const response = await fetch(`${API_BASE}/scenarios`);
  if (!response.ok) {
    throw new Error(
      `GET /api/scenarios failed: ${response.status} ${response.statusText}`
    );
  }
  return response.json() as Promise<string[]>;
}

/**
 * POST /api/resume — inject the HITL decision and resume execution.
 *
 * @param body - ResumeRequest: session_id, decision, optional edits.
 * @returns Empty object on success (backend returns {}).
 * @throws Error if the request fails.
 */
async function postResume(body: ResumeRequest): Promise<void> {
  const response = await fetch(`${API_BASE}/resume`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(body),
  });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(
      `POST /api/resume failed: ${response.status} ${response.statusText} — ${detail}`
    );
  }
}

/**
 * POST /api/reset — reset the MCP cluster state to the scenario baseline.
 *
 * @returns ResetResponse: { status: "ok" }.
 * @throws Error if the request fails.
 */
async function postReset(): Promise<ResetResponse> {
  const response = await fetch(`${API_BASE}/reset`, { method: "POST" });
  if (!response.ok) {
    const detail = await response.text();
    throw new Error(
      `POST /api/reset failed: ${response.status} ${response.statusText} — ${detail}`
    );
  }
  return response.json() as Promise<ResetResponse>;
}

// TanStack Query hooks

/**
 * Query hook for available cluster simulation scenarios.
 *
 * Fetches once on mount and caches the result; the scenario list does not
 * change during a session so staleTime is set to Infinity.
 *
 * @returns UseQueryResult with data: string[] | undefined.
 */
export function useScenarioList(): UseQueryResult<string[], Error> {
  return useQuery<string[], Error>({
    queryKey: ["scenarios"],
    queryFn: fetchScenarios,
    staleTime: Infinity,
  });
}

/**
 * Mutation hook for POST /api/resume.
 *
 * Consumers call mutate(resumeRequest) to inject the HITL decision.
 * The SSE stream opened by useSSE will automatically continue delivering
 * events from the resumed run via the response already open (or a new
 * EventSource opened by useAgentRun after the resume POST completes).
 *
 * @returns UseMutationResult for triggering resume.
 */
export function useResumeMutation(): UseMutationResult<
  void,
  Error,
  ResumeRequest
> {
  return useMutation<void, Error, ResumeRequest>({
    mutationFn: postResume,
  });
}

/**
 * Mutation hook for POST /api/reset.
 *
 * Consumers call mutate() (no arguments) to reset the cluster state.
 *
 * @returns UseMutationResult for triggering reset.
 */
export function useResetMutation(): UseMutationResult<
  ResetResponse,
  Error,
  void
> {
  return useMutation<ResetResponse, Error, void>({
    mutationFn: postReset,
  });
}
