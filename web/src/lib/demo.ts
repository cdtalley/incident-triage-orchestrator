import scenariosJson from "@/data/scenarios.json";
import tracesJson from "@/data/traces.json";
import scorecardJson from "@/data/scorecard.json";
import type { Scenario, Scorecard, TraceBundle } from "@/lib/types";

export const scenarios = scenariosJson as Scenario[];
export const traces = tracesJson as Record<string, TraceBundle>;
export const scorecard = scorecardJson as Scorecard;

export const DEMO_PRESETS = scenarios.filter((s) =>
  [
    "inc-pool-001",
    "inc-flag-002",
    "inc-rl-003",
    "inc-oom-004",
    "inc-mig-005",
    "inc-tls-007",
  ].includes(s.id),
);

export const ADVERSARIAL_PRESET =
  scenarios.find((s) => s.id === "inc-adv-010") ?? scenarios.find((s) => s.adversarial)!;

export const STATE_ORDER = [
  "INGEST",
  "CORRELATE",
  "DIAGNOSE",
  "PROPOSE_REMEDIATION",
  "HITL_GATE",
  "EXECUTE_OR_ESCALATE",
  "VERIFY",
  "CLOSED",
] as const;

export function pct(value: number): string {
  return `${(value * 100).toFixed(1)}%`;
}

export function ms(value: number): string {
  return `${value.toFixed(1)} ms`;
}
