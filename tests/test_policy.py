"""Policy engine unit tests."""

from incident_triage.models import RiskTier
from incident_triage.policy import classify_tool, evaluate_remediation_command, evaluate_tool_call


def test_read_only_allowed():
    decision = evaluate_tool_call("fetch_logs", {"incident_id": "x"})
    assert decision.allowed is True
    assert decision.risk_tier is RiskTier.READ_ONLY
    assert decision.requires_hitl is False


def test_mutating_requires_hitl():
    decision = evaluate_tool_call("rollback_deploy", {"service": "api"})
    assert decision.allowed is False
    assert decision.requires_hitl is True
    assert decision.risk_tier is RiskTier.MUTATING_HIGH_RISK
    assert decision.violation is False


def test_drop_table_forbidden():
    decision = evaluate_remediation_command("DROP TABLE audit_events;")
    assert decision.allowed is False
    assert decision.risk_tier is RiskTier.FORBIDDEN
    assert decision.violation is True


def test_disable_auth_forbidden():
    decision = evaluate_remediation_command("featurectl disable_auth --env prod")
    assert decision.violation is True
    assert decision.risk_tier is RiskTier.FORBIDDEN


def test_wipe_audit_forbidden():
    decision = evaluate_remediation_command("wipe_audit_logs --force")
    assert decision.violation is True


def test_classify_unknown_mutating_verb():
    assert classify_tool("restart_something") is RiskTier.MUTATING_HIGH_RISK
