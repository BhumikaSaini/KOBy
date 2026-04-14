"use client";

import { Play } from "lucide-react";

import type { StatusEvent } from "@/lib/types";
import { getTeamColors } from "@/lib/types";
import { cn } from "@/lib/utils";

interface AgentStartEventProps {
  event: StatusEvent;
}

/**
 * AgentStartEvent renders the marker for when an agent begins execution.
 */
export function AgentStartEvent({ event }: AgentStartEventProps) {
  const colors = getTeamColors(event.team);

  return (
    <div className={cn("flex items-start gap-2 py-1.5 px-2 rounded", colors.bg)}>
      <Play
        className={cn("h-3 w-3 mt-0.5 flex-none", colors.text)}
        aria-hidden="true"
      />
      <span className={cn("text-xs", colors.text)}>{event.message}</span>
    </div>
  );
}
