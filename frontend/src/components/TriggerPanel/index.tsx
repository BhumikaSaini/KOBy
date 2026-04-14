"use client";

import { TriggerForm } from "./TriggerForm";
import { ClusterControls } from "./ClusterControls";
import { Separator } from "@/components/ui/separator";

/**
 * TriggerPanel renders the left column of the KOBy UI.
 * It contains no state of its own — all state flows through
 * the session store and the child components.
 */
export function TriggerPanel() {
  return (
    <div className="flex flex-col h-full">
      {/* Header */}
      <div className="px-4 py-3 border-b border-border">
        <div className="flex items-center gap-2">
          <span className="text-lg font-bold tracking-tight text-foreground">
            KO<span className="text-purple-600">By</span>
          </span>
          <span className="text-xs text-muted-foreground font-medium">
            Kubernetes Operator Bot
          </span>
        </div>
      </div>

      {/* Trigger form — takes remaining space */}
      <div className="flex-1 overflow-y-auto">
        <TriggerForm />
      </div>

      <Separator />

      {/* Cluster controls — fixed at bottom */}
      <div className="flex-none">
        <ClusterControls />
      </div>
    </div>
  );
}
