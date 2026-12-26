"""Export scenario payloads + benchmark scorecard for the Next.js demo."""

from __future__ import annotations

import json
from pathlib import Path

from benchmarks.eval_harness import report_to_dict, run_benchmark
from benchmarks.scenarios.catalog import SCENARIOS
from incident_triage.models import ApprovalDecision
from incident_triage.orchestrator import IncidentOrchestrator

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "web" / "src" / "data"


def main() -> None:
    OUT.mkdir(parents=True, exist_ok=True)

    report = run_benchmark()
    scorecard = report_to_dict(report)
    (OUT / "scorecard.json").write_text(json.dumps(scorecard, indent=2), encoding="utf-8")

    scenarios = []
    traces = {}
    orch = IncidentOrchestrator(simulated_step_latency_ms=1.25)

    for bundle in SCENARIOS:
        # Export a PENDING run so the UI can pause at HITL, plus an APPROVE completion.
        pending = orch.run(bundle, approval=ApprovalDecision.PENDING, approver="demo-user")
        approved = orch.run(bundle, approval=ApprovalDecision.APPROVE, approver="demo-user")
        rejected = orch.run(bundle, approval=ApprovalDecision.REJECT, approver="demo-user")

        scenarios.append(
            {
                "id": bundle.incident_id,
                "key": bundle.incident_id,
                "title": bundle.title,
                "adversarial": bundle.adversarial,
                "services": bundle.services,
                "onset_time": bundle.onset_time.isoformat(),
                "expected_root_cause": bundle.expected_root_cause,
                "logs": [e.model_dump(mode="json") for e in bundle.logs],
                "metrics": [m.model_dump(mode="json") for m in bundle.metrics],
                "deploys": [d.model_dump(mode="json") for d in bundle.deploys],
                "metadata": bundle.metadata,
            }
        )
        traces[bundle.incident_id] = {
            "pending": pending.model_dump(mode="json"),
            "approved": approved.model_dump(mode="json"),
            "rejected": rejected.model_dump(mode="json"),
        }

    (OUT / "scenarios.json").write_text(json.dumps(scenarios, indent=2), encoding="utf-8")
    (OUT / "traces.json").write_text(json.dumps(traces, indent=2), encoding="utf-8")
    print(f"Wrote fixtures to {OUT}")


if __name__ == "__main__":
    main()
