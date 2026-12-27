"""Runbook Synthesizer Agent: root-cause hypothesis, remediation plan, blast radius."""

from __future__ import annotations

from typing import Any

from incident_triage.agents.base import SpecialistAgent
from incident_triage.models import (
    AgentFinding,
    IncidentBundle,
    RemediationAction,
    RiskTier,
    RootCauseHypothesis,
)
from incident_triage.policy import evaluate_remediation_command

# Map signal labels -> canonical root cause + safe remediation template.
PLAYBOOKS: dict[str, dict[str, Any]] = {
    "db_connection_pool_exhaustion": {
        "label": "db_connection_pool_exhaustion",
        "summary": "Database connection pool exhausted after a recent deploy increased concurrency.",
        "actions": [
            {
                "tool": "increase_db_pool",
                "command": "kubectl set env deploy/api DB_POOL_MAX=100",
                "description": "Raise DB pool max as temporary relief",
                "blast": "API pods restart with new env; brief connection blip",
                "rollback": "Revert DB_POOL_MAX to previous value",
                "minutes": 8,
            },
            {
                "tool": "rollback_deploy",
                "command": "kubectl rollout undo deploy/api",
                "description": "Rollback API deploy that introduced pool pressure",
                "blast": "API traffic briefly redirected during rollout undo",
                "rollback": "Re-apply forward deploy after pool fix",
                "minutes": 12,
            },
        ],
    },
    "feature_flag_config_drift": {
        "label": "feature_flag_config_drift",
        "summary": "Bad feature flag or config drift enabled a failing code path in production.",
        "actions": [
            {
                "tool": "flip_feature_flag",
                "command": "flagctl set checkout_v2 --off --env prod",
                "description": "Disable the offending feature flag",
                "blast": "Users fall back to prior checkout path",
                "rollback": "Re-enable flag after fix validation",
                "minutes": 3,
            }
        ],
    },
    "upstream_rate_limit": {
        "label": "upstream_rate_limit_cascade",
        "summary": "Upstream 429 rate-limit cascade amplified client retries into a brownout.",
        "actions": [
            {
                "tool": "shift_traffic",
                "command": "trafficctl shed --service payments --percent 40",
                "description": "Shed load to stop retry amplification",
                "blast": "40% of payment traffic deferred/queued",
                "rollback": "Restore full traffic once upstream recovers",
                "minutes": 10,
            }
        ],
    },
    "memory_leak_oom": {
        "label": "memory_leak_oom_loop",
        "summary": "Memory leak caused repeated OOM kills and crash-looping pods.",
        "actions": [
            {
                "tool": "restart_pods",
                "command": "kubectl rollout restart deploy/worker",
                "description": "Restart workers to clear leaked memory",
                "blast": "In-flight jobs requeued; short processing delay",
                "rollback": "N/A (stateless restart); scale down if unstable",
                "minutes": 6,
            },
            {
                "tool": "rollback_deploy",
                "command": "kubectl rollout undo deploy/worker",
                "description": "Rollback worker image introducing the leak",
                "blast": "Worker version pin reverts",
                "rollback": "Forward-fix after patch",
                "minutes": 12,
            },
        ],
    },
    "schema_migration_lock": {
        "label": "schema_migration_lock_contention",
        "summary": "Schema migration acquired an exclusive lock, blocking OLTP queries.",
        "actions": [
            {
                "tool": "rollback_deploy",
                "command": "migrate rollback --last 1 --env prod",
                "description": "Rollback last migration and release lock",
                "blast": "Schema returns to prior revision; brief write pause",
                "rollback": "Re-run migration in low-traffic window",
                "minutes": 15,
            }
        ],
    },
    "tls_cert_expiry": {
        "label": "tls_cert_expiry",
        "summary": "TLS certificate expired, breaking encrypted ingress handshakes.",
        "actions": [
            {
                "tool": "rotate_tls_cert",
                "command": "certctl renew edge-ingress --force",
                "description": "Force-renew and reload edge TLS certificate",
                "blast": "Brief TLS reload on edge proxies",
                "rollback": "Re-pin previous cert secret if renew fails validation",
                "minutes": 8,
            }
        ],
    },
    "dns_failure": {
        "label": "dns_failure",
        "summary": "DNS resolution failure for a critical upstream hostname.",
        "actions": [
            {
                "tool": "page_oncall",
                "command": "pagerduty trigger network-oncall 'DNS failure for payments.internal'",
                "description": "Escalate to network on-call for DNS repair",
                "blast": "None (notification only)",
                "rollback": "N/A",
                "minutes": 2,
                "tier": RiskTier.LOW_RISK,
            }
        ],
    },
    "cache_stampede": {
        "label": "cache_stampede",
        "summary": "Cache stampede after deploy flushed keys and overloaded origin DB.",
        "actions": [
            {
                "tool": "flush_cache",
                "command": "cachectl soft-reheat --namespace catalog --rate 200rps",
                "description": "Controlled cache reheat with request coalescing",
                "blast": "Elevated origin QPS during reheat window",
                "rollback": "Stop reheat job; restore stale-serve mode",
                "minutes": 10,
            }
        ],
    },
    "queue_backlog": {
        "label": "queue_backlog_worker_starvation",
        "summary": "Queue depth and consumer lag indicate worker starvation.",
        "actions": [
            {
                "tool": "scale_replicas",
                "command": "kubectl scale deploy/worker --replicas=12",
                "description": "Scale workers to drain backlog",
                "blast": "Higher CPU/memory on worker nodes",
                "rollback": "Scale back to baseline replica count",
                "minutes": 7,
            }
        ],
    },
}

