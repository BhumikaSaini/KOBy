"use client";

import { CheckCircle2 } from "lucide-react";

import type { StatusEvent } from "@/lib/types";
import { getTeamColors } from "@/lib/types";
import { cn } from "@/lib/utils";

interface AgentCompleteEventProps {
  event: StatusEvent;
}

/**
 * AgentCompleteEvent renders the final completion marker for an agent group.
 */
export function AgentCompleteEvent({ event }: AgentCompleteEventProps) {
  const colors = getTeamColors(event.team);

  return (
    <div className={cn("flex items-start gap-2 py-1.5 px-2 rounded", colors.bg)}>
      <CheckCircle2
        className="h-3.5 w-3.5 mt-0.5 flex-none text-green-600"
        aria-hidden="true"
      />
      <span className={cn("text-xs leading-relaxed", colors.text)}>
        {event.message}
      </span>
    </div>
  );
}
