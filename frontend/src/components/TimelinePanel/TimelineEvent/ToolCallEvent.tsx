"use client";

import { Wrench } from "lucide-react";

import type { StatusEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

interface ToolCallEventProps {
  event: StatusEvent;
}

/**
 * Render a single param value as a short string for display.
 *
 * Objects/arrays are shown as collapsed JSON; primitives as-is.
 *
 * @param value - Any JSON-serialisable value.
 * @returns Short display string, truncated at 60 chars.
 */
function shortValue(value: unknown): string {
  if (value === null || value === undefined) return "null";
  if (typeof value === "string") return `"${value}"`;
  if (typeof value === "number" || typeof value === "boolean")
    return String(value);
  const json = JSON.stringify(value);
  return json.length > 60 ? json.slice(0, 57) + "…" : json;
}

/**
 * ToolCallEvent renders the tool invocation with its parameters.
 */
export function ToolCallEvent({ event }: ToolCallEventProps) {
  const payload = (event.payload ?? {}) as Record<string, unknown>;
  const toolName = (payload.tool_name as string | undefined) ?? event.message;
  const params = (payload.params as Record<string, unknown> | undefined) ?? {};
  const paramEntries = Object.entries(params);

  return (
    <div className="py-1.5 px-2 rounded bg-slate-50 border border-slate-100 my-0.5">
      <div className="flex items-center gap-1.5 mb-1">
        <Wrench className="h-3 w-3 text-slate-500 flex-none" aria-hidden="true" />
        <span className="text-xs font-mono font-semibold text-slate-700">
          {toolName}
        </span>
        <span className="text-xs text-slate-400 italic">called</span>
      </div>

      {paramEntries.length > 0 && (
        <div className="ml-4 space-y-0.5">
          {paramEntries.map(([key, val]) => (
            <div key={key} className="flex gap-1.5 text-xs font-mono">
              <span className="text-slate-500 flex-none">{key}</span>
              <span className="text-slate-400">=</span>
              <span className="text-slate-700 break-all">
                {shortValue(val)}
              </span>
            </div>
          ))}
        </div>
      )}
    </div>
  );
}
