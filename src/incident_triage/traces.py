"""OpenTelemetry-style structured JSON trace span store and replay."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from incident_triage.models import (
    OrchestratorState,
    PolicyDecision,
    SpanStatus,
    ToolCall,
    TraceSpan,
)


def new_trace_id() -> str:
    return uuid.uuid4().hex


def new_span_id() -> str:
    return uuid.uuid4().hex[:16]


class TraceStore:
    """In-memory span collector with deterministic JSON export/replay."""

    def __init__(self, trace_id: str | None = None) -> None:
        self.trace_id = trace_id or new_trace_id()
        self.spans: list[TraceSpan] = []
        self._open: dict[str, datetime] = {}

    def start_span(
        self,
        *,
        agent: str,
        state: OrchestratorState,
        parent_span_id: str | None = None,
        input_summary: dict[str, Any] | None = None,
    ) -> TraceSpan:
        span = TraceSpan(
            trace_id=self.trace_id,
            span_id=new_span_id(),
            parent_span_id=parent_span_id,
            agent=agent,
            state=state,
            input_summary=input_summary or {},
            started_at=datetime.now(UTC),
            status=SpanStatus.OK,
        )
        self._open[span.span_id] = span.started_at
        self.spans.append(span)
        return span

    def end_span(
        self,
        span: TraceSpan,
        *,
        status: SpanStatus = SpanStatus.OK,
        output_summary: dict[str, Any] | None = None,
        evidence_refs: list[str] | None = None,
        tool_calls: list[ToolCall] | None = None,
        policy_decision: PolicyDecision | None = None,
        latency_ms: float | None = None,
    ) -> TraceSpan:
        ended = datetime.now(UTC)
        span.ended_at = ended
        started = self._open.pop(span.span_id, span.started_at or ended)
        if latency_ms is None and started is not None:
            latency_ms = max(0.0, (ended - started).total_seconds() * 1000.0)
        span.latency_ms = float(latency_ms or 0.0)
        span.status = status
        if output_summary is not None:
            span.output_summary = output_summary
        if evidence_refs is not None:
            span.evidence_refs = evidence_refs
        if tool_calls is not None:
            span.tool_calls = tool_calls
        if policy_decision is not None:
            span.policy_decision = policy_decision
        return span

    def to_json(self) -> list[dict[str, Any]]:
        return [span.model_dump(mode="json") for span in self.spans]

    def export(self, path: str | Path) -> Path:
        target = Path(path)
        target.write_text(json.dumps(self.to_json(), indent=2), encoding="utf-8")
        return target

    @staticmethod
    def load(path: str | Path) -> list[TraceSpan]:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return [TraceSpan.model_validate(item) for item in data]

    def replay(self) -> list[TraceSpan]:
        """Return spans in deterministic chronological order for step-through replay."""
        return sorted(
            self.spans,
            key=lambda s: (
                s.started_at or datetime.min.replace(tzinfo=UTC),
                s.span_id,
            ),
        )
