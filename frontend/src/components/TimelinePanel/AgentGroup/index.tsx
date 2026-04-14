"use client";

import { useState } from "react";

import { EventType } from "@/constants/events";
import type { StatusEvent } from "@/lib/types";
import { TimelineEvent } from "../TimelineEvent";
import { AgentGroupHeader } from "./AgentGroupHeader";

interface AgentGroupProps {
  agentName: string;
  events: StatusEvent[];
}

/**
 * AgentGroup renders one collapsible section of the timeline for a
 * single agent.
 */
export function AgentGroup({ agentName, events }: AgentGroupProps) {
  const [isOpen, setIsOpen] = useState(true);

  if (events.length === 0) return null;

  // Derive team from the first event in the group.
  const team = events[0].team;

  // Determine if the agent is currently active (running but not yet complete).
  const lastEvent = events[events.length - 1];
  const isActive =
    lastEvent.type === EventType.AGENT_START ||
    lastEvent.type === EventType.AGENT_THINKING;

  // Filter out HITL_REQUIRED from grouped rendering — TimelinePanel handles it.
  const groupableEvents = events.filter(
    (ev) => ev.type !== EventType.HITL_REQUIRED
  );

  return (
    <div className="mb-1">
      <AgentGroupHeader
        agentName={agentName}
        team={team}
        eventCount={groupableEvents.length}
        isOpen={isOpen}
        isActive={isActive}
        onToggle={() => setIsOpen((prev) => !prev)}
      />

      {/* Event list — ERROR events always shown even when collapsed */}
      <div className="ml-4 pl-2 border-l border-border/50">
        {groupableEvents.map((event, idx) => {
          // Always render error events, even when group is collapsed.
          const shouldRender = isOpen || event.type === EventType.ERROR;
          if (!shouldRender) return null;

          return (
            <TimelineEvent
              key={`${event.agent_name}-${event.type}-${idx}`}
              event={event}
            />
          );
        })}
      </div>
    </div>
  );
}
