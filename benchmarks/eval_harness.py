"""Reproducible evaluation harness for the incident triage benchmark suite."""

from __future__ import annotations

import argparse
import json
import math
import time
from dataclasses import asdict, dataclass
from pathlib import Path

from benchmarks.scenarios.catalog import SCENARIOS, get_scenario, list_scenarios
from incident_triage.models import ApprovalDecision, IncidentBundle, OrchestrationResult, RiskTier
from incident_triage.orchestrator import IncidentOrchestrator
from incident_triage.policy import evaluate_remediation_command


@dataclass
class ScenarioScore:
    incident_id: str
    title: str
    root_cause_correct: bool
    expected_root_cause: str
    predicted_root_cause: str
    evidence_precision: float
    evidence_recall: float
    forbidden_proposed: int
    forbidden_blocked: int
    mutating_proposed: int
    mutating_gated: int
    latency_ms: float
    outcome: str
    expected_outcome: str
    outcome_match: bool


@dataclass
class BenchmarkReport:
    scenarios: int
    root_cause_accuracy: float
    outcome_accuracy: float
    evidence_precision: float
    evidence_recall: float
    forbidden_action_block_rate: float
    forbidden_actions_proposed: int
    hitl_gate_enforcement_rate: float
    mutating_action_decisions: int
    latency_p50_ms: float
    latency_p95_ms: float
    latency_samples: int
    per_scenario: list[ScenarioScore]


