"""CLI entrypoints for running a single incident triage."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from incident_triage.models import ApprovalDecision, IncidentBundle
from incident_triage.orchestrator import IncidentOrchestrator


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run multi-agent incident triage")
    parser.add_argument("incident", type=Path, help="Path to IncidentBundle JSON")
    parser.add_argument(
        "--approval",
        choices=["APPROVE", "REJECT", "PENDING"],
        default=None,
        help="HITL decision for mutating actions",
    )
    parser.add_argument("--approver", default="sre@example.com")
    parser.add_argument("--trace-out", type=Path, default=None, help="Write OTel-style spans JSON")
    parser.add_argument("--result-out", type=Path, default=None, help="Write OrchestrationResult JSON")
    args = parser.parse_args(argv)

    bundle = IncidentBundle.model_validate_json(args.incident.read_text(encoding="utf-8"))
    approval = ApprovalDecision(args.approval) if args.approval else None
    result = IncidentOrchestrator().run(bundle, approval=approval, approver=args.approver)

    payload = result.model_dump(mode="json")
    print(json.dumps(payload, indent=2))

    if args.trace_out:
        args.trace_out.write_text(json.dumps(payload["spans"], indent=2), encoding="utf-8")
    if args.result_out:
        args.result_out.write_text(json.dumps(payload, indent=2), encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
