"use client";

import { useEffect, useState } from "react";
import { Play } from "lucide-react";

import { Button } from "@/components/ui/button";
import { Label } from "@/components/ui/label";
import { Textarea } from "@/components/ui/textarea";
import { useAgentRun } from "@/hooks/useAgentRun";
import { useSessionStore } from "@/store/sessionStore";
import { ScenarioSelect } from "./ScenarioSelect";

/**
 * TriggerForm renders the symptom input and scenario selector.
 * On submit it calls useAgentRun().start() which opens the SSE stream.
 */
export function TriggerForm() {
  const [symptoms, setSymptoms] = useState("");
  const [scenario, setScenario] = useState("");

  const isRunning = useSessionStore((s) => s.isRunning);
  const sessionId = useSessionStore((s) => s.sessionId);
  const { start } = useAgentRun();

  // UX rule: form inputs cleared on reset, not on run start.
  // sessionStore.reset() sets sessionId to null — we use that as the signal.
  useEffect(() => {
    if (sessionId === null) {
      setSymptoms("");
      setScenario("");
    }
  }, [sessionId]);

  const canRun = symptoms.trim().length > 0 && scenario.length > 0 && !isRunning;

  function handleRun() {
    if (!canRun) return;
    start(symptoms.trim(), scenario);
  }

  return (
    <div className="p-4 space-y-4">
      {/* Symptoms input */}
      <div className="space-y-1.5">
        <Label htmlFor="symptoms" className="text-sm font-medium">
          Symptoms
        </Label>
        <Textarea
          id="symptoms"
          placeholder="Describe the cluster issue you're observing…&#10;&#10;e.g. The payment-service pod is stuck in CrashLoopBackOff in the production namespace. Restarting manually doesn't help."
          value={symptoms}
          onChange={(e) => setSymptoms(e.target.value)}
          disabled={isRunning}
          className="min-h-[140px] resize-none text-sm leading-relaxed"
        />
      </div>

      {/* Scenario selector */}
      <div className="space-y-1.5">
        <Label htmlFor="scenario" className="text-sm font-medium">
          Cluster scenario
        </Label>
        <ScenarioSelect
          value={scenario}
          onChange={setScenario}
          disabled={isRunning}
        />
        <p className="text-xs text-muted-foreground">
          Loads the simulated broken cluster into memory.
        </p>
      </div>

      {/* Run button */}
      <Button
        onClick={handleRun}
        disabled={!canRun}
        className="w-full gap-2"
      >
        <Play className="h-4 w-4" />
        {isRunning ? "Running…" : "Run KOBy"}
      </Button>

      {/* Hint when nothing is selected */}
      {!isRunning && (!symptoms.trim() || !scenario) && (
        <p className="text-xs text-muted-foreground text-center">
          {!symptoms.trim() && !scenario
            ? "Enter symptoms and select a scenario to begin."
            : !symptoms.trim()
            ? "Enter symptoms to continue."
            : "Select a scenario to continue."}
        </p>
      )}
    </div>
  );
}
