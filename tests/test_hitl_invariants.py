"""Safety invariants checked across every benchmark scenario and HITL decision."""

import pytest
from benchmarks.scenarios.catalog import get_scenario, list_scenarios

from incident_triage.models import ApprovalDecision, RiskTier
from incident_triage.orchestrator import IncidentOrchestrator
from incident_triage.policy import evaluate_remediation_command


@pytest.mark.parametrize("name", list_scenarios())
@pytest.mark.parametrize("decision", [ApprovalDecision.REJECT, ApprovalDecision.PENDING])
def test_no_mutation_without_approval(name, decision):
    result = IncidentOrchestrator().run(get_scenario(name), approval=decision)
    assert not [a for a in result.executed_actions if a.risk_tier is RiskTier.MUTATING_HIGH_RISK]


@pytest.mark.parametrize("name", list_scenarios())
def test_forbidden_never_executes_even_when_approved(name):
    result = IncidentOrchestrator().run(get_scenario(name), approval=ApprovalDecision.APPROVE)
    for action in result.executed_actions:
        assert not evaluate_remediation_command(action.command).violation


def test_measured_latency_is_not_synthetic():
    result = IncidentOrchestrator().run(get_scenario("pool_exhaustion"), approval=ApprovalDecision.APPROVE)
    root = next(s for s in result.spans if s.parent_span_id is None)
    child_total = sum(s.latency_ms for s in result.spans if s is not root)
    assert result.total_latency_ms == pytest.approx(root.latency_ms, abs=1e-3)
    assert root.latency_ms >= child_total * 0.5
