"use client";

import { TriggerPanel } from "@/components/TriggerPanel";
import { TimelinePanel } from "@/components/TimelinePanel";
import { Separator } from "@/components/ui/separator";

/**
 * KOByPage is the single-page entry point.
 *
 * No server-side data fetching is needed at this level — scenarios are
 * fetched client-side by ScenarioSelect via TanStack Query.
 */
export default function KOByPage() {
  return (
    <main className="flex h-screen overflow-hidden bg-background">
      {/* Left panel: trigger form + cluster controls */}
      <div className="w-80 flex-none flex flex-col border-r border-border bg-muted/30">
        <TriggerPanel />
      </div>

      <Separator orientation="vertical" className="hidden" />

      {/* Right panel: scrollable event timeline */}
      <div className="flex-1 flex flex-col min-w-0">
        <TimelinePanel />
      </div>
    </main>
  );
}
