"use client";

import { useCallback, useState } from "react";
import { ShieldAlert } from "lucide-react";

import type { PatchPlan, PatchStep } from "@/lib/types";
import { useAgentRun } from "@/hooks/useAgentRun";
import { HITLActions } from "./HITLActions";
import { PatchPlanView } from "./PatchPlanView";

interface HITLApprovalProps {
  plan: PatchPlan;
}

/**
 * HITLApproval is the main HITL gating card displayed inline in the timeline.
 *
 * It owns edit mode state and the current (possibly edited) working copy of
 * the plan. On approve/edit-confirm/reject it delegates to useAgentRun().resume().
 */
export function HITLApproval({ plan }: HITLApprovalProps) {
  const { resume } = useAgentRun();

  // Working copy of the plan that reflects user edits.
  const [workingPlan, setWorkingPlan] = useState<PatchPlan>(plan);

  const [isEditMode, setIsEditMode] = useState(false);
  const [isSubmitting, setIsSubmitting] = useState(false);

  // Handlers

  const handleApprove = useCallback(async () => {
    setIsSubmitting(true);
    await resume("approved", null);
    // Component unmounts after this (hitlPayload cleared in resume()).
  }, [resume]);

  const handleStartEdit = useCallback(() => {
    setIsEditMode(true);
  }, []);

  const handleCancelEdit = useCallback(() => {
    // Restore original plan and exit edit mode.
    setWorkingPlan(plan);
    setIsEditMode(false);
  }, [plan]);

  const handleConfirmEdit = useCallback(async () => {
    setIsSubmitting(true);

    // Build edits dict keyed by step index string.
    const edits: Record<string, PatchStep> = {};
    workingPlan.steps.forEach((step, idx) => {
      edits[String(idx)] = step;
    });

    await resume("edited", edits as unknown as Record<string, unknown>);
    // Component unmounts after this.
  }, [resume, workingPlan]);

  const handleReject = useCallback(async () => {
    setIsSubmitting(true);
    await resume("rejected", null);
    // Component unmounts after this.
  }, [resume]);

  // Render

  return (
    <div className="rounded-lg border-2 border-amber-300 bg-amber-50 p-4 space-y-4 mt-2">
      {/* Card header */}
      <div className="flex items-center gap-2.5">
        <ShieldAlert
          className="h-5 w-5 text-amber-600 flex-none"
          aria-hidden="true"
        />
        <div>
          <h3 className="text-sm font-semibold text-amber-800">
            Human Approval Required
          </h3>
          <p className="text-xs text-amber-600">
            Review the proposed patch plan before execution begins.
          </p>
        </div>
      </div>

      {/* Plan view */}
      <PatchPlanView
        plan={workingPlan}
        isEditMode={isEditMode}
        onPlanChange={setWorkingPlan}
      />

      {/* Actions */}
      <HITLActions
        isEditMode={isEditMode}
        isSubmitting={isSubmitting}
        onApprove={handleApprove}
        onStartEdit={handleStartEdit}
        onConfirmEdit={handleConfirmEdit}
        onCancelEdit={handleCancelEdit}
        onReject={handleReject}
      />
    </div>
  );
}
