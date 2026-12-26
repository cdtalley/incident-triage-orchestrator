"""Trace store tests."""

from incident_triage.models import OrchestratorState, SpanStatus
from incident_triage.traces import TraceStore


def test_trace_export_roundtrip(tmp_path):
    store = TraceStore(trace_id="abc123")
    span = store.start_span(agent="log_analyzer", state=OrchestratorState.INGEST)
    store.end_span(span, status=SpanStatus.OK, latency_ms=3.5, evidence_refs=["e1"])
    path = tmp_path / "trace.json"
    store.export(path)
    loaded = TraceStore.load(path)
    assert len(loaded) == 1
    assert loaded[0].trace_id == "abc123"
    assert loaded[0].evidence_refs == ["e1"]
    assert loaded[0].latency_ms == 3.5


def test_replay_orders_spans():
    store = TraceStore()
    a = store.start_span(agent="a", state=OrchestratorState.INGEST)
    store.end_span(a, latency_ms=1)
    b = store.start_span(agent="b", state=OrchestratorState.CORRELATE, parent_span_id=a.span_id)
    store.end_span(b, latency_ms=2)
    replayed = store.replay()
    assert [s.agent for s in replayed] == ["a", "b"]
