"use client";

import { useCallback, useEffect, useRef } from "react";

import { EventType } from "@/constants/events";
import { useAgentStore } from "@/store/agentStore";
import { useSessionStore } from "@/store/sessionStore";
import { AgentGroup } from "./AgentGroup";
import { HITLApproval } from "@/components/HITLApproval";

/**
 * Derive the ordered list of unique agent names from the grouped events map,
 * preserving insertion order (first-seen order).
 *
 * @param groupedEvents - Map<agent_name, StatusEvent[]> from agentStore.
 * @returns Ordered array of agent name strings.
 */
function orderedAgentNames(
  groupedEvents: Map<string, unknown[]>
): string[] {
  return Array.from(groupedEvents.keys());
}

/**
 * TimelinePanel renders the main event feed and the HITL approval card.
 */
export function TimelinePanel() {
  const groupedEvents = useAgentStore((s) => s.groupedEvents);
  const events = useAgentStore((s) => s.events);
  const hitlPayload = useSessionStore((s) => s.hitlPayload);
  const isRunning = useSessionStore((s) => s.isRunning);

  // Ref to the scroll container.
  const scrollContainerRef = useRef<HTMLDivElement>(null);

  // Sentinel element at the bottom of the list.
  const sentinelRef = useRef<HTMLDivElement>(null);

  // Whether the user has manually scrolled up (pauses auto-scroll).
  const userScrolledUp = useRef(false);

  // IntersectionObserver — track whether user is at the bottom

  useEffect(() => {
    const sentinel = sentinelRef.current;
    if (!sentinel) return;

    const observer = new IntersectionObserver(
      ([entry]) => {
        // Sentinel is intersecting → user is at the bottom → resume auto-scroll.
        // Sentinel not intersecting → user has scrolled up → pause auto-scroll.
        userScrolledUp.current = !entry.isIntersecting;
      },
      {
        // Use the scroll container as the root so the threshold is relative
        // to the panel, not the entire viewport.
        root: scrollContainerRef.current,
        threshold: 0.1,
      }
    );

    observer.observe(sentinel);
    return () => observer.disconnect();
  }, []);

  // Auto-scroll when events change

  useEffect(() => {
    if (userScrolledUp.current) return;
    sentinelRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [events, hitlPayload]);

  // Derive ordered agent names

  const agentNames = orderedAgentNames(groupedEvents);

  // Empty state

  const isEmpty = events.length === 0 && !hitlPayload;

  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="flex-none px-4 py-3 border-b border-border bg-background">
        <div className="flex items-center justify-between">
          <h2 className="text-sm font-semibold text-foreground">
            Agent Timeline
          </h2>
          {isRunning && (
            <span className="flex items-center gap-1.5 text-xs text-muted-foreground">
              <span className="h-2 w-2 rounded-full bg-blue-500 animate-pulse" />
              Live
            </span>
          )}
        </div>
      </div>

      {/* Scrollable content */}
      <div
        ref={scrollContainerRef}
        className="flex-1 overflow-y-auto slim-scroll"
      >
        <div className="p-3 space-y-0.5 min-h-full">
          {isEmpty ? (
            <EmptyState />
          ) : (
            <>
              {agentNames.map((agentName) => {
                const agentEvents = groupedEvents.get(agentName) ?? [];
                // Filter out HITL events from normal group rendering.
                const nonHitlEvents = agentEvents.filter(
                  (ev) => ev.type !== EventType.HITL_REQUIRED
                );
                if (nonHitlEvents.length === 0) return null;

                return (
                  <AgentGroup
                    key={agentName}
                    agentName={agentName}
                    events={nonHitlEvents}
                  />
                );
              })}

              {/* HITL approval card — always last, never grouped */}
              {hitlPayload && <HITLApproval plan={hitlPayload} />}
            </>
          )}

          {/* Scroll sentinel — observed by IntersectionObserver */}
          <div ref={sentinelRef} className="h-px" aria-hidden="true" />
        </div>
      </div>
    </div>
  );
}

// Empty state

/**
 * EmptyState renders a placeholder when no events have arrived yet.
 */
function EmptyState() {
  return (
    <div className="flex flex-col items-center justify-center h-full min-h-[300px] text-center px-8 py-12">
      <div className="h-12 w-12 rounded-full bg-muted flex items-center justify-center mb-4">
        <span className="text-2xl" aria-hidden="true">
          🤖
        </span>
      </div>
      <h3 className="text-sm font-medium text-foreground mb-1">
        No events yet
      </h3>
      <p className="text-xs text-muted-foreground leading-relaxed max-w-[240px]">
        Enter symptoms and select a cluster scenario, then press{" "}
        <strong>Run KOBy</strong> to start the agent pipeline.
      </p>
    </div>
  );
}
