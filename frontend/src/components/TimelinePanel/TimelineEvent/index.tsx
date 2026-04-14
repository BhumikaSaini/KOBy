"use client";

import { EventType } from "@/constants/events";
import type { StatusEvent } from "@/lib/types";

import { AgentStartEvent } from "./AgentStartEvent";
import { AgentThinkingEvent } from "./AgentThinkingEvent";
import { ToolCallEvent } from "./ToolCallEvent";
import { ToolResultEvent } from "./ToolResultEvent";
import { AgentCompleteEvent } from "./AgentCompleteEvent";
import { ErrorEvent } from "./ErrorEvent";

interface TimelineEventProps {
  event: StatusEvent;
}

/**
 * TimelineEvent routes a StatusEvent to its specialised renderer.
 *
 * Unrecognised event types fall back to a plain text render so new
 * backend event types don't crash the UI.
 */
export function TimelineEvent({ event }: TimelineEventProps) {
  switch (event.type) {
    case EventType.AGENT_START:
      return <AgentStartEvent event={event} />;

    case EventType.AGENT_THINKING:
      return <AgentThinkingEvent event={event} />;

    case EventType.TOOL_CALL:
      return <ToolCallEvent event={event} />;

    case EventType.TOOL_RESULT:
      return <ToolResultEvent event={event} />;

    case EventType.AGENT_COMPLETE:
      return <AgentCompleteEvent event={event} />;

    case EventType.ERROR:
      return <ErrorEvent event={event} />;

    // HITL_REQUIRED and RESET_COMPLETE are handled at the TimelinePanel level.
    case EventType.HITL_REQUIRED:
    case EventType.RESET_COMPLETE:
      return null;

    default:
      // Fallback for any future event types not yet handled.
      return (
        <div className="py-1 px-2 text-xs text-muted-foreground font-mono">
          [{event.type}] {event.message}
        </div>
      );
  }
}
