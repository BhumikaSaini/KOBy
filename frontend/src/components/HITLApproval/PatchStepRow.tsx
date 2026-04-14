"use client";

import { cn } from "@/lib/utils";
import type { PatchStep } from "@/lib/types";
import { PatchStepEditor } from "./PatchStepEditor";

interface PatchStepRowProps {
  stepIndex: number;
  step: PatchStep;
  isEditMode: boolean;
  onChange: (updatedStep: PatchStep) => void;
}

/**
 * PatchStepRow renders one PatchStep in view or edit mode.
 */
export function PatchStepRow({
  stepIndex,
  step,
  isEditMode,
  onChange,
}: PatchStepRowProps) {
  return (
    <div
      className={cn(
        "rounded-md border p-3 space-y-2",
        isEditMode
          ? "border-amber-300 bg-amber-50"
          : "border-border bg-card"
      )}
    >
      {/* Step header */}
      <div className="flex items-start gap-2.5">
        {/* Step number bubble */}
        <span
          className={cn(
            "flex-none h-5 w-5 rounded-full flex items-center justify-center text-xs font-bold",
            isEditMode
              ? "bg-amber-400 text-white"
              : "bg-muted text-muted-foreground"
          )}
          aria-label={`Step ${stepIndex + 1}`}
        >
          {stepIndex + 1}
        </span>

        <div className="flex-1 min-w-0">
          {/* Tool name */}
          <p className="text-xs font-mono font-semibold text-foreground truncate">
            {step.tool_name}
          </p>
          {/* Human-readable description */}
          <p className="text-xs text-muted-foreground leading-relaxed mt-0.5">
            {step.description}
          </p>
        </div>
      </div>

      {/* Param editor — only shown in edit mode */}
      {isEditMode && (
        <div className="ml-7">
          <PatchStepEditor
            stepIndex={stepIndex}
            step={step}
            onChange={onChange}
          />
        </div>
      )}
    </div>
  );
}
