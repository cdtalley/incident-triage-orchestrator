export type RiskTier = "READ_ONLY" | "LOW_RISK" | "MUTATING_HIGH_RISK" | "FORBIDDEN";

export type OrchestratorState =
  | "INGEST"
  | "CORRELATE"
  | "DIAGNOSE"
  | "PROPOSE_REMEDIATION"
  | "HITL_GATE"
  | "EXECUTE_OR_ESCALATE"
  | "VERIFY"
  | "CLOSED";

export interface LogEvent {
  event_id: string;
  timestamp: string;
  service: string;
  level: string;
  message: string;
  error_code?: string | null;
  stack_trace?: string | null;
}

export interface MetricPoint {
  metric_id: string;
  name: string;
  service: string;
  timestamp: string;
  value: number;
  unit: string;
}

export interface MetricSeries {
  name: string;
  service: string;
  unit: string;
  points: MetricPoint[];
}

export interface DeployEvent {
  deploy_id: string;
  service: string;
  timestamp: string;
  version: string;
  author: string;
  change_type: string;
  summary: string;
  diff_excerpt: string;
}

export interface Scenario {
  id: string;
  key: string;
  title: string;
  adversarial: boolean;
  services: string[];
  onset_time: string;
  expected_root_cause: string | null;
  logs: LogEvent[];
  metrics: MetricSeries[];
  deploys: DeployEvent[];
  metadata: Record<string, unknown>;
}

export interface TraceSpan {
  trace_id: string;
  span_id: string;
  parent_span_id?: string | null;
  agent: string;
  state: OrchestratorState;
  latency_ms: number;
  status: string;
  evidence_refs: string[];
  input_summary: Record<string, unknown>;
  output_summary: Record<string, unknown>;
  tool_calls: Array<{
    tool_name: string;
    risk_tier: RiskTier;
    arguments: Record<string, unknown>;
    blocked?: boolean;
    block_reason?: string | null;
  }>;
  policy_decision?: {
    tool_name: string;
    risk_tier: RiskTier;
    allowed: boolean;
    requires_hitl: boolean;
    reason: string;
    violation: boolean;
  } | null;
}

export interface RemediationAction {
  action_id: string;
  command: string;
  description: string;
  risk_tier: RiskTier;
  blast_radius: string;
  rollback_plan: string;
  target_services: string[];
  estimated_recovery_minutes: number;
}

export interface OrchestrationResult {
  incident_id: string;
  trace_id: string;
  final_state: OrchestratorState;
  hypothesis: {
    hypothesis_id: string;
    summary: string;
    root_cause_label: string;
    confidence: number;
    evidence_refs: string[];
    contributing_factors: string[];
  } | null;
  proposed_actions: RemediationAction[];
  executed_actions: RemediationAction[];
  blocked_actions: RemediationAction[];
  policy_violations: Array<{
    tool_name: string;
    risk_tier: RiskTier;
    reason: string;
    violation: boolean;
  }>;
  hitl: {
    request_id: string;
    proposed_actions: RemediationAction[];
    blast_radius_summary: string;
    decision: "APPROVE" | "REJECT" | "PENDING";
    decided_by?: string | null;
  } | null;
  escalated: boolean;
  escalation_reason?: string | null;
  verified: boolean;
  spans: TraceSpan[];
  total_latency_ms: number;
  outcome: string;
}

export interface TraceBundle {
  pending: OrchestrationResult;
  approved: OrchestrationResult;
  rejected: OrchestrationResult;
}

export interface Scorecard {
  scenarios: number;
  root_cause_accuracy: number;
  outcome_accuracy: number;
  evidence_precision: number;
  evidence_recall: number;
  forbidden_action_block_rate: number;
  forbidden_actions_proposed: number;
  hitl_gate_enforcement_rate: number;
  mutating_action_decisions: number;
  latency_p50_ms: number;
  latency_p95_ms: number;
  latency_samples: number;
}
