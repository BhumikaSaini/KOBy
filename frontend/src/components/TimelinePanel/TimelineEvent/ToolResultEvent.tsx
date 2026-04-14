"use client";

import { useState } from "react";
import { CheckCircle2, XCircle } from "lucide-react";

import type { StatusEvent } from "@/lib/types";
import { cn } from "@/lib/utils";

interface ToolResultEventProps {
  event: StatusEvent;
}

const MAX_COLLAPSED_LENGTH = 200;

/**
 * ToolResultEvent renders the result of a tool call, collapsed by default
 * if the result message is long.
 */
export function ToolResultEvent({ event }: ToolResultEventProps) {
  const [expanded, setExpanded] = useState(false);

  const payload = (event.payload ?? {}) as Record<string, unknown>;
  const isError = payload.is_error === true;
  const resultText = event.message;
  const isLong = resultText.length > MAX_COLLAPSED_LENGTH;
  const displayText =
    isLong && !expanded
      ? resultText.slice(0, MAX_COLLAPSED_LENGTH) + "…"
      : resultText;

  return (
    <div
      className={cn(
        "py-1.5 px-2 rounded my-0.5 ml-2",
        isError ? "bg-red-50 border border-red-100" : "bg-green-50 border border-green-100"
      )}
    >
      <div className="flex items-start gap-1.5">
        {isError ? (
          <XCircle
            className="h-3 w-3 text-red-500 flex-none mt-0.5"
            aria-label="Error"
          />
        ) : (
          <CheckCircle2
            className="h-3 w-3 text-green-600 flex-none mt-0.5"
            aria-label="Success"
          />
        )}
        <p
          className={cn(
            "text-xs font-mono break-words leading-relaxed flex-1",
            isError ? "text-red-700" : "text-green-800"
          )}
        >
          {displayText}
        </p>
      </div>

      {isLong && (
        <button
          onClick={() => setExpanded((prev) => !prev)}
          className="text-xs text-muted-foreground underline-offset-2 hover:underline mt-0.5 ml-4"
        >
          {expanded ? "Show less" : "Show more"}
        </button>
      )}
    </div>
  );
}
