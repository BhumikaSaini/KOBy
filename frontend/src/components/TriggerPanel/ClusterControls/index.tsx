"use client";

import { useState } from "react";
import { RefreshCw } from "lucide-react";

import { Badge } from "@/components/ui/badge";
import { Button } from "@/components/ui/button";
import { useAgentRun } from "@/hooks/useAgentRun";
import { useSessionStore } from "@/store/sessionStore";

/**
 * ClusterControls renders the bottom section of the left panel.
 */
export function ClusterControls() {
  const isRunning = useSessionStore((s) => s.isRunning);
  const activeScenario = useSessionStore((s) => s.activeScenario);
  const currentPhase = useSessionStore((s) => s.currentPhase);
  const { reset } = useAgentRun();

  const [isResetting, setIsResetting] = useState(false);

  async function handleReset() {
    if (isRunning || isResetting) return;
    setIsResetting(true);
    try {
      await reset();
    } finally {
      setIsResetting(false);
    }
  }

  /** Map phase to a readable label and colour. */
  function phaseDisplay(): { label: string; className: string } {
    switch (currentPhase) {
      case "diagnosing":
        return { label: "Diagnosing", className: "bg-blue-100 text-blue-700 border-blue-200" };
      case "patching":
        return { label: "Patching", className: "bg-orange-100 text-orange-700 border-orange-200" };
      case "done":
        return { label: "Done", className: "bg-green-100 text-green-700 border-green-200" };
      case "failed":
        return { label: "Failed", className: "bg-red-100 text-red-700 border-red-200" };
      default:
        return { label: "Idle", className: "bg-gray-100 text-gray-600 border-gray-200" };
    }
  }

  const phase = phaseDisplay();

  return (
    <div className="p-4 space-y-3">
      {/* Status row */}
      <div className="flex items-center justify-between">
        <span className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
          Status
        </span>
        <Badge
          variant="outline"
          className={`text-xs font-medium ${phase.className}`}
        >
          {phase.label}
        </Badge>
      </div>

      {/* Active scenario */}
      {activeScenario && (
        <div className="flex items-center justify-between">
          <span className="text-xs font-medium text-muted-foreground uppercase tracking-wide">
            Scenario
          </span>
          <Badge variant="outline" className="text-xs font-mono">
            {activeScenario.replace(/_/g, " ")}
          </Badge>
        </div>
      )}

      {/* Reset button */}
      <Button
        variant="outline"
        size="sm"
        onClick={handleReset}
        disabled={isRunning || isResetting}
        className="w-full gap-2"
      >
        <RefreshCw
          className={`h-3.5 w-3.5 ${isResetting ? "animate-spin" : ""}`}
        />
        {isResetting ? "Resetting…" : "Reset cluster"}
      </Button>

      <p className="text-xs text-muted-foreground text-center leading-relaxed">
        Restores the simulated cluster to its broken baseline for a fresh demo
        run.
      </p>
    </div>
  );
}
