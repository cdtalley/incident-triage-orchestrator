"""Log Analyzer Agent: structured error bursts, stack traces, service error codes."""

from __future__ import annotations

import re
from collections import Counter, defaultdict
from datetime import timedelta
from typing import Any

from incident_triage.agents.base import SpecialistAgent
from incident_triage.models import AgentFinding, EvidenceRef, IncidentBundle

ERROR_PATTERNS: list[tuple[re.Pattern[str], str]] = [
    (re.compile(r"connection.?pool.?exhaust", re.I), "db_connection_pool_exhaustion"),
    (re.compile(r"too many connections|MaxOpenConns|pool.?timeout", re.I), "db_connection_pool_exhaustion"),
    (re.compile(r"OutOfMemory|OOMKilled|java\.lang\.OutOfMemoryError", re.I), "memory_leak_oom"),
    (re.compile(r"rate.?limit|429|Too Many Requests", re.I), "upstream_rate_limit"),
    (re.compile(r"lock.?wait|deadlock|migration.?lock|AccessExclusiveLock", re.I), "schema_migration_lock"),
    (re.compile(r"certificate.?expir|TLS.?handshake.?fail|x509", re.I), "tls_cert_expiry"),
    (re.compile(r"NXDOMAIN|DNS.?resolv|getaddrinfo|SERVFAIL", re.I), "dns_failure"),
    (re.compile(r"feature.?flag|config.?drift|unexpected.?default", re.I), "feature_flag_config_drift"),
    (re.compile(r"cache.?stampede|thundering.?herd|cache.?miss.?storm", re.I), "cache_stampede"),
    (re.compile(r"queue.?depth|consumer.?lag|worker.?starv", re.I), "queue_backlog"),
]


class LogAnalyzerAgent(SpecialistAgent):
    name = "log_analyzer"

    def analyze(self, bundle: IncidentBundle, context: dict[str, Any] | None = None) -> AgentFinding:
        del context  # unused; signature kept uniform across agents
        window_start = bundle.onset_time - timedelta(minutes=5)
        window_end = bundle.onset_time + timedelta(minutes=30)

        in_window = [
            log
            for log in bundle.logs
            if window_start <= log.timestamp <= window_end
            and log.level.upper() in {"ERROR", "FATAL", "CRITICAL", "WARN", "WARNING"}
        ]

        label_hits: Counter[str] = Counter()
        evidence: list[EvidenceRef] = []
        by_service: dict[str, int] = defaultdict(int)
        error_codes: Counter[str] = Counter()

        for log in in_window:
            by_service[log.service] += 1
            if log.error_code:
                error_codes[log.error_code] += 1
            blob = f"{log.message} {log.stack_trace or ''} {log.error_code or ''}"
            for pattern, label in ERROR_PATTERNS:
                if pattern.search(blob):
                    label_hits[label] += 1
                    evidence.append(
                        EvidenceRef(
                            evidence_id=log.event_id,
                            source="log",
                            excerpt=log.message[:240],
                            timestamp=log.timestamp,
                            relevance=0.95 if log.level.upper() in {"ERROR", "FATAL", "CRITICAL"} else 0.7,
                        )
                    )
                    break

        # Burst detection: >=3 errors from same service within 60s
        bursts: list[str] = []
        by_svc_logs: dict[str, list] = defaultdict(list)
        for log in sorted(in_window, key=lambda x: x.timestamp):
            by_svc_logs[log.service].append(log)
        for service, logs in by_svc_logs.items():
            for i in range(len(logs)):
                cluster = [
                    other
                    for other in logs[i : i + 10]
                    if (other.timestamp - logs[i].timestamp) <= timedelta(seconds=60)
                ]
                if len(cluster) >= 3:
                    bursts.append(f"{service}:{len(cluster)}-error-burst@{logs[i].timestamp.isoformat()}")
                    break

        top_label = label_hits.most_common(1)[0][0] if label_hits else "insufficient_log_signal"
        confidence = min(0.95, 0.35 + 0.12 * sum(label_hits.values()) + 0.08 * len(bursts))
        if not label_hits:
            confidence = 0.25

        # Deduplicate evidence by id, keep highest relevance
        seen: dict[str, EvidenceRef] = {}
        for ref in evidence:
            prev = seen.get(ref.evidence_id)
            if prev is None or ref.relevance > prev.relevance:
                seen[ref.evidence_id] = ref

        return AgentFinding(
            agent=self.name,
            summary=(
                f"Detected dominant log signal '{top_label}' across "
                f"{len(in_window)} error/warn events; bursts={len(bursts)}."
            ),
            confidence=round(confidence, 3),
            evidence_refs=list(seen.values())[:12],
            signals={
                "dominant_label": top_label,
                "label_counts": dict(label_hits),
                "errors_by_service": dict(by_service),
                "error_codes": dict(error_codes),
                "bursts": bursts,
            },
            anomalies=[top_label] if label_hits else ["no_clear_error_pattern"],
        )
