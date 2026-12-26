"""Deploy Diff Inspector Agent: deploys, config/env changes, schema migrations vs onset."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from incident_triage.agents.base import SpecialistAgent
from incident_triage.models import AgentFinding, EvidenceRef, IncidentBundle

CHANGE_WEIGHTS = {
    "schema": 0.95,
    "feature_flag": 0.9,
    "config": 0.85,
    "code": 0.75,
}


class DeployDiffInspectorAgent(SpecialistAgent):
    name = "deploy_diff_inspector"

    def analyze(self, bundle: IncidentBundle, context: dict[str, Any] | None = None) -> AgentFinding:
        del context
        lookback = bundle.onset_time - timedelta(hours=2)
        recent = [d for d in bundle.deploys if lookback <= d.timestamp <= bundle.onset_time + timedelta(minutes=5)]
        recent.sort(key=lambda d: d.timestamp, reverse=True)

        evidence: list[EvidenceRef] = []
        anomalies: list[str] = []
        scored: list[tuple[float, Any]] = []

        for deploy in recent:
            delta_min = abs((bundle.onset_time - deploy.timestamp).total_seconds()) / 60.0
            proximity = max(0.2, 1.0 - (delta_min / 120.0))
            weight = CHANGE_WEIGHTS.get(deploy.change_type, 0.6)
            score = proximity * weight
            scored.append((score, deploy))

            label = f"recent_{deploy.change_type}_change"
            anomalies.append(label)
            evidence.append(
                EvidenceRef(
                    evidence_id=deploy.deploy_id,
                    source="deploy",
                    excerpt=(
                        f"{deploy.service} {deploy.change_type} v{deploy.version}: "
                        f"{deploy.summary} | diff: {deploy.diff_excerpt[:160]}"
                    ),
                    timestamp=deploy.timestamp,
                    relevance=round(score, 3),
                )
            )

        scored.sort(key=lambda x: x[0], reverse=True)
        top = scored[0][1] if scored else None
        confidence = round(min(0.97, scored[0][0] if scored else 0.2), 3)

        signals: dict[str, Any] = {
            "recent_deploy_count": len(recent),
            "top_suspect": None,
            "change_types": [d.change_type for d in recent],
        }
        if top is not None:
            signals["top_suspect"] = {
                "deploy_id": top.deploy_id,
                "service": top.service,
                "change_type": top.change_type,
                "version": top.version,
                "summary": top.summary,
                "minutes_before_onset": round((bundle.onset_time - top.timestamp).total_seconds() / 60.0, 2),
            }

        summary = (
            f"Suspect deploy {top.deploy_id} ({top.change_type}) on {top.service} "
            f"{signals['top_suspect']['minutes_before_onset']}m before onset."
            if top
            else "No deploys found within 2h lookback of incident onset."
        )

        return AgentFinding(
            agent=self.name,
            summary=summary,
            confidence=confidence,
            evidence_refs=evidence[:10],
            signals=signals,
            anomalies=anomalies or ["no_recent_deploy"],
        )
