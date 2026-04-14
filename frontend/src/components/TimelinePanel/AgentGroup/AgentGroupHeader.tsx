"use client";

import { ChevronDown, ChevronRight, Loader2 } from "lucide-react";

import { getTeamColors } from "@/lib/types";
import { cn } from "@/lib/utils";

interface AgentGroupHeaderProps {
  agentName: string;
  team: string;
  eventCount: number;
  isOpen: boolean;
  isActive: boolean;
  onToggle: () => void;
}

/**
 * Format an agent_name (snake_case) into a human-readable label.
 *
 * @param name - Raw agent_name string, e.g. "cluster_inspector".
 * @returns Formatted string, e.g. "Cluster Inspector".
 */
function formatAgentName(name: string): string {
  return name
    .replace(/_/g, " ")
    .replace(/\b\w/g, (c) => c.toUpperCase());
}

/**
 * AgentGroupHeader renders the clickable header bar for one agent group.
 */
export function AgentGroupHeader({
  agentName,
  team,
  eventCount,
  isOpen,
  isActive,
  onToggle,
}: AgentGroupHeaderProps) {
  const colors = getTeamColors(team);

  return (
    <button
      onClick={onToggle}
      className={cn(
        "w-full flex items-center gap-2.5 px-3 py-2 text-left",
        "rounded-md transition-colors",
        "hover:bg-muted/60 focus-visible:outline-none focus-visible:ring-1 focus-visible:ring-ring",
        colors.bg
      )}
      aria-expanded={isOpen}
    >
      {/* Colour dot */}
      <span
        className={cn("h-2 w-2 rounded-full flex-none", colors.dot)}
        aria-hidden="true"
      />

      {/* Agent name */}
      <span className={cn("text-sm font-medium flex-1 truncate", colors.text)}>
        {formatAgentName(agentName)}
      </span>

      {/* Running spinner */}
      {isActive && (
        <Loader2
          className={cn("h-3.5 w-3.5 flex-none animate-spin", colors.text)}
          aria-label="Running"
        />
      )}

      {/* Team badge */}
      <span
        className={cn(
          "hidden sm:inline-flex items-center rounded border px-1.5 py-0.5 text-xs font-medium flex-none",
          colors.badge
        )}
      >
        {team}
      </span>

      {/* Event count */}
      <span className="text-xs text-muted-foreground flex-none tabular-nums">
        {eventCount}
      </span>

      {/* Chevron */}
      {isOpen ? (
        <ChevronDown className="h-3.5 w-3.5 flex-none text-muted-foreground" />
      ) : (
        <ChevronRight className="h-3.5 w-3.5 flex-none text-muted-foreground" />
      )}
    </button>
  );
}
