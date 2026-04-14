"use client";

import type { StatusEvent } from "@/lib/types";
import { getTeamColors } from "@/lib/types";
import { cn } from "@/lib/utils";

interface AgentThinkingEventProps {
  event: StatusEvent;
}

/**
 * AgentThinkingEvent renders the live-streaming thought text of an agent.
 *
 * The blinking cursor is controlled via the `thinking-streaming` CSS class
 * (defined in globals.css) which is removed once streaming_complete fires.
 */
export function AgentThinkingEvent({ event }: AgentThinkingEventProps) {
  const colors = getTeamColors(event.team);

  const isComplete =
    (event.payload as Record<string, unknown> | null)?.streaming_complete === true;

  return (
    <div className="py-1.5 px-2">
      <p
        className={cn(
          "text-xs leading-relaxed whitespace-pre-wrap font-mono break-words",
          colors.text,
          // Apply blinking cursor while streaming; remove when complete.
          !isComplete && "thinking-streaming"
        )}
      >
        {event.message}
      </p>
    </div>
  );
}
