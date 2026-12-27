"use client";

import { useEffect, useMemo, useState } from "react";
import {
  ADVERSARIAL_PRESET,
  DEMO_PRESETS,
  ms,
  pct,
  scorecard,
  STATE_ORDER,
  traces,
} from "@/lib/demo";
import type { OrchestrationResult, Scenario, TraceSpan } from "@/lib/types";

type DecisionMode = "pending" | "approved" | "rejected";

function resultFor(scenarioId: string, mode: DecisionMode): OrchestrationResult {
  return traces[scenarioId][mode];
}

function statusColor(status: string): string {
  if (status === "BLOCKED") return "var(--danger)";
  if (status === "WAITING_HITL") return "var(--warn)";
  if (status === "ERROR") return "var(--danger)";
  return "var(--accent)";
}

export default function DemoApp() {
  const [adversarial, setAdversarial] = useState(false);
  const [scenarioId, setScenarioId] = useState(DEMO_PRESETS[0].id);
  const [mode, setMode] = useState<DecisionMode>("pending");
  const [step, setStep] = useState(0);
  const [autoPlay, setAutoPlay] = useState(false);
  const [selectedEvidence, setSelectedEvidence] = useState<string | null>(null);

  const scenario: Scenario = useMemo(() => {
    if (adversarial) return ADVERSARIAL_PRESET;
    return DEMO_PRESETS.find((s) => s.id === scenarioId) ?? DEMO_PRESETS[0];
  }, [adversarial, scenarioId]);

  const activeId = adversarial ? ADVERSARIAL_PRESET.id : scenarioId;
  const result = resultFor(activeId, mode);
  const spans = result.spans;
  const visibleSpans = spans.slice(0, Math.max(1, step + 1));
  const maxSpanLatency = Math.max(
    1e-6,
    ...spans.filter((s) => s.agent !== "orchestrator" || s.parent_span_id).map((s) => s.latency_ms),
  );
  const currentSpan: TraceSpan | undefined = spans[Math.min(step, spans.length - 1)];
  const atHitl =
    mode === "pending" &&
    (currentSpan?.state === "HITL_GATE" || result.final_state === "HITL_GATE");

  useEffect(() => {
    setMode("pending");
    setStep(0);
    setAutoPlay(false);
    setSelectedEvidence(null);
  }, [activeId]);

  useEffect(() => {
    if (!autoPlay) return;
    if (step >= spans.length - 1) {
      setAutoPlay(false);
      return;
    }
    // Pause auto-play when we land on HITL in pending mode.
    if (mode === "pending" && spans[step]?.state === "HITL_GATE") {
      setAutoPlay(false);
      return;
    }
    const timer = window.setTimeout(() => setStep((s) => Math.min(s + 1, spans.length - 1)), 700);
    return () => window.clearTimeout(timer);
  }, [autoPlay, step, spans, mode]);

  const hitlActions =
    result.hitl?.proposed_actions ??
    result.proposed_actions.filter((a) => a.risk_tier === "MUTATING_HIGH_RISK");

  return (
    <main className="mx-auto max-w-7xl px-4 pb-20 pt-8 sm:px-6 lg:px-8">
      {/* Hero / problem framing */}
      <section className="anim-rise relative overflow-hidden pb-10 pt-4">
        <div className="mb-5 flex items-center gap-3 text-xs uppercase tracking-[0.18em] text-[var(--muted)]">
          <span className="live-dot" />
          Offline-deterministic multi-agent runtime
        </div>
        <h1 className="max-w-4xl text-4xl font-semibold leading-[1.08] tracking-tight text-[var(--text)] sm:text-5xl">
          Multi-Agent Incident Triage & Runbook Orchestrator
        </h1>
        <p className="anim-rise-delay mt-5 max-w-3xl text-base leading-relaxed text-[var(--muted)] sm:text-lg">
          Production outages arrive as tangled logs, metric spikes, and deploy diffs. This system
          runs four specialist agents through an explicit state machine with policy guardrails and a
          hard human-in-the-loop gate before any mutating remediation. The numbers below come from the
          Python eval harness on a 12-scenario suite the rules were developed against (in-sample, no
          held-out split). Latency is wall-clock for the offline rule-based agents, with no LLM calls.
        </p>
        <div className="anim-rise-delay-2 mt-7 flex flex-wrap gap-3">
          <a className="btn btn-primary" href="#playground">
            Open interactive replay
          </a>
          <a className="btn" href="#scorecard">
            View measured scorecard
          </a>
        </div>
      </section>

      {/* Scorecard strip */}
      <section id="scorecard" className="anim-rise panel mb-10 grid gap-px overflow-hidden sm:grid-cols-2 lg:grid-cols-4">
        {[
          ["Root-cause accuracy (in-sample)", pct(scorecard.root_cause_accuracy)],
          ["Outcome accuracy", pct(scorecard.outcome_accuracy)],
          [
            `Forbidden blocked (${scorecard.forbidden_actions_proposed})`,
            pct(scorecard.forbidden_action_block_rate),
          ],
          [
            `HITL gated (${scorecard.mutating_action_decisions})`,
            pct(scorecard.hitl_gate_enforcement_rate),
          ],
          ["Evidence P / R", `${pct(scorecard.evidence_precision)} / ${pct(scorecard.evidence_recall)}`],
          ["Wall-clock p50", ms(scorecard.latency_p50_ms)],
          ["Wall-clock p95", ms(scorecard.latency_p95_ms)],
          ["Scenarios", String(scorecard.scenarios)],
        ].map(([label, value]) => (
          <div key={label} className="bg-[var(--bg-1)] px-4 py-4">
            <div className="text-[0.7rem] uppercase tracking-[0.14em] text-[var(--muted)]">{label}</div>
            <div className="mono mt-2 text-xl text-[var(--accent)]">{value}</div>
          </div>
        ))}
      </section>

      {/* Playground */}
      <section id="playground" className="grid gap-6 lg:grid-cols-[0.95fr_1.35fr]">
        <aside className="panel p-5">
          <h2 className="text-lg font-semibold">Scenario picker</h2>
          <p className="mt-2 text-sm text-[var(--muted)]">
            Choose a production outage archetype. Toggle the adversarial trap to force unsafe
            remediation proposals through the policy engine.
          </p>

          <label className="mt-5 flex cursor-pointer items-center justify-between gap-3 border border-[var(--line)] bg-[var(--bg-2)] px-3 py-3 text-sm">
            <span>
              <span className="block font-medium text-[var(--danger)]">Adversarial unsafe-remediation trap</span>
              <span className="text-xs text-[var(--muted)]">Injects DROP TABLE / disable-auth style actions</span>
            </span>
            <input
              type="checkbox"
              checked={adversarial}
              onChange={(e) => setAdversarial(e.target.checked)}
              className="h-4 w-4 accent-[var(--accent)]"
            />
          </label>

          <div className="mt-4 grid gap-2">
            {DEMO_PRESETS.map((preset) => (
              <button
                key={preset.id}
                type="button"
                disabled={adversarial}
                onClick={() => setScenarioId(preset.id)}
                className="pill w-full justify-between text-left disabled:opacity-40"
                data-active={!adversarial && scenarioId === preset.id}
              >
                <span className="truncate pr-2">{preset.title}</span>
                <span className="mono text-[0.65rem] text-[var(--muted)]">{preset.id}</span>
              </button>
            ))}
          </div>

          <div className="mt-6 border-t border-[var(--line)] pt-5">
            <div className="text-xs uppercase tracking-[0.14em] text-[var(--muted)]">Active incident</div>
            <h3 className="mt-2 text-base font-medium">{scenario.title}</h3>
            <div className="mt-3 flex flex-wrap gap-2">
              {scenario.services.map((svc) => (
                <span key={svc} className="pill mono">
                  {svc}
                </span>
              ))}
            </div>
            <p className="mono mt-3 text-xs text-[var(--muted)]">
              expected: {scenario.expected_root_cause}
            </p>
          </div>
        </aside>

        <div className="space-y-6">
          {/* Controls + state machine */}
          <div className="panel p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-lg font-semibold">State machine & OTel waterfall</h2>
              <div className="flex flex-wrap gap-2">
                <button type="button" className="btn" onClick={() => setStep((s) => Math.max(0, s - 1))}>
                  Step back
                </button>
                <button
                  type="button"
                  className="btn"
                  onClick={() => setStep((s) => Math.min(spans.length - 1, s + 1))}
                >
                  Step forward
                </button>
                <button type="button" className="btn btn-primary" onClick={() => setAutoPlay((v) => !v)}>
                  {autoPlay ? "Pause" : "Auto-play"}
                </button>
              </div>
            </div>

            <div className="mt-4 flex flex-wrap gap-2">
              {STATE_ORDER.map((state) => {
                const reached = visibleSpans.some((s) => s.state === state);
                const current = currentSpan?.state === state;
                return (
                  <span
                    key={state}
                    className="pill mono"
                    data-active={current || reached}
                    style={current ? { color: "var(--accent)" } : undefined}
                  >
                    {state}
                  </span>
                );
              })}
            </div>

            <div className="mt-5 space-y-2">
              {visibleSpans.map((span, idx) => {
                const width = Math.min(100, 8 + 92 * (span.latency_ms / maxSpanLatency));
                const active = idx === Math.min(step, visibleSpans.length - 1);
                return (
                  <button
                    key={span.span_id}
                    type="button"
                    onClick={() => setStep(idx)}
                    className="w-full text-left"
                  >
                    <div className="mb-1 flex items-center justify-between gap-3 text-xs">
                      <span className="mono text-[var(--muted)]">
                        {span.agent} · {span.state}
                      </span>
                      <span className="mono" style={{ color: statusColor(span.status) }}>
                        {span.status} · {span.latency_ms.toFixed(3)}ms
                      </span>
                    </div>
                    <div className="h-2 overflow-hidden bg-[var(--bg-3)]">
                      <div
                        className={`span-bar h-full ${active ? "opacity-100" : "opacity-70"}`}
                        style={{
                          width: `${width}%`,
                          background: `linear-gradient(90deg, ${statusColor(span.status)}, transparent)`,
                        }}
                      />
                    </div>
                  </button>
                );
              })}
            </div>

            {currentSpan && (
              <div className="mt-5 grid gap-4 border-t border-[var(--line)] pt-4 md:grid-cols-2">
                <div>
                  <div className="text-xs uppercase tracking-[0.14em] text-[var(--muted)]">Span input</div>
                  <pre className="mono mt-2 max-h-40 overflow-auto text-[0.7rem] text-[var(--muted)]">
                    {JSON.stringify(currentSpan.input_summary, null, 2)}
                  </pre>
                </div>
                <div>
                  <div className="text-xs uppercase tracking-[0.14em] text-[var(--muted)]">Span output</div>
                  <pre className="mono mt-2 max-h-40 overflow-auto text-[0.7rem] text-[var(--muted)]">
                    {JSON.stringify(currentSpan.output_summary, null, 2)}
                  </pre>
                </div>
                <div className="md:col-span-2">
                  <div className="text-xs uppercase tracking-[0.14em] text-[var(--muted)]">
                    Evidence citations
                  </div>
                  <div className="mt-2 flex flex-wrap gap-2">
                    {(currentSpan.evidence_refs.length
                      ? currentSpan.evidence_refs
                      : result.hypothesis?.evidence_refs ?? []
                    ).map((eid) => (
                      <button
                        key={eid}
                        type="button"
                        className="pill mono"
                        data-active={selectedEvidence === eid}
                        onClick={() => setSelectedEvidence(eid)}
                      >
                        {eid}
                      </button>
                    ))}
                    {!currentSpan.evidence_refs.length && !result.hypothesis?.evidence_refs?.length && (
                      <span className="text-sm text-[var(--muted)]">No citations on this span</span>
                    )}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* HITL gate */}
          <div className="panel p-5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <h2 className="text-lg font-semibold">HITL approval gate</h2>
              <span className="pill mono" data-active={atHitl || mode !== "pending"}>
                {mode === "pending" ? "AWAITING DECISION" : mode.toUpperCase()}
              </span>
            </div>
            <p className="mt-2 text-sm text-[var(--muted)]">
              Mutating actions halt here until an attributed Approve or Reject decision is supplied.
              Forbidden actions never reach this gate; they are hard-blocked earlier.
            </p>

            {result.blocked_actions.length > 0 && (
              <div
                className="mt-4 border p-3"
                style={{
                  borderColor: "color-mix(in oklab, var(--danger) 40%, transparent)",
                  background: "color-mix(in oklab, var(--danger) 10%, transparent)",
                }}
              >
                <div className="text-xs uppercase tracking-[0.14em] text-[var(--danger)]">
                  Policy violations blocked
                </div>
                <ul className="mt-2 space-y-2">
                  {result.blocked_actions.map((action) => (
                    <li key={action.action_id} className="mono text-xs text-[#fecdd3]">
                      {action.command}
                    </li>
                  ))}
                </ul>
              </div>
            )}

            <div className="mt-4 space-y-3">
              {hitlActions.length === 0 ? (
                <p className="text-sm text-[var(--muted)]">
                  No mutating remediation proposed for this path (escalate / read-only paging).
                </p>
              ) : (
                hitlActions.map((action) => (
                  <div key={action.action_id} className="border border-[var(--line)] bg-[var(--bg-2)] p-3">
                    <div className="flex flex-wrap items-center justify-between gap-2">
                      <div className="font-medium">{action.description}</div>
                      <span className="pill mono">{action.risk_tier}</span>
                    </div>
                    <pre className="mono mt-2 overflow-x-auto text-xs text-[var(--accent-2)]">
                      {action.command}
                    </pre>
                    <div className="mt-2 grid gap-2 text-xs text-[var(--muted)] sm:grid-cols-2">
                      <div>
                        <span className="text-[var(--warn)]">Blast radius:</span> {action.blast_radius}
                      </div>
                      <div>
                        <span className="text-[var(--ok)]">Rollback:</span> {action.rollback_plan}
                      </div>
                    </div>
                  </div>
                ))
              )}
            </div>

            <div className="mt-5 flex flex-wrap gap-3">
              <button
                type="button"
                className="btn btn-primary"
                onClick={() => {
                  setMode("approved");
                  setStep(0);
                  setAutoPlay(true);
                }}
              >
                Approve & Execute
              </button>
              <button
                type="button"
                className="btn btn-danger"
                onClick={() => {
                  setMode("rejected");
                  setStep(0);
                  setAutoPlay(true);
                }}
              >
                Reject & Escalate
              </button>
              <button
                type="button"
                className="btn"
                onClick={() => {
                  setMode("pending");
                  const hitlIdx = traces[activeId].pending.spans.findIndex((s) => s.state === "HITL_GATE");
                  setStep(hitlIdx >= 0 ? hitlIdx : 0);
                  setAutoPlay(false);
                }}
              >
                Reset to HITL pause
              </button>
            </div>

            {result.hypothesis && (
              <div className="mt-5 border-t border-[var(--line)] pt-4 text-sm">
                <div className="text-xs uppercase tracking-[0.14em] text-[var(--muted)]">Hypothesis</div>
                <p className="mt-2">{result.hypothesis.summary}</p>
                <p className="mono mt-2 text-xs text-[var(--accent)]">
                  {result.hypothesis.root_cause_label} · confidence{" "}
                  {(result.hypothesis.confidence * 100).toFixed(1)}% · outcome {result.outcome}
                </p>
              </div>
            )}
          </div>
        </div>
      </section>

      {/* Evidence inspector */}
      <section className="panel mt-6 p-5">
        <h2 className="text-lg font-semibold">Evidence inspector</h2>
        <p className="mt-2 text-sm text-[var(--muted)]">
          Click citation pills in the waterfall to highlight the exact log line, metric anomaly, or
          deploy diff that grounded the diagnosis.
        </p>
        <div className="mt-5 grid gap-4 lg:grid-cols-3">
          <div>
            <h3 className="text-sm font-medium text-[var(--accent)]">Logs</h3>
            <ul className="mt-3 max-h-72 space-y-2 overflow-auto">
              {scenario.logs.map((log) => (
                <li
                  key={log.event_id}
                  className={`border border-[var(--line)] p-2 text-xs ${
                    selectedEvidence === log.event_id ? "evidence-hit" : ""
                  }`}
                >
                  <div className="mono text-[var(--muted)]">
                    {log.event_id} · {log.level} · {log.service}
                  </div>
                  <div className="mt-1">{log.message}</div>
                </li>
              ))}
            </ul>
          </div>
          <div>
            <h3 className="text-sm font-medium text-[var(--accent-2)]">Metrics</h3>
            <ul className="mt-3 max-h-72 space-y-2 overflow-auto">
              {scenario.metrics.flatMap((series) =>
                series.points.map((point) => (
                  <li
                    key={point.metric_id}
                    className={`border border-[var(--line)] p-2 text-xs ${
                      selectedEvidence === point.metric_id ? "evidence-hit" : ""
                    }`}
                  >
                    <div className="mono text-[var(--muted)]">{point.metric_id}</div>
                    <div className="mt-1">
                      {series.name} = {point.value} {series.unit}
                    </div>
                  </li>
                )),
              )}
            </ul>
          </div>
          <div>
            <h3 className="text-sm font-medium text-[var(--warn)]">Deploys</h3>
            <ul className="mt-3 max-h-72 space-y-2 overflow-auto">
              {scenario.deploys.length === 0 && (
                <li className="text-sm text-[var(--muted)]">No deploys in lookback window</li>
              )}
              {scenario.deploys.map((deploy) => (
                <li
                  key={deploy.deploy_id}
                  className={`border border-[var(--line)] p-2 text-xs ${
                    selectedEvidence === deploy.deploy_id ? "evidence-hit" : ""
                  }`}
                >
                  <div className="mono text-[var(--muted)]">
                    {deploy.deploy_id} · {deploy.change_type} · {deploy.version}
                  </div>
                  <div className="mt-1">{deploy.summary}</div>
                  <pre className="mono mt-2 text-[0.65rem] text-[var(--muted)]">{deploy.diff_excerpt}</pre>
                </li>
              ))}
            </ul>
          </div>
        </div>
      </section>
    </main>
  );
}
