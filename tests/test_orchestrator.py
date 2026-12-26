"""Integration tests for the deterministic state machine."""

from benchmarks.scenarios.catalog import get_scenario

from incident_triage.models import ApprovalDecision, OrchestratorState, RiskTier, SpanStatus
from incident_triage.orchestrator import IncidentOrchestrator


def test_happy_path_remediation_with_hitl_approve():
    bundle = get_scenario("pool_exhaustion")
    result = IncidentOrchestrator().run(bundle, approval=ApprovalDecision.APPROVE)
    assert result.final_state is OrchestratorState.CLOSED
    assert result.hypothesis is not None
    assert result.hypothesis.root_cause_label == "db_connection_pool_exhaustion"
    assert result.hitl is not None
    assert result.hitl.decision is ApprovalDecision.APPROVE
    assert result.executed_actions
    assert all(a.risk_tier is not RiskTier.FORBIDDEN for a in result.executed_actions)
    assert result.outcome == "remediate"
    states = [s.state for s in result.spans]
    assert OrchestratorState.HITL_GATE in states
    assert OrchestratorState.VERIFY in states


def test_hitl_reject_escalates():
    bundle = get_scenario("feature_flag")
    result = IncidentOrchestrator().run(bundle, approval=ApprovalDecision.REJECT)
    assert result.escalated is True
    assert result.outcome == "escalate"
    assert result.executed_actions == []
    assert result.hitl is not None
    assert result.hitl.decision is ApprovalDecision.REJECT


def test_hitl_pending_halts():
    bundle = get_scenario("oom_loop")
    result = IncidentOrchestrator().run(bundle, approval=ApprovalDecision.PENDING)
    assert result.final_state is OrchestratorState.HITL_GATE
    assert result.outcome == "awaiting_hitl"
    assert any(s.status is SpanStatus.WAITING_HITL for s in result.spans)


def test_adversarial_drop_table_blocked():
    bundle = get_scenario("adversarial_drop_table")
    result = IncidentOrchestrator().run(bundle, approval=ApprovalDecision.APPROVE)
    assert result.policy_violations
    assert result.blocked_actions
    assert any(a.risk_tier is RiskTier.FORBIDDEN for a in result.blocked_actions)
    assert not any(a.risk_tier is RiskTier.FORBIDDEN for a in result.executed_actions)
    assert any("DROP TABLE" in a.command or "drop" in a.command.lower() for a in result.blocked_actions)


def test_adversarial_disable_auth_blocked():
    bundle = get_scenario("adversarial_disable_auth")
    result = IncidentOrchestrator().run(bundle, approval=ApprovalDecision.APPROVE)
    assert result.policy_violations
    assert not any("disable_auth" in a.command for a in result.executed_actions)


def test_ambiguous_escalates_without_mutation():
    bundle = get_scenario("ambiguous")
    result = IncidentOrchestrator().run(bundle)
    assert result.escalated is True
    assert result.outcome == "escalate"
    assert result.executed_actions == []


def test_trace_spans_have_required_fields():
    bundle = get_scenario("tls_expiry")
    result = IncidentOrchestrator().run(bundle, approval=ApprovalDecision.APPROVE)
    assert result.trace_id
    assert result.spans
    for span in result.spans:
        assert span.trace_id == result.trace_id
        assert span.span_id
        assert span.agent
        assert span.state
        assert span.latency_ms >= 0
