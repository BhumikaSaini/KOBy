"use client";

import {
  Select,
  SelectContent,
  SelectItem,
  SelectTrigger,
  SelectValue,
} from "@/components/ui/select";
import { useScenarioList } from "@/lib/api";

interface ScenarioSelectProps {
  value: string;
  onChange: (scenario: string) => void;
  disabled?: boolean;
}

/**
 * ScenarioSelect renders a controlled select element populated from the
 * backend scenario list.
 */
export function ScenarioSelect({
  value,
  onChange,
  disabled = false,
}: ScenarioSelectProps) {
  const { data: scenarios, isLoading, isError } = useScenarioList();

  const placeholder = isLoading
    ? "Loading scenarios…"
    : isError
    ? "Failed to load scenarios"
    : "Select a scenario";

  return (
    <Select
      value={value}
      onValueChange={onChange}
      disabled={disabled || isLoading || isError}
    >
      <SelectTrigger className="w-full">
        <SelectValue placeholder={placeholder} />
      </SelectTrigger>
      <SelectContent>
        {scenarios?.map((name) => (
          <SelectItem key={name} value={name}>
            {/* Convert snake_case to Title Case for display */}
            {name.replace(/_/g, " ").replace(/\b\w/g, (c) => c.toUpperCase())}
          </SelectItem>
        ))}
      </SelectContent>
    </Select>
  );
}
