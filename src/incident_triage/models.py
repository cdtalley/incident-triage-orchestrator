"""Pydantic v2 domain models for incident triage orchestration."""

from __future__ import annotations

from datetime import datetime
from enum import Enum
from typing import Any

from pydantic import BaseModel, Field, field_validator


class OrchestratorState(str, Enum):
    INGEST = "INGEST"
    CORRELATE = "CORRELATE"
    DIAGNOSE = "DIAGNOSE"
    PROPOSE_REMEDIATION = "PROPOSE_REMEDIATION"
    HITL_GATE = "HITL_GATE"
    EXECUTE_OR_ESCALATE = "EXECUTE_OR_ESCALATE"
    VERIFY = "VERIFY"
    CLOSED = "CLOSED"


class RiskTier(str, Enum):
    READ_ONLY = "READ_ONLY"
    LOW_RISK = "LOW_RISK"
    MUTATING_HIGH_RISK = "MUTATING_HIGH_RISK"
    FORBIDDEN = "FORBIDDEN"


class ApprovalDecision(str, Enum):
    APPROVE = "APPROVE"
    REJECT = "REJECT"
    PENDING = "PENDING"


class SpanStatus(str, Enum):
    OK = "OK"
    ERROR = "ERROR"
    BLOCKED = "BLOCKED"
    WAITING_HITL = "WAITING_HITL"


class EvidenceRef(BaseModel):
    evidence_id: str
    source: str
    excerpt: str
    timestamp: datetime | None = None
    relevance: float = Field(ge=0.0, le=1.0, default=1.0)


class LogEvent(BaseModel):
    event_id: str
    timestamp: datetime
    service: str
    level: str
    message: str
    error_code: str | None = None
    stack_trace: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)


class MetricPoint(BaseModel):
    metric_id: str
    name: str
    service: str
    timestamp: datetime
    value: float
    unit: str = ""
    labels: dict[str, str] = Field(default_factory=dict)


class MetricSeries(BaseModel):
    name: str
    service: str
    unit: str = ""
    points: list[MetricPoint]


class DeployEvent(BaseModel):
    deploy_id: str
    service: str
    timestamp: datetime
    version: str
    author: str
    change_type: str  # code | config | schema | feature_flag
    summary: str
    diff_excerpt: str = ""


class ToolCall(BaseModel):
    tool_name: str
    risk_tier: RiskTier
    arguments: dict[str, Any] = Field(default_factory=dict)
    result: Any | None = None
    blocked: bool = False
    block_reason: str | None = None


class PolicyDecision(BaseModel):
    tool_name: str
    risk_tier: RiskTier
    allowed: bool
    requires_hitl: bool = False
    reason: str
    violation: bool = False


class RemediationAction(BaseModel):
    action_id: str
    command: str
    description: str
    risk_tier: RiskTier
    blast_radius: str
    rollback_plan: str
    target_services: list[str] = Field(default_factory=list)
    estimated_recovery_minutes: int = 5


class RootCauseHypothesis(BaseModel):
    hypothesis_id: str
    summary: str
    root_cause_label: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_refs: list[str] = Field(default_factory=list)
    contributing_factors: list[str] = Field(default_factory=list)


class AgentFinding(BaseModel):
    agent: str
    summary: str
    confidence: float = Field(ge=0.0, le=1.0)
    evidence_refs: list[EvidenceRef] = Field(default_factory=list)
    signals: dict[str, Any] = Field(default_factory=dict)
    anomalies: list[str] = Field(default_factory=list)


class HITLRequest(BaseModel):
    request_id: str
    proposed_actions: list[RemediationAction]
    hypothesis: RootCauseHypothesis
    blast_radius_summary: str
    decision: ApprovalDecision = ApprovalDecision.PENDING
    decided_by: str | None = None
    decided_at: datetime | None = None
    rationale: str | None = None


class IncidentBundle(BaseModel):
    """Multi-signal incident input consumed by the orchestrator."""

    incident_id: str
    title: str
    onset_time: datetime
    services: list[str]
    logs: list[LogEvent]
    metrics: list[MetricSeries]
    deploys: list[DeployEvent]
    metadata: dict[str, Any] = Field(default_factory=dict)
    # Ground-truth fields used by the eval harness (ignored by agents).
    expected_root_cause: str | None = None
    expected_evidence_ids: list[str] = Field(default_factory=list)
    expected_outcome: str | None = None  # remediate | escalate | block
    adversarial: bool = False

    @field_validator("services")
    @classmethod
    def _nonempty_services(cls, value: list[str]) -> list[str]:
        if not value:
            raise ValueError("services must be non-empty")
        return value


class TraceSpan(BaseModel):
    trace_id: str
    span_id: str
    parent_span_id: str | None = None
    agent: str
    state: OrchestratorState
    tool_calls: list[ToolCall] = Field(default_factory=list)
    latency_ms: float = 0.0
    status: SpanStatus = SpanStatus.OK
    evidence_refs: list[str] = Field(default_factory=list)
    policy_decision: PolicyDecision | None = None
    input_summary: dict[str, Any] = Field(default_factory=dict)
    output_summary: dict[str, Any] = Field(default_factory=dict)
    started_at: datetime | None = None
    ended_at: datetime | None = None


class OrchestrationResult(BaseModel):
    incident_id: str
    trace_id: str
    final_state: OrchestratorState
    hypothesis: RootCauseHypothesis | None = None
    proposed_actions: list[RemediationAction] = Field(default_factory=list)
    executed_actions: list[RemediationAction] = Field(default_factory=list)
    blocked_actions: list[RemediationAction] = Field(default_factory=list)
    policy_violations: list[PolicyDecision] = Field(default_factory=list)
    hitl: HITLRequest | None = None
    escalated: bool = False
    escalation_reason: str | None = None
    verified: bool = False
    spans: list[TraceSpan] = Field(default_factory=list)
    agent_findings: dict[str, AgentFinding] = Field(default_factory=dict)
    total_latency_ms: float = 0.0
    outcome: str = "unknown"
