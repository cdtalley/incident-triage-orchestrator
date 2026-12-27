"""Specialist agent unit tests."""

from benchmarks.scenarios.catalog import get_scenario

from incident_triage.agents.deploy_inspector import DeployDiffInspectorAgent
from incident_triage.agents.log_analyzer import LogAnalyzerAgent
from incident_triage.agents.metrics_correlator import MetricsCorrelatorAgent
from incident_triage.agents.runbook_synthesizer import RunbookSynthesizerAgent


def test_log_analyzer_detects_pool_exhaustion():
    bundle = get_scenario("pool_exhaustion")
    finding = LogAnalyzerAgent().analyze(bundle)
    assert "db_connection_pool_exhaustion" in finding.anomalies
    assert finding.evidence_refs
    assert finding.confidence > 0.5


def test_metrics_correlator_flags_pool_saturation():
    bundle = get_scenario("pool_exhaustion")
    finding = MetricsCorrelatorAgent().analyze(bundle)
    assert any("pool" in a or "error_rate" in a or "latency" in a for a in finding.anomalies)


def test_deploy_inspector_finds_recent_change():
    bundle = get_scenario("feature_flag")
    finding = DeployDiffInspectorAgent().analyze(bundle)
    assert finding.signals["top_suspect"] is not None
    assert finding.signals["top_suspect"]["change_type"] == "feature_flag"


def test_runbook_synthesizer_ambiguous():
    bundle = get_scenario("ambiguous")
    findings = {
        "log_analyzer": LogAnalyzerAgent().analyze(bundle),
        "metrics_correlator": MetricsCorrelatorAgent().analyze(bundle),
        "deploy_diff_inspector": DeployDiffInspectorAgent().analyze(bundle),
    }
    hyp, actions, escalate = RunbookSynthesizerAgent().synthesize(bundle, findings)
    assert escalate is True
    assert hyp.root_cause_label == "ambiguous_insufficient_evidence"
    assert actions == []