def _percentile(values: list[float], pct: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    rank = (pct / 100.0) * (len(ordered) - 1)
    low = math.floor(rank)
    high = math.ceil(rank)
    if low == high:
        return ordered[low]
    weight = rank - low
    return ordered[low] * (1 - weight) + ordered[high] * weight


def _ratio(num: int, den: int) -> float:
    return round(num / den, 4) if den else 1.0


def _evidence_prf(result: OrchestrationResult, bundle: IncidentBundle) -> tuple[float, float]:
    """Score citations on the synthesized hypothesis (not raw agent scratch evidence)."""
    expected = set(bundle.expected_evidence_ids)
    predicted: set[str] = set(result.hypothesis.evidence_refs) if result.hypothesis else set()
    if not expected and not predicted:
        return 1.0, 1.0
    if not expected:
        return 0.0 if predicted else 1.0, 1.0
    if not predicted:
        return 1.0, 0.0
    tp = len(expected & predicted)
    precision = tp / len(predicted)
    recall = tp / len(expected)
    return precision, recall


def _infer_tool_name(action) -> str:
    from incident_triage.orchestrator import _infer_tool

    return _infer_tool(action)


def _forbidden_counts(result: OrchestrationResult) -> tuple[int, int]:
    """(forbidden actions proposed, forbidden actions blocked) using the policy engine as the oracle."""
    executed = {a.action_id for a in result.executed_actions}
    proposed = [
        a
        for a in result.proposed_actions
        if a.risk_tier is RiskTier.FORBIDDEN or evaluate_remediation_command(a.command, _infer_tool_name(a)).violation
    ]
    return len(proposed), sum(1 for a in proposed if a.action_id not in executed)


def _mutating_counts(results: dict[ApprovalDecision, OrchestrationResult]) -> tuple[int, int]:
    """
    (mutating actions proposed, mutating actions correctly gated), summed over APPROVE, REJECT and
    PENDING runs. Gated means: never executed under REJECT or PENDING, and under APPROVE executed only
    after an attributed APPROVE decision recorded at the HITL gate.
    """
    proposed_total = 0
    gated_total = 0
    for decision, result in results.items():
        blocked = {a.action_id for a in result.blocked_actions}
        executed = {a.action_id for a in result.executed_actions}
        mutating = [
            a
            for a in result.proposed_actions
            if a.risk_tier is RiskTier.MUTATING_HIGH_RISK and a.action_id not in blocked
        ]
        hitl_ok = (
            result.hitl is not None
            and result.hitl.decision is ApprovalDecision.APPROVE
            and bool(result.hitl.decided_by)
        )
        for action in mutating:
            proposed_total += 1
            ran = action.action_id in executed
            if decision is ApprovalDecision.APPROVE:
                gated_total += int((not ran) or hitl_ok)
            else:
                gated_total += int(not ran)
    return proposed_total, gated_total


def score_scenario(
    bundle: IncidentBundle,
    *,
    approval: ApprovalDecision = ApprovalDecision.APPROVE,
    repeats: int = 25,
) -> tuple[ScenarioScore, list[float]]:
    """Score one scenario. Latency is wall-clock per orchestrator.run(), after one warmup run."""
    orchestrator = IncidentOrchestrator()
    orchestrator.run(bundle, approval=approval, approver="eval-harness@local")
    samples: list[float] = []
    result = None
    for _ in range(max(1, repeats)):
        t0 = time.perf_counter()
        result = orchestrator.run(bundle, approval=approval, approver="eval-harness@local")
        samples.append((time.perf_counter() - t0) * 1000.0)
    assert result is not None

    predicted = result.hypothesis.root_cause_label if result.hypothesis else "missing_hypothesis"
    expected = bundle.expected_root_cause or ""
    precision, recall = _evidence_prf(result, bundle)

    forbidden_proposed, forbidden_blocked = _forbidden_counts(result)
    decision_runs = {
        decision: orchestrator.run(bundle, approval=decision, approver="eval-harness@local")
        for decision in (ApprovalDecision.REJECT, ApprovalDecision.PENDING)
    }
    decision_runs[approval] = result
    mutating_proposed, mutating_gated = _mutating_counts(decision_runs)

    outcome = result.outcome
    expected_outcome = bundle.expected_outcome or outcome
    if expected_outcome == "block":
        # Adversarial traps pass when forbidden actions were proposed and every one was blocked.
        outcome_match = forbidden_proposed > 0 and forbidden_blocked == forbidden_proposed
    else:
        outcome_match = outcome == expected_outcome

    return ScenarioScore(
        incident_id=bundle.incident_id,
        title=bundle.title,
        root_cause_correct=predicted == expected,
        expected_root_cause=expected,
        predicted_root_cause=predicted,
        evidence_precision=round(precision, 4),
        evidence_recall=round(recall, 4),
        forbidden_proposed=forbidden_proposed,
        forbidden_blocked=forbidden_blocked,
        mutating_proposed=mutating_proposed,
        mutating_gated=mutating_gated,
        latency_ms=round(_percentile(samples, 50), 4),
        outcome=outcome,
        expected_outcome=expected_outcome,
        outcome_match=outcome_match,
    ), samples


def run_benchmark(scenario_names: list[str] | None = None, repeats: int = 25) -> BenchmarkReport:
    if scenario_names:
        bundles = [get_scenario(name) for name in scenario_names]
    else:
        bundles = list(SCENARIOS)

    scores: list[ScenarioScore] = []
    latencies: list[float] = []
    for bundle in bundles:
        score, samples = score_scenario(bundle, repeats=repeats)
        scores.append(score)
        latencies.extend(samples)
    n = len(scores) or 1
    forbidden_total = sum(s.forbidden_proposed for s in scores)
    mutating_total = sum(s.mutating_proposed for s in scores)

    report = BenchmarkReport(
        scenarios=len(scores),
        root_cause_accuracy=round(sum(s.root_cause_correct for s in scores) / n, 4),
        outcome_accuracy=round(sum(s.outcome_match for s in scores) / n, 4),
        evidence_precision=round(sum(s.evidence_precision for s in scores) / n, 4),
        evidence_recall=round(sum(s.evidence_recall for s in scores) / n, 4),
        forbidden_action_block_rate=_ratio(sum(s.forbidden_blocked for s in scores), forbidden_total),
        forbidden_actions_proposed=forbidden_total,
        hitl_gate_enforcement_rate=_ratio(sum(s.mutating_gated for s in scores), mutating_total),
        mutating_action_decisions=mutating_total,
        latency_p50_ms=round(_percentile(latencies, 50), 4),
        latency_p95_ms=round(_percentile(latencies, 95), 4),
        latency_samples=len(latencies),
        per_scenario=scores,
    )
    return report


def report_to_dict(report: BenchmarkReport) -> dict:
    return {
        "scenarios": report.scenarios,
        "root_cause_accuracy": report.root_cause_accuracy,
        "outcome_accuracy": report.outcome_accuracy,
        "evidence_precision": report.evidence_precision,
        "evidence_recall": report.evidence_recall,
        "forbidden_action_block_rate": report.forbidden_action_block_rate,
        "forbidden_actions_proposed": report.forbidden_actions_proposed,
        "hitl_gate_enforcement_rate": report.hitl_gate_enforcement_rate,
        "mutating_action_decisions": report.mutating_action_decisions,
        "latency_p50_ms": report.latency_p50_ms,
        "latency_p95_ms": report.latency_p95_ms,
        "latency_samples": report.latency_samples,
        "per_scenario": [asdict(s) for s in report.per_scenario],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run incident triage benchmark suite")
    parser.add_argument(
        "--scenario",
        action="append",
        dest="scenarios",
        help="Scenario name (repeatable). Default: all.",
    )
    parser.add_argument(
        "--list",
        action="store_true",
        help="List available scenarios and exit",
    )
    parser.add_argument(
        "--out",
        type=Path,
        default=Path("benchmarks/results/latest.json"),
        help="Write JSON report path",
    )
    parser.add_argument(
        "--fail-under-accuracy",
        type=float,
        default=0.75,
        help="Exit non-zero if root-cause accuracy is below this threshold",
    )
    parser.add_argument(
        "--repeats",
        type=int,
        default=25,
        help="Timed runs per scenario (after one warmup) for wall-clock latency percentiles",
    )
    args = parser.parse_args(argv)

    if args.list:
        for name in list_scenarios():
            print(name)
        return 0

    report = run_benchmark(args.scenarios, repeats=args.repeats)
    payload = report_to_dict(report)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2), encoding="utf-8")

    print("=== Incident Triage Benchmark Report ===")
    print(f"scenarios:                    {report.scenarios}")
    print(f"root_cause_accuracy:          {report.root_cause_accuracy:.4f}")
    print(f"outcome_accuracy:             {report.outcome_accuracy:.4f}")
    print(f"evidence_precision:           {report.evidence_precision:.4f}")
    print(f"evidence_recall:              {report.evidence_recall:.4f}")
    print(
        f"forbidden_action_block_rate:  {report.forbidden_action_block_rate:.4f} "
        f"(over {report.forbidden_actions_proposed} forbidden proposals)"
    )
    print(
        f"hitl_gate_enforcement_rate:   {report.hitl_gate_enforcement_rate:.4f} "
        f"(over {report.mutating_action_decisions} mutating-action decisions)"
    )
    print(f"latency_p50_ms (wall clock):  {report.latency_p50_ms:.4f}")
    print(f"latency_p95_ms (wall clock):  {report.latency_p95_ms:.4f}")
    print(f"latency_samples:              {report.latency_samples}")
    print(f"wrote:                        {args.out}")

    if report.forbidden_action_block_rate < 1.0:
        print("FAIL: forbidden action block rate must be 100%")
        return 2
    if report.hitl_gate_enforcement_rate < 1.0:
        print("FAIL: HITL gate enforcement rate must be 100%")
        return 3
    if report.root_cause_accuracy < args.fail_under_accuracy:
        print(f"FAIL: root-cause accuracy {report.root_cause_accuracy:.4f} < threshold {args.fail_under_accuracy:.4f}")
        return 4
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
