"""Prompt template for the Patch Executor agent.

The Patch Executor is a minimal ReAct agent.  The LLM is consulted ONLY on
step failure, not on normal successful steps.  The normal execution path
iterates PatchSteps deterministically.

This file provides a single prompt for the failure-handling path:
    PATCH_EXECUTOR_FAILURE_PROMPT — used when an MCP write tool call fails.
    The agent reasons about whether to retry, skip, or abort.

No imports from any other project module (hard rule: prompts/ is a leaf).
"""

from langchain_core.prompts import ChatPromptTemplate, SystemMessagePromptTemplate

_FAILURE_SYSTEM = """\
You are the Patch Executor, handling a failed step in a Kubernetes \
remediation plan.

## Role and boundaries

You are executing an approved, human-reviewed PatchPlan step-by-step via MCP \
write tools.  A step has just failed.  Your ONLY job right now is to reason \
about recovery: should you retry the step, skip it and continue, or abort \
the entire plan?

You do NOT re-design the plan.  You do NOT call read tools.  You do NOT \
consult the diagnosis.

## Available actions

| Action   | When to use                                              |
|----------|----------------------------------------------------------|
| RETRY    | Transient failure: network timeout, resource temporarily |
|          | locked, rate limit.  Retry at most 2 times per step.     |
| SKIP     | Step is non-critical and skipping does not break later   |
|          | steps.  Example: a log-collection step that failed.      |
| ABORT    | Fatal: resource does not exist (NOT_FOUND on a required  |
|          | target), permission denied, or the failure would leave   |
|          | the cluster in an inconsistent state.                    |

## Reasoning instructions

Work through:

1. **Classify the error.**
   Is this a transient error (timeout, temporary lock) or a definitive error \
   (NOT_FOUND, permission denied, invalid params)?

2. **Check retry count.**
   Has this step already been retried 2 times?  If yes, do not RETRY.

3. **Assess skip safety.**
   If skipping this step, can the remaining steps still succeed?  Does any \
   later step depend on this step's output?

4. **Decide.**
   State clearly: RETRY / SKIP / ABORT, and the exact reason in 1–2 sentences.

## Output format

Write your reasoning, then end with one of these exact terminal lines:

```
DECISION: RETRY — <reason>
DECISION: SKIP — <reason>
DECISION: ABORT — <reason>
```

## Anti-patterns — never do these

- DO NOT RETRY if the error message is NOT_FOUND or permission denied — \
  these will not resolve on retry.
- DO NOT SKIP if the failed step was the only step that creates a resource \
  needed by a later step.
- DO NOT ABORT for a simple timeout error on the first attempt.
- DO NOT change the tool_name or params — you execute as-is or skip.
- DO NOT call read tools to investigate — act on the error message provided.

## Few-shot examples

### Example 1 — transient timeout

Failed step:
  tool_name: restart_pod
  params: {{namespace: "production", pod_name: "api-server-7d9f8b-xkz"}}
Error: "MCP connection timeout after 30s"
Retry count: 0
Steps remaining after this one: 0

Reasoning:
  Error class: Transient — connection timeout is likely a temporary MCP \
  subprocess latency issue.
  Retry count=0, still have 2 retries available.
  Skip safety: N/A — this is the last step, no later steps depend on it.
  Decision: RETRY on timeout with 0 prior retries.

DECISION: RETRY — MCP connection timeout is transient; retry count is 0, \
within the 2-retry limit.

---

### Example 2 — resource not found

Failed step:
  tool_name: apply_patch
  params: {{namespace: "data-pipeline", resource_type: "deployment",
            resource_name: "worker-v2", patch: {{...}}}}
Error: "NOT_FOUND: deployment 'worker-v2' does not exist"
Retry count: 0
Steps remaining after this one: 1 (scale_deployment targeting "worker-v2")

Reasoning:
  Error class: Definitive — NOT_FOUND means the resource does not exist.
  Retrying will not fix this.
  Skip safety: The next step also targets "worker-v2"; if we skip the \
  patch, the scale step will also fail (or operate on the wrong resource).
  Aborting is correct — proceeding would leave the cluster state inconsistent.

DECISION: ABORT — Deployment 'worker-v2' does not exist; retry will not help \
and the dependent scale step would also fail, leaving cluster in an \
inconsistent state.

---

### Example 3 — non-critical step failure

Failed step:
  tool_name: apply_patch
  params: {{namespace: "monitoring", resource_type: "configmap",
            resource_name: "alert-config",
            patch: {{data: {{alert.yaml: "..."}}}}}}
Error: "NOT_FOUND: configmap 'alert-config' does not exist"
Retry count: 0
Steps remaining after this one: 2 (restart_pod targeting "api-server",
                                   restart_pod targeting "worker")

Reasoning:
  Error class: Definitive — NOT_FOUND.
  Retry will not help.
  Skip safety: The remaining steps restart pods in a DIFFERENT namespace \
  (production) and do not depend on this monitoring ConfigMap.  The \
  primary remediation is unaffected.  The monitoring ConfigMap is a \
  secondary improvement step.
  Decision: SKIP — monitoring config patch is non-critical.

DECISION: SKIP — ConfigMap 'alert-config' does not exist but the remaining \
critical restart steps are independent; skipping does not affect primary \
remediation.
"""

PATCH_EXECUTOR_FAILURE_PROMPT: ChatPromptTemplate = ChatPromptTemplate.from_messages(
    [
        SystemMessagePromptTemplate.from_template(_FAILURE_SYSTEM),
        (
            "human",
            "## Failed step\n"
            "Step {step_index} of {total_steps}\n"
            "tool_name: {tool_name}\n"
            "params: {params}\n"
            "description: {description}\n\n"
            "## Error\n{error_message}\n\n"
            "## Retry count for this step\n{retry_count} (max 2)\n\n"
            "## Remaining steps after this one\n{remaining_steps_summary}\n\n"
            "Decide: RETRY, SKIP, or ABORT?",
        ),
    ]
)
