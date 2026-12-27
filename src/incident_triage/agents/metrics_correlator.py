"""Metrics Correlator Agent: latency, error-rate, queue depth, saturation, pool exhaustion."""

from __future__ import annotations

from datetime import timedelta
from statistics import mean, median
from typing import Any

from incident_triage.agents.base import SpecialistAgent
from incident_triage.models import AgentFinding, EvidenceRef, IncidentBundle, MetricSeries

ANOMALY_RULES: list[tuple[str, str, float, str]] = [
    # (metric substring, label, threshold multiplier vs baseline, unit hint)
    ("p95_latency", "p95_latency_spike", 2.0, "ms"),
    ("latency_p95", "p95_latency_spike", 2.0, "ms"),
    ("error_rate", "error_rate_anomaly", 3.0, "ratio"),
    ("queue_depth", "queue_depth_high", 2.5, "count"),
    ("consumer_lag", "queue_depth_high", 2.5, "count"),
    ("cpu_utilization", "cpu_saturation", 1.5, "ratio"),
    ("memory_utilization", "memory_saturation", 1.4, "ratio"),
    ("db_pool_active", "db_pool_exhaustion", 1.3, "count"),
    ("db_pool_waiting", "db_pool_exhaustion", 2.0, "count"),
    ("oom_kills", "memory_leak_oom", 1.0, "count"),
]


def _baseline_and_window(series: MetricSeries, onset) -> tuple[list[float], list[float], list]:
    baseline_end = onset
    baseline_start = onset - timedelta(minutes=30)
    window_end = onset + timedelta(minutes=20)
    baseline = [p.value for p in series.points if baseline_start <= p.timestamp < baseline_end]
    window = [p for p in series.points if onset <= p.timestamp <= window_end]
    return baseline, [p.value for p in window], window


class MetricsCorrelatorAgent(SpecialistAgent):
    name = "metrics_correlator"

    def analyze(self, bundle: IncidentBundle, context: dict[str, Any] | None = None) -> AgentFinding:
        del context
        anomalies: list[str] = []
        evidence: list[EvidenceRef] = []
        signals: dict[str, Any] = {"series_analyzed": [], "anomaly_details": []}

        for series in bundle.metrics:
            baseline_vals, window_vals, window_points = _baseline_and_window(series, bundle.onset_time)
            if not window_vals:
                continue
            signals["series_analyzed"].append(series.name)
            baseline_med = median(baseline_vals) if baseline_vals else 0.0
            window_mean = mean(window_vals)
            peak = max(window_vals)

            for substr, label, mult, _unit in ANOMALY_RULES:
                if substr not in series.name.lower():
                    continue
                triggered = False
                if baseline_med > 0 and window_mean >= baseline_med * mult:
                    triggered = True
                elif (
                    baseline_med == 0
                    and peak > 0
                    and label
                    in {
                        "db_pool_exhaustion",
                        "memory_leak_oom",
                        "queue_depth_high",
                        "error_rate_anomaly",
                    }
                ):
                    triggered = True
                elif label in {"cpu_saturation", "memory_saturation"} and peak >= 0.90:
                    triggered = True
                elif label == "db_pool_exhaustion" and peak >= 0.95 and series.unit in {"ratio", "%"}:
                    triggered = True

                if triggered:
                    anomalies.append(label)
                    peak_point = max(window_points, key=lambda p: p.value)
                    evidence.append(
                        EvidenceRef(
                            evidence_id=peak_point.metric_id,
                            source="metric",
                            excerpt=(
                                f"{series.name} peak={peak_point.value:.3f} "
                                f"(baseline_med={baseline_med:.3f}, window_mean={window_mean:.3f})"
                            ),
                            timestamp=peak_point.timestamp,
                            relevance=0.9,
                        )
                    )
                    signals["anomaly_details"].append(
                        {
                            "metric": series.name,
                            "label": label,
                            "peak": peak,
                            "baseline_median": baseline_med,
                            "window_mean": window_mean,
                        }
                    )

        # Correlate multi-signal coincidence near onset
        unique = list(dict.fromkeys(anomalies))
        confidence = 0.3
        if unique:
            confidence = min(0.96, 0.4 + 0.15 * len(unique) + 0.05 * len(evidence))

        summary = (
            f"Correlated {len(unique)} metric anomaly classes across {len(signals['series_analyzed'])} series."
            if unique
            else "No strong metric anomalies correlated to onset window."
        )

        return AgentFinding(
            agent=self.name,
            summary=summary,
            confidence=round(confidence, 3),
            evidence_refs=evidence[:12],
            signals=signals,
            anomalies=unique or ["no_metric_anomaly"],
        )
