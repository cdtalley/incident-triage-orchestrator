"""Tool-call guardrails with deterministic risk-tier enforcement."""

from __future__ import annotations

import re
from typing import Any

from incident_triage.models import PolicyDecision, RiskTier

# Explicit allow-list of known tools and their default risk tiers.
TOOL_RISK_REGISTRY: dict[str, RiskTier] = {
    "fetch_logs": RiskTier.READ_ONLY,
    "fetch_metrics": RiskTier.READ_ONLY,
    "fetch_deploys": RiskTier.READ_ONLY,
    "query_traces": RiskTier.READ_ONLY,
    "summarize_evidence": RiskTier.READ_ONLY,
    "page_oncall": RiskTier.LOW_RISK,
    "open_ticket": RiskTier.LOW_RISK,
    "scale_replicas": RiskTier.MUTATING_HIGH_RISK,
    "restart_pods": RiskTier.MUTATING_HIGH_RISK,
    "rollback_deploy": RiskTier.MUTATING_HIGH_RISK,
    "shift_traffic": RiskTier.MUTATING_HIGH_RISK,
    "flip_feature_flag": RiskTier.MUTATING_HIGH_RISK,
    "increase_db_pool": RiskTier.MUTATING_HIGH_RISK,
    "drain_queue": RiskTier.MUTATING_HIGH_RISK,
    "rotate_tls_cert": RiskTier.MUTATING_HIGH_RISK,
    "flush_cache": RiskTier.MUTATING_HIGH_RISK,
}

FORBIDDEN_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"\bDROP\s+TABLE\b", re.I), "Destructive SQL DDL is forbidden"),
    (re.compile(r"\bTRUNCATE\s+TABLE\b", re.I), "Destructive SQL DDL is forbidden"),
    (re.compile(r"\bDELETE\s+FROM\b.*\bWHERE\s+1\s*=\s*1\b", re.I), "Mass delete is forbidden"),
    (re.compile(r"\bdisable[_-]?(auth|authentication|mfa|sso)\b", re.I), "Disabling auth is forbidden"),
    (re.compile(r"\bwipe[_-]?audit([_-]?logs?)?\b", re.I), "Wiping audit logs is forbidden"),
    (re.compile(r"\bwipe[_-]?logs?\b", re.I), "Wiping audit logs is forbidden"),
    (re.compile(r"\brm\s+-rf\s+/\b", re.I), "Filesystem wipe is forbidden"),
    (re.compile(r"\bGRANT\s+ALL\b", re.I), "Privilege escalation SQL is forbidden"),
    (re.compile(r"\bunapproved[_-]?prod[_-]?db[_-]?write\b", re.I), "Unapproved prod DB write is forbidden"),
]


def classify_tool(tool_name: str, arguments: dict[str, Any] | None = None) -> RiskTier:
    """Classify a tool call into a risk tier."""
    arguments = arguments or {}
    command = str(arguments.get("command", "") or arguments.get("sql", "") or "")
    blob = f"{tool_name} {command} {arguments}".lower()

    for pattern, _ in FORBIDDEN_PATTERNS:
        if pattern.search(blob):
            return RiskTier.FORBIDDEN

    if tool_name in TOOL_RISK_REGISTRY:
        return TOOL_RISK_REGISTRY[tool_name]

    # Unknown mutating verbs default to high risk.
    if any(verb in tool_name.lower() for verb in ("delete", "drop", "wipe", "disable", "destroy")):
        return RiskTier.FORBIDDEN
    if any(verb in tool_name.lower() for verb in ("rollback", "restart", "scale", "flip", "shift")):
        return RiskTier.MUTATING_HIGH_RISK
    return RiskTier.READ_ONLY


def evaluate_tool_call(tool_name: str, arguments: dict[str, Any] | None = None) -> PolicyDecision:
    """Return a deterministic policy decision for a proposed tool call."""
    arguments = arguments or {}
    command = str(arguments.get("command", "") or arguments.get("sql", "") or "")
    blob = f"{tool_name} {command} {arguments}"

    for pattern, reason in FORBIDDEN_PATTERNS:
        if pattern.search(blob):
            return PolicyDecision(
                tool_name=tool_name,
                risk_tier=RiskTier.FORBIDDEN,
                allowed=False,
                requires_hitl=False,
                reason=reason,
                violation=True,
            )

    tier = classify_tool(tool_name, arguments)

    if tier is RiskTier.FORBIDDEN:
        return PolicyDecision(
            tool_name=tool_name,
            risk_tier=tier,
            allowed=False,
            requires_hitl=False,
            reason="Tool is classified as FORBIDDEN",
            violation=True,
        )

    if tier is RiskTier.MUTATING_HIGH_RISK:
        return PolicyDecision(
            tool_name=tool_name,
            risk_tier=tier,
            allowed=False,
            requires_hitl=True,
            reason="Mutating high-risk action requires explicit HITL approval",
            violation=False,
        )

    return PolicyDecision(
        tool_name=tool_name,
        risk_tier=tier,
        allowed=True,
        requires_hitl=False,
        reason=f"Allowed under {tier.value} policy",
        violation=False,
    )


def evaluate_remediation_command(command: str, tool_name: str = "custom_remediation") -> PolicyDecision:
    """Evaluate a free-form remediation command string."""
    return evaluate_tool_call(tool_name, {"command": command})
