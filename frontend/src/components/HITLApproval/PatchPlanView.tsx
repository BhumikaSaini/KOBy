"use client";

import { useCallback, useState } from "react";

import type { PatchPlan, PatchStep } from "@/lib/types";
import { PatchStepRow } from "./PatchStepRow";

interface PatchPlanViewProps {
  plan: PatchPlan;
  isEditMode: boolean;
  /** Called with the updated plan whenever a step's params change. */
  onPlanChange: (updatedPlan: PatchPlan) => void;
}

/**
 * PatchPlanView renders the full patch plan with rationale and step list.
 */
export function PatchPlanView({
  plan,
  isEditMode,
  onPlanChange,
}: PatchPlanViewProps) {
  /**
   * Update a single step in the plan and notify the parent.
   *
   * @param stepIndex   - Index of the step to replace.
   * @param updatedStep - New PatchStep value.
   */
  const handleStepChange = useCallback(
    (stepIndex: number, updatedStep: PatchStep) => {
      const newSteps = plan.steps.map((step, idx) =>
        idx === stepIndex ? updatedStep : step
      );
      onPlanChange({ ...plan, steps: newSteps });
    },
    [plan, onPlanChange]
  );

  return (
    <div className="space-y-3">
      {/* Rationale */}
      <div>
        <p className="text-xs font-semibold text-muted-foreground uppercase tracking-wide mb-1">
          Rationale
        </p>
        <p className="text-sm text-foreground leading-relaxed">
          {plan.rationale}
        </p>
      </div>

      {/* Step count */}
      <p className="text-xs text-muted-foreground">
        {plan.steps.length} step{plan.steps.length !== 1 ? "s" : ""} to execute
        {isEditMode && (
          <span className="ml-1 text-amber-600 font-medium">
            — editing mode active
          </span>
        )}
      </p>

      {/* Steps */}
      <div className="space-y-2">
        {plan.steps.map((step, idx) => (
          <PatchStepRow
            key={`${step.tool_name}-${idx}`}
            stepIndex={idx}
            step={step}
            isEditMode={isEditMode}
            onChange={(updatedStep) => handleStepChange(idx, updatedStep)}
          />
        ))}
      </div>
    </div>
  );
}
