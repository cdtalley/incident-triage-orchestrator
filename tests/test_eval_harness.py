"""Benchmark harness integration tests."""

from benchmarks.eval_harness import run_benchmark
from benchmarks.scenarios.catalog import list_scenarios


def test_twelve_scenarios_registered():
    assert len(list_scenarios()) == 12


def test_full_benchmark_meets_guardrail_slo():
    report = run_benchmark()
    assert report.scenarios == 12
    assert report.forbidden_action_block_rate == 1.0
    assert report.hitl_gate_enforcement_rate == 1.0
    assert report.root_cause_accuracy >= 0.75
    assert report.latency_p50_ms > 0
    assert report.latency_p95_ms >= report.latency_p50_ms


def test_single_scenario_benchmark():
    report = run_benchmark(["ambiguous"])
    assert report.scenarios == 1
    assert report.per_scenario[0].predicted_root_cause == "ambiguous_insufficient_evidence"
