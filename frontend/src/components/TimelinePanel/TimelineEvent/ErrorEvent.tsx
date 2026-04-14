"use client";

import { AlertTriangle } from "lucide-react";

import type { StatusEvent } from "@/lib/types";

interface ErrorEventProps {
  event: StatusEvent;
}

/**
 * ErrorEvent renders an unrecoverable error in the timeline.
 *
 * Always shown; never hidden by group collapse state.
 */
export function ErrorEvent({ event }: ErrorEventProps) {
  return (
    <div className="flex items-start gap-2 py-2 px-3 rounded bg-red-50 border border-red-200 my-1">
      <AlertTriangle
        className="h-4 w-4 text-red-600 flex-none mt-0.5 shrink-0"
        aria-hidden="true"
      />
      <div className="flex-1 min-w-0">
        <p className="text-xs font-semibold text-red-700 mb-0.5">Error</p>
        <p className="text-xs text-red-700 leading-relaxed break-words">
          {event.message}
        </p>
        {event.payload && Object.keys(event.payload).length > 0 && (
          <details className="mt-1">
            <summary className="text-xs text-red-500 cursor-pointer hover:text-red-700">
              Details
            </summary>
            <pre className="text-xs text-red-600 mt-1 whitespace-pre-wrap break-all font-mono">
              {JSON.stringify(event.payload, null, 2)}
            </pre>
          </details>
        )}
      </div>
    </div>
  );
}
