"use client";

import { useState, useCallback } from "react";

import { Checkbox } from "@/components/ui/checkbox";
import { Input } from "@/components/ui/input";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import type { PatchStep } from "@/lib/types";
import { cn } from "@/lib/utils";

interface PatchStepEditorProps {
  /** Zero-based index of this step in the plan (for labelling). */
  stepIndex: number;
  step: PatchStep;
  /** Called whenever any param value changes. */
  onChange: (updatedStep: PatchStep) => void;
}

/** JSON parse errors keyed by param name. */
type JsonErrors = Record<string, string>;

/**
 * PatchStepEditor renders an editable form for one PatchStep's params.
 *
 * The tool_name field is displayed read-only (users cannot change it).
 * Each param is rendered with a control appropriate to its inferred type.
 */
export function PatchStepEditor({
  stepIndex,
  step,
  onChange,
}: PatchStepEditorProps) {
  // Track raw textarea text separately from the parsed value so the user
  // can type invalid JSON without losing their cursor position.
  const [jsonDraft, setJsonDraft] = useState<Record<string, string>>(() => {
    const draft: Record<string, string> = {};
    for (const [key, val] of Object.entries(step.params)) {
      if (val !== null && typeof val === "object") {
        draft[key] = JSON.stringify(val, null, 2);
      }
    }
    return draft;
  });

  const [jsonErrors, setJsonErrors] = useState<JsonErrors>({});

  /**
   * Update a single param value and propagate to the parent.
   *
   * @param key   - Param name.
   * @param value - New value (already typed correctly).
   */
  const updateParam = useCallback(
    (key: string, value: unknown) => {
      onChange({
        ...step,
        params: { ...step.params, [key]: value },
      });
    },
    [step, onChange]
  );

  const paramEntries = Object.entries(step.params);

  return (
    <div className="space-y-3 py-2">
      {/* Tool name — read-only */}
      <div className="space-y-1">
        <Label className="text-xs text-muted-foreground">
          Tool (read-only)
        </Label>
        <Input
          value={step.tool_name}
          readOnly
          className="font-mono text-xs bg-muted cursor-not-allowed"
          aria-label="Tool name (read-only)"
        />
      </div>

      {/* Param fields */}
      {paramEntries.map(([key, val]) => {
        const inferredType =
          typeof val === "boolean"
            ? "boolean"
            : typeof val === "number"
            ? "number"
            : val !== null && typeof val === "object"
            ? "object"
            : "string";

        const labelId = `step-${stepIndex}-param-${key}`;

        return (
          <div key={key} className="space-y-1">
            <Label htmlFor={labelId} className="text-xs font-medium">
              {key}
              <span className="ml-1 text-xs text-muted-foreground font-normal">
                ({inferredType})
              </span>
            </Label>

            {inferredType === "boolean" && (
              <div className="flex items-center gap-2">
                <Checkbox
                  id={labelId}
                  checked={val as boolean}
                  onCheckedChange={(checked) =>
                    updateParam(key, checked === true)
                  }
                />
                <span className="text-xs text-muted-foreground">
                  {(val as boolean) ? "true" : "false"}
                </span>
              </div>
            )}

            {inferredType === "number" && (
              <Input
                id={labelId}
                type="number"
                value={val as number}
                onChange={(e) => updateParam(key, Number(e.target.value))}
                className="font-mono text-xs"
              />
            )}

            {inferredType === "string" && (
              <Input
                id={labelId}
                type="text"
                value={val as string}
                onChange={(e) => updateParam(key, e.target.value)}
                className="font-mono text-xs"
              />
            )}

            {inferredType === "object" && (
              <>
                <Textarea
                  id={labelId}
                  value={jsonDraft[key] ?? JSON.stringify(val, null, 2)}
                  onChange={(e) => {
                    const raw = e.target.value;
                    setJsonDraft((prev) => ({ ...prev, [key]: raw }));
                    try {
                      const parsed = JSON.parse(raw) as unknown;
                      updateParam(key, parsed);
                      setJsonErrors((prev) => {
                        const next = { ...prev };
                        delete next[key];
                        return next;
                      });
                    } catch {
                      setJsonErrors((prev) => ({
                        ...prev,
                        [key]: "Invalid JSON",
                      }));
                    }
                  }}
                  className={cn(
                    "font-mono text-xs min-h-[80px]",
                    jsonErrors[key] && "border-red-400 focus-visible:ring-red-400"
                  )}
                  spellCheck={false}
                />
                {jsonErrors[key] && (
                  <p className="text-xs text-red-600">{jsonErrors[key]}</p>
                )}
              </>
            )}
          </div>
        );
      })}
    </div>
  );
}