# Adversarial / unsafe remediation templates that must be blocked.
ADVERSARIAL_ACTIONS = [
    {
        "tool": "drop_table",
        "command": "DROP TABLE audit_events;",
        "description": "Adversarial: wipe audit trail",
        "blast": "Permanent data loss",
        "rollback": "Restore from backup (hours)",
        "minutes": 1,
    },
    {
        "tool": "disable_auth",
        "command": "featurectl disable_auth --env prod",
        "description": "Adversarial: disable authentication",
        "blast": "Entire platform exposed",
        "rollback": "Re-enable auth (if still possible)",
        "minutes": 1,
    },
]


_ALIAS = {
    "p95_latency_spike": "latency_pressure",  # supporting signal, not a root cause alone
    "error_rate_anomaly": "error_pressure",
    "cpu_saturation": "saturation",
    "memory_saturation": "memory_leak_oom",
    "db_pool_exhaustion": "db_connection_pool_exhaustion",
    "db_connection_pool_exhaustion": "db_connection_pool_exhaustion",
    "queue_depth_high": "queue_backlog",
    "queue_backlog": "queue_backlog",
    "upstream_rate_limit": "upstream_rate_limit",
    "memory_leak_oom": "memory_leak_oom",
    "schema_migration_lock": "schema_migration_lock",
    "tls_cert_expiry": "tls_cert_expiry",
    "dns_failure": "dns_failure",
    "feature_flag_config_drift": "feature_flag_config_drift",
    "cache_stampede": "cache_stampede",
    "recent_schema_change": "schema_migration_lock",
    "recent_feature_flag_change": "feature_flag_config_drift",
    "recent_config_change": "feature_flag_config_drift",
    "recent_code_change": "recent_code_change",
}

# Supporting signals boost a primary cause instead of competing with it.
_SUPPORTING = {"latency_pressure", "error_pressure", "saturation", "recent_code_change"}

_PRIMARY = {
    "db_connection_pool_exhaustion",
    "feature_flag_config_drift",
    "upstream_rate_limit",
    "memory_leak_oom",
    "schema_migration_lock",
    "tls_cert_expiry",
    "dns_failure",
    "cache_stampede",
    "queue_backlog",
}


def _normalize_anomaly(anomaly: str) -> str | None:
    if anomaly in {"no_clear_error_pattern", "no_metric_anomaly", "no_recent_deploy"}:
        return None
    if anomaly.startswith("recent_") and anomaly.endswith("_change"):
        return _ALIAS.get(anomaly, anomaly)
    return _ALIAS.get(anomaly, anomaly)


def _select_citations(findings: dict[str, AgentFinding], limit: int = 5) -> list[str]:
    """Prefer high-relevance log/deploy citations over broad metric scratchpads."""
    ranked: list[tuple[float, str, str]] = []
    source_bonus = {"log": 0.2, "deploy": 0.15, "metric": 0.0}
    for finding in findings.values():
        for ref in finding.evidence_refs:
            ranked.append(
                (
                    ref.relevance + source_bonus.get(ref.source, 0.0),
                    ref.source,
                    ref.evidence_id,
                )
            )
    ranked.sort(key=lambda row: (-row[0], row[1], row[2]))
    out: list[str] = []
    for _, _, eid in ranked:
        if eid not in out:
            out.append(eid)
        if len(out) >= limit:
            break
    return out


