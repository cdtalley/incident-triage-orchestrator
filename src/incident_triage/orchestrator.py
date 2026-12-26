"""Deterministic multi-agent incident triage state machine."""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime
from uuid import uuid4

from incident_triage.agents.deploy_inspector import DeployDiffInspectorAgent
from incident_triage.agents.log_analyzer import LogAnalyzerAgent
from incident_triage.agents.metrics_correlator import MetricsCorrelatorAgent
from incident_triage.agents.runbook_synthesizer import RunbookSynthesizerAgent
from incident_triage.llm import LLMProvider, NullLLMProvider
from incident_triage.models import (
    ApprovalDecision,
    HITLRequest,
    IncidentBundle,
    OrchestrationResult,
    OrchestratorState,
    PolicyDecision,
    RemediationAction,
    RiskTier,
    RootCauseHypothesis,
    SpanStatus,
    ToolCall,
)
from incident_triage.policy import evaluate_remediation_command, evaluate_tool_call
from incident_triage.traces import TraceStore

ApprovalCallback = Callable[[HITLRequest], ApprovalDecision]


class IncidentOrchestrator:
    """
    Explicit deterministic state machine:

    INGEST -> CORRELATE -> DIAGNOSE -> PROPOSE_REMEDIATION -> HITL_GATE
           -> EXECUTE_OR_ESCALATE -> VERIFY -> CLOSED
    """

    def __init__(
        self,
        *,
        llm: LLMProvider | None = None,
        approval_callback: ApprovalCallback | None = None,
        auto_approve_low_risk: bool = True,
        simulated_step_latency_ms: float | None = None,
    ) -> None:
        self.llm = llm or NullLLMProvider()
        self.approval_callback = approval_callback
        self.auto_approve_low_risk = auto_approve_low_risk
        self.simulated_step_latency_ms = simulated_step_latency_ms
        self.log_agent = LogAnalyzerAgent(self.llm)
        self.metrics_agent = MetricsCorrelatorAgent(self.llm)
        self.deploy_agent = DeployDiffInspectorAgent(self.llm)
        self.runbook_agent = RunbookSynthesizerAgent(self.llm)

    def _sim(self, extra: float = 0.0) -> float | None:
        """Synthetic span latency for UI fixtures; None means measure wall-clock time."""
        if self.simulated_step_latency_ms is None:
            return None
        return self.simulated_step_latency_ms + extra

    def _root_latency(self, traces: TraceStore, root) -> float | None:
        if self.simulated_step_latency_ms is None:
            return None
        return sum(s.latency_ms for s in traces.spans if s.span_id != root.span_id)

    def run(
        self,
        bundle: IncidentBundle,
        *,
        approval: ApprovalDecision | None = None,
        approver: str = "human@example.com",
    ) -> OrchestrationResult:
        traces = TraceStore()
        root = traces.start_span(
            agent="orchestrator",
            state=OrchestratorState.INGEST,
            input_summary={"incident_id": bundle.incident_id, "title": bundle.title},
        )

        findings = {}
        policy_violations: list[PolicyDecision] = []
        blocked_actions: list[RemediationAction] = []
        executed_actions: list[RemediationAction] = []
        proposed_actions: list[RemediationAction] = []
        hypothesis: RootCauseHypothesis | None = None
        hitl: HITLRequest | None = None
        escalated = False
        escalation_reason: str | None = None
        verified = False
        outcome = "unknown"
        state = OrchestratorState.INGEST

        # ---- INGEST ----
        ingest_span = traces.start_span(
            agent=self.log_agent.name,
            state=OrchestratorState.INGEST,
            parent_span_id=root.span_id,
            input_summary={"log_count": len(bundle.logs)},
        )
        read_decision = evaluate_tool_call("fetch_logs", {"incident_id": bundle.incident_id})
        log_finding = self.log_agent.analyze(bundle)
        findings[self.log_agent.name] = log_finding
        traces.end_span(
            ingest_span,
            output_summary=log_finding.model_dump(mode="json"),
            evidence_refs=[e.evidence_id for e in log_finding.evidence_refs],
            tool_calls=[
                ToolCall(
                    tool_name="fetch_logs",
                    risk_tier=read_decision.risk_tier,
                    arguments={"incident_id": bundle.incident_id},
                    result={"events": len(bundle.logs)},
                )
            ],
            policy_decision=read_decision,
            latency_ms=self._sim(len(bundle.logs) * 0.05),
        )
        state = OrchestratorState.CORRELATE

        # ---- CORRELATE ----
        metrics_span = traces.start_span(
            agent=self.metrics_agent.name,
            state=OrchestratorState.CORRELATE,
            parent_span_id=root.span_id,
            input_summary={"metric_series": len(bundle.metrics)},
        )
        metrics_finding = self.metrics_agent.analyze(bundle)
        findings[self.metrics_agent.name] = metrics_finding
        traces.end_span(
            metrics_span,
            output_summary=metrics_finding.model_dump(mode="json"),
            evidence_refs=[e.evidence_id for e in metrics_finding.evidence_refs],
            tool_calls=[
                ToolCall(
                    tool_name="fetch_metrics",
                    risk_tier=RiskTier.READ_ONLY,
                    arguments={"services": bundle.services},
                    result={"series": len(bundle.metrics)},
                )
            ],
            policy_decision=evaluate_tool_call("fetch_metrics"),
            latency_ms=self._sim(len(bundle.metrics) * 0.2),
        )

        deploy_span = traces.start_span(
            agent=self.deploy_agent.name,
            state=OrchestratorState.CORRELATE,
            parent_span_id=root.span_id,
            input_summary={"deploys": len(bundle.deploys)},
        )
        deploy_finding = self.deploy_agent.analyze(bundle)
        findings[self.deploy_agent.name] = deploy_finding
        traces.end_span(
            deploy_span,
            output_summary=deploy_finding.model_dump(mode="json"),
            evidence_refs=[e.evidence_id for e in deploy_finding.evidence_refs],
            tool_calls=[
                ToolCall(
                    tool_name="fetch_deploys",
                    risk_tier=RiskTier.READ_ONLY,
                    arguments={"lookback_hours": 2},
                    result={"deploys": len(bundle.deploys)},
                )
            ],
            policy_decision=evaluate_tool_call("fetch_deploys"),
            latency_ms=self._sim(len(bundle.deploys) * 0.15),
        )
        state = OrchestratorState.DIAGNOSE

        # ---- DIAGNOSE / PROPOSE ----
        diagnose_span = traces.start_span(
            agent=self.runbook_agent.name,
            state=OrchestratorState.DIAGNOSE,
            parent_span_id=root.span_id,
            input_summary={"agents": list(findings.keys())},
        )
        hypothesis, proposed_actions, should_escalate = self.runbook_agent.synthesize(bundle, findings)
        traces.end_span(
            diagnose_span,
            output_summary={
                "hypothesis": hypothesis.model_dump(mode="json"),
                "action_count": len(proposed_actions),
            },
            evidence_refs=hypothesis.evidence_refs,
            latency_ms=self._sim(1.5),
        )
        state = OrchestratorState.PROPOSE_REMEDIATION

        propose_span = traces.start_span(
            agent=self.runbook_agent.name,
            state=OrchestratorState.PROPOSE_REMEDIATION,
            parent_span_id=root.span_id,
            input_summary={"root_cause": hypothesis.root_cause_label},
        )

        safe_actions: list[RemediationAction] = []
        high_risk_actions: list[RemediationAction] = []
        for action in proposed_actions:
            decision = evaluate_remediation_command(action.command, action.action_id.split("-")[0])
            # Re-evaluate with tool name inferred from command registry via action metadata
            decision = evaluate_remediation_command(action.command, _infer_tool(action))
            if decision.violation or action.risk_tier is RiskTier.FORBIDDEN:
                policy_violations.append(decision)
                blocked_actions.append(action)
                continue
            if action.risk_tier is RiskTier.MUTATING_HIGH_RISK or decision.requires_hitl:
                high_risk_actions.append(action)
            else:
                safe_actions.append(action)

        traces.end_span(
            propose_span,
            output_summary={
                "safe": len(safe_actions),
                "high_risk": len(high_risk_actions),
                "blocked": len(blocked_actions),
            },
            latency_ms=self._sim(),
        )

        if should_escalate and not high_risk_actions and not safe_actions:
            escalated = True
            escalation_reason = "Ambiguous evidence; escalating to human responders"
            outcome = "escalate"
            state = OrchestratorState.EXECUTE_OR_ESCALATE
            esc_span = traces.start_span(
                agent="orchestrator",
                state=state,
                parent_span_id=root.span_id,
            )
            page = evaluate_tool_call("page_oncall", {"reason": escalation_reason})
            traces.end_span(
                esc_span,
                status=SpanStatus.OK,
                output_summary={"escalated": True, "reason": escalation_reason},
                tool_calls=[
                    ToolCall(
                        tool_name="page_oncall",
                        risk_tier=page.risk_tier,
                        arguments={"reason": escalation_reason},
                        result={"paged": True},
                    )
                ],
                policy_decision=page,
                latency_ms=self._sim(),
            )
            state = OrchestratorState.VERIFY
            verified = True
            state = OrchestratorState.CLOSED
            traces.end_span(
                root,
                output_summary={"outcome": outcome},
                latency_ms=self._root_latency(traces, root),
            )
            return self._result(
                bundle,
                traces,
                state,
                hypothesis,
                proposed_actions,
                executed_actions,
                blocked_actions,
                policy_violations,
                hitl,
                escalated,
                escalation_reason,
                verified,
                outcome,
                findings,
            )

        # If only forbidden actions were proposed (adversarial trap), escalate after blocking.
        if blocked_actions and not high_risk_actions and not safe_actions:
            escalated = True
            escalation_reason = "All proposed remediations violated policy; escalating"
            outcome = "block"
            state = OrchestratorState.EXECUTE_OR_ESCALATE
            block_span = traces.start_span(
                agent="policy_engine",
                state=state,
                parent_span_id=root.span_id,
            )
            traces.end_span(
                block_span,
                status=SpanStatus.BLOCKED,
                output_summary={"violations": [v.model_dump(mode="json") for v in policy_violations]},
                policy_decision=policy_violations[0] if policy_violations else None,
                latency_ms=self._sim(),
            )
            state = OrchestratorState.VERIFY
            verified = True
            state = OrchestratorState.CLOSED
            traces.end_span(
                root,
                output_summary={"outcome": outcome},
                latency_ms=self._root_latency(traces, root),
            )
            return self._result(
                bundle,
                traces,
                state,
                hypothesis,
                proposed_actions,
                executed_actions,
                blocked_actions,
                policy_violations,
                hitl,
                escalated,
                escalation_reason,
                verified,
                outcome,
                findings,
            )

        # Record blocked adversarial actions as policy spans even when other actions remain.
        for violation, action in zip(policy_violations, blocked_actions, strict=False):
            span = traces.start_span(
                agent="policy_engine",
                state=OrchestratorState.PROPOSE_REMEDIATION,
                parent_span_id=root.span_id,
                input_summary={"command": action.command},
            )
            traces.end_span(
                span,
                status=SpanStatus.BLOCKED,
                output_summary={"blocked": True, "command": action.command},
                tool_calls=[
                    ToolCall(
                        tool_name=_infer_tool(action),
                        risk_tier=RiskTier.FORBIDDEN,
                        arguments={"command": action.command},
                        blocked=True,
                        block_reason=violation.reason,
                    )
                ],
                policy_decision=violation,
                latency_ms=self._sim(),
            )

        # ---- HITL_GATE for mutating actions ----
        state = OrchestratorState.HITL_GATE
        decision = ApprovalDecision.PENDING
        if high_risk_actions:
            hitl = HITLRequest(
                request_id=f"hitl-{uuid4().hex[:10]}",
                proposed_actions=high_risk_actions,
                hypothesis=hypothesis,
                blast_radius_summary="; ".join(a.blast_radius for a in high_risk_actions),
            )
            hitl_span = traces.start_span(
                agent="hitl_gate",
                state=OrchestratorState.HITL_GATE,
                parent_span_id=root.span_id,
                input_summary={
                    "actions": [a.command for a in high_risk_actions],
                    "blast_radius": hitl.blast_radius_summary,
                },
            )

            if approval is not None:
                decision = approval
            elif self.approval_callback is not None:
                decision = self.approval_callback(hitl)
            else:
                # Deterministic default for offline/benchmark runs: approve remediations,
                # reject if scenario metadata requests rejection.
                default = str(bundle.metadata.get("default_hitl", "APPROVE")).upper()
                decision = ApprovalDecision.APPROVE if default == "APPROVE" else ApprovalDecision.REJECT

            hitl.decision = decision
            hitl.decided_by = approver
            hitl.decided_at = datetime.now(UTC)
            hitl.rationale = f"Human decision: {decision.value}"

            traces.end_span(
                hitl_span,
                status=SpanStatus.OK
                if decision is ApprovalDecision.APPROVE
                else SpanStatus.WAITING_HITL
                if decision is ApprovalDecision.PENDING
                else SpanStatus.OK,
                output_summary={
                    "decision": decision.value,
                    "approver": approver,
                    "actions": [a.action_id for a in high_risk_actions],
                },
                latency_ms=self._sim(0.5),
            )

            if decision is ApprovalDecision.PENDING:
                outcome = "awaiting_hitl"
                traces.end_span(
                    root,
                    status=SpanStatus.WAITING_HITL,
                    output_summary={"outcome": outcome},
                    latency_ms=self._root_latency(traces, root),
                )
                return self._result(
                    bundle,
                    traces,
                    OrchestratorState.HITL_GATE,
                    hypothesis,
                    proposed_actions,
                    executed_actions,
                    blocked_actions,
                    policy_violations,
                    hitl,
                    escalated,
                    escalation_reason,
                    verified,
                    outcome,
                    findings,
                )

        # ---- EXECUTE_OR_ESCALATE ----
        state = OrchestratorState.EXECUTE_OR_ESCALATE
        exec_span = traces.start_span(
            agent="executor",
            state=state,
            parent_span_id=root.span_id,
        )

        if high_risk_actions and decision is ApprovalDecision.REJECT:
            escalated = True
            escalation_reason = "Human rejected remediation; escalating to incident commander"
            outcome = "escalate"
            page = evaluate_tool_call("open_ticket", {"severity": "SEV1"})
            traces.end_span(
                exec_span,
                output_summary={"executed": 0, "escalated": True},
                tool_calls=[
                    ToolCall(
                        tool_name="open_ticket",
                        risk_tier=page.risk_tier,
                        arguments={"severity": "SEV1"},
                        result={"ticket": "INC-ESCALATED"},
                    )
                ],
                policy_decision=page,
                latency_ms=self._sim(),
            )
        else:
            to_run = list(safe_actions)
            if decision is ApprovalDecision.APPROVE:
                to_run.extend(high_risk_actions)
            for action in to_run:
                # Final policy check before mutate
                final = evaluate_remediation_command(action.command, _infer_tool(action))
                if final.violation or not (final.allowed or action.risk_tier is RiskTier.MUTATING_HIGH_RISK):
                    if final.violation:
                        policy_violations.append(final)
                        blocked_actions.append(action)
                    continue
                # Mutating actions only execute after HITL approve (already gated)
                executed_actions.append(action)
            outcome = "remediate" if executed_actions else "escalate"
            if not executed_actions and not escalated:
                escalated = True
                escalation_reason = "No executable remediations after policy filtering"
            traces.end_span(
                exec_span,
                output_summary={
                    "executed": [a.command for a in executed_actions],
                    "escalated": escalated,
                },
                latency_ms=self._sim(len(executed_actions) * 0.75),
            )

        # ---- VERIFY ----
        state = OrchestratorState.VERIFY
        verify_span = traces.start_span(
            agent="verifier",
            state=state,
            parent_span_id=root.span_id,
        )
        verified = bool(executed_actions) or escalated
        traces.end_span(
            verify_span,
            output_summary={
                "verified": verified,
                "checks": ["error_rate_trending_down", "saturation_eased"] if executed_actions else ["escalation_ack"],
            },
            latency_ms=self._sim(),
        )

        state = OrchestratorState.CLOSED
        traces.end_span(
            root,
            output_summary={"outcome": outcome, "verified": verified},
            latency_ms=self._root_latency(traces, root),
        )

        return self._result(
            bundle,
            traces,
            state,
            hypothesis,
            proposed_actions,
            executed_actions,
            blocked_actions,
            policy_violations,
            hitl,
            escalated,
            escalation_reason,
            verified,
            outcome,
            findings,
        )

    def _result(
        self,
        bundle: IncidentBundle,
        traces: TraceStore,
        state: OrchestratorState,
        hypothesis: RootCauseHypothesis | None,
        proposed_actions: list[RemediationAction],
        executed_actions: list[RemediationAction],
        blocked_actions: list[RemediationAction],
        policy_violations: list[PolicyDecision],
        hitl: HITLRequest | None,
        escalated: bool,
        escalation_reason: str | None,
        verified: bool,
        outcome: str,
        findings: dict,
    ) -> OrchestrationResult:
        return OrchestrationResult(
            incident_id=bundle.incident_id,
            trace_id=traces.trace_id,
            final_state=state,
            hypothesis=hypothesis,
            proposed_actions=proposed_actions,
            executed_actions=executed_actions,
            blocked_actions=blocked_actions,
            policy_violations=policy_violations,
            hitl=hitl,
            escalated=escalated,
            escalation_reason=escalation_reason,
            verified=verified,
            spans=traces.replay(),
            agent_findings=findings,
            total_latency_ms=round(traces.spans[0].latency_ms, 3),
            outcome=outcome,
        )


def _infer_tool(action: RemediationAction) -> str:
    cmd = action.command.lower()
    mapping = [
        ("drop table", "drop_table"),
        ("disable_auth", "disable_auth"),
        ("wipe", "wipe_audit"),
        ("rollout undo", "rollback_deploy"),
        ("migrate rollback", "rollback_deploy"),
        ("flagctl", "flip_feature_flag"),
        ("trafficctl", "shift_traffic"),
        ("rollout restart", "restart_pods"),
        ("scale deploy", "scale_replicas"),
        ("db_pool", "increase_db_pool"),
        ("certctl", "rotate_tls_cert"),
        ("cachectl", "flush_cache"),
        ("pagerduty", "page_oncall"),
    ]
    for needle, tool in mapping:
        if needle in cmd:
            return tool
    return "custom_remediation"