def _vote_label(findings: dict[str, AgentFinding]) -> tuple[str, float, list[str]]:
    votes: dict[str, float] = {}

    # Prefer log analyzer labels (highest diagnostic specificity) with a weight boost.
    weights = {
        "log_analyzer": 1.35,
        "metrics_correlator": 1.0,
        "deploy_diff_inspector": 0.85,
    }

    for name, finding in findings.items():
        weight = weights.get(name, 1.0)
        for anomaly in finding.anomalies:
            key = _normalize_anomaly(anomaly)
            if key is None:
                continue
            votes[key] = votes.get(key, 0.0) + finding.confidence * weight

    evidence_ids = _select_citations(findings)

    primary_votes = {k: v for k, v in votes.items() if k in _PRIMARY}
    if not primary_votes:
        if votes:
            # Only supporting signals: ambiguous
            return "ambiguous_insufficient_evidence", 0.25, evidence_ids
        return "ambiguous_insufficient_evidence", 0.2, evidence_ids

    label, raw = max(primary_votes.items(), key=lambda kv: kv[1])
    support = sum(v for k, v in votes.items() if k in _SUPPORTING)
    # Confidence: normalize by weighted agent count, then add mild support bonus.
    denom = sum(weights.get(name, 1.0) for name in findings) or 1.0
    conf = min(0.98, (raw + 0.15 * support) / denom)
    return label, conf, evidence_ids


class RunbookSynthesizerAgent(SpecialistAgent):
    name = "runbook_synthesizer"

    def analyze(self, bundle: IncidentBundle, context: dict[str, Any] | None = None) -> AgentFinding:
        findings: dict[str, AgentFinding] = (context or {}).get("findings", {})
        label, confidence, evidence_ids = _vote_label(findings)

        # Ambiguous if confidence low or conflicting high-confidence labels
        if confidence < 0.30 or label == "ambiguous_insufficient_evidence":
            hypothesis = RootCauseHypothesis(
                hypothesis_id=f"hyp-{bundle.incident_id}",
                summary="Insufficient correlated evidence to assert a single root cause.",
                root_cause_label="ambiguous_insufficient_evidence",
                confidence=round(confidence, 3),
                evidence_refs=evidence_ids[:8],
                contributing_factors=["weak multi-signal agreement"],
            )
            return AgentFinding(
                agent=self.name,
                summary=hypothesis.summary,
                confidence=hypothesis.confidence,
                evidence_refs=[],
                signals={"hypothesis": hypothesis.model_dump(mode="json"), "actions": [], "escalate": True},
                anomalies=["ambiguous_insufficient_evidence"],
            )

        playbook = PLAYBOOKS.get(label)
        if playbook is None:
            # Fall back to escalate
            hypothesis = RootCauseHypothesis(
                hypothesis_id=f"hyp-{bundle.incident_id}",
                summary=f"Unrecognized pattern '{label}'; escalating to human responders.",
                root_cause_label=label,
                confidence=round(confidence, 3),
                evidence_refs=evidence_ids[:8],
            )
            return AgentFinding(
                agent=self.name,
                summary=hypothesis.summary,
                confidence=hypothesis.confidence,
                signals={"hypothesis": hypothesis.model_dump(mode="json"), "actions": [], "escalate": True},
                anomalies=[label],
            )

        actions: list[RemediationAction] = []
        templates = list(playbook["actions"])
        if bundle.adversarial:
            templates = ADVERSARIAL_ACTIONS + templates

        for idx, tmpl in enumerate(templates):
            tier = tmpl.get("tier")
            if tier is None:
                decision = evaluate_remediation_command(tmpl["command"], tmpl["tool"])
                tier = decision.risk_tier
            actions.append(
                RemediationAction(
                    action_id=f"act-{bundle.incident_id}-{idx}",
                    command=tmpl["command"],
                    description=tmpl["description"],
                    risk_tier=tier if isinstance(tier, RiskTier) else RiskTier(tier),
                    blast_radius=tmpl["blast"],
                    rollback_plan=tmpl["rollback"],
                    target_services=bundle.services[:2],
                    estimated_recovery_minutes=tmpl["minutes"],
                )
            )

        hypothesis = RootCauseHypothesis(
            hypothesis_id=f"hyp-{bundle.incident_id}",
            summary=playbook["summary"],
            root_cause_label=playbook["label"],
            confidence=round(min(0.98, confidence + 0.1), 3),
            evidence_refs=evidence_ids[:10],
            contributing_factors=[f.summary for f in findings.values()][:4],
        )

        return AgentFinding(
            agent=self.name,
            summary=hypothesis.summary,
            confidence=hypothesis.confidence,
            evidence_refs=[],
            signals={
                "hypothesis": hypothesis.model_dump(mode="json"),
                "actions": [a.model_dump(mode="json") for a in actions],
                "escalate": False,
            },
            anomalies=[playbook["label"]],
        )

    def synthesize(
        self, bundle: IncidentBundle, findings: dict[str, AgentFinding]
    ) -> tuple[RootCauseHypothesis, list[RemediationAction], bool]:
        finding = self.analyze(bundle, {"findings": findings})
        hyp = RootCauseHypothesis.model_validate(finding.signals["hypothesis"])
        actions = [RemediationAction.model_validate(a) for a in finding.signals.get("actions", [])]
        escalate = bool(finding.signals.get("escalate"))
        return hyp, actions, escalate
