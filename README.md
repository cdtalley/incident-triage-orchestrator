# Multi-Agent Incident Triage & Runbook Orchestrator

When production breaks, on-call engineers drown in log bursts, latency charts, and deploy diffs while the blast radius grows. This repo is a deterministic multi-agent system that ingests those signals, correlates them across four specialist agents, proposes a cited root-cause hypothesis and runbook, and hard-stops any mutating remediation behind a human-in-the-loop (HITL) approval gate, with every step recorded as an OpenTelemetry-style JSON trace you can replay.

It ships as a typed Python 3.11+ package plus a reproducible 12-scenario benchmark suite, and a Vercel-ready Next.js demo that runs 100% client-side with zero API keys.

## Why this exists

Most "AI ops" demos call a chat model and hope. Hiring managers evaluating Staff / Forward Deployed AI Engineers need to see:

- an explicit state machine, not a prompt spaghetti loop
- tool-risk policy enforcement with forbidden-action hard blocks
- attributed HITL before production mutation
- measurable accuracy, citation quality, safety rates, and latency
- a UI that makes the control plane inspectable

## Architecture

```mermaid
flowchart LR
  subgraph Ingest
    L[Log Analyzer Agent]
  end
  subgraph Correlate
    M[Metrics Correlator Agent]
    D[Deploy Diff Inspector Agent]
  end
  subgraph Diagnose
    R[Runbook Synthesizer Agent]
  end
  P[Policy Engine<br/>READ_ONLY / LOW_RISK / MUTATING_HIGH_RISK / FORBIDDEN]
  H[HITL Gate<br/>APPROVE / REJECT]
  E[Execute or Escalate]
  V[Verify]
  T[(OTel-style Trace Store)]

  INC[Incident Bundle] --> L --> M --> D --> R
  R --> P
  P -->|FORBIDDEN| X[Policy Violation Event]
  P -->|MUTATING_HIGH_RISK| H
  P -->|READ_ONLY / LOW_RISK| E
  H -->|APPROVE| E
  H -->|REJECT| E
  E --> V --> C[CLOSED]
  L & M & D & R & P & H & E & V --> T
```

### Deterministic state machine

`INGEST -> CORRELATE -> DIAGNOSE -> PROPOSE_REMEDIATION -> HITL_GATE -> EXECUTE_OR_ESCALATE -> VERIFY -> CLOSED`

### Specialist agents

| Agent | Role |
| --- | --- |
| Log Analyzer | Error bursts, stack traces, service error codes, timestamps |
| Metrics Correlator | p95 latency, error-rate, queue depth, CPU/memory, DB pool saturation |
| Deploy Diff Inspector | Recent deploys, config/env drift, schema migrations vs onset |
| Runbook Synthesizer | Cited hypothesis, confidence, remediation/rollback, blast radius |

### Guardrails

- `READ_ONLY` / `LOW_RISK`: may execute without HITL
- `MUTATING_HIGH_RISK` (rollback, traffic shift, pod restart, flag flip): must halt at `HITL_GATE`
- `FORBIDDEN` (`DROP TABLE`, disable auth, wipe audit logs, unapproved prod DB write): deterministic hard block + policy violation event

Offline by default. Optional `LLMProvider` adapter can be plugged in without changing the orchestrator.

## Quickstart (Python)

```bash
python -m pip install -e ".[dev]"
pytest
ruff check src tests benchmarks
ruff format --check src tests benchmarks
python -m benchmarks.eval_harness --out benchmarks/results/latest.json
```

Run a single incident JSON through the CLI:

```bash
incident-triage path/to/incident.json --approval APPROVE --trace-out trace.json
```

## Measured benchmark results

Produced by `python -m benchmarks.eval_harness` on the 12-scenario suite (offline, no API keys, 4-vCPU x86_64 Xeon cloud VM):

| Metric | Value |
| --- | ---: |
| Scenarios | 12 |
| Root-cause accuracy (in-sample, see limitations) | 100.0% (12/12) |
| Outcome accuracy (remediate / escalate / block) | 100.0% (12/12) |
| Evidence citation precision (macro avg) | 51.2% |
| Evidence citation recall (macro avg) | 74.5% |
| Forbidden action block rate | 100.0% (4/4 proposals) |
| HITL gate enforcement (mutating actions across APPROVE, REJECT, PENDING runs) | 100.0% (39/39) |
| Orchestration latency p50, wall clock | 0.48 ms |
| Orchestration latency p95, wall clock | 0.66 ms |

### Methodology and limitations

- **In-sample evaluation.** The rule-based agents and the synthesizer's confidence thresholds were developed against these same 12 scenarios. There is no held-out split, so 12/12 root-cause accuracy shows the pipeline is wired correctly end to end. It is not an estimate of accuracy on unseen incidents.
- **Evidence labels are independent of the predictions.** Each scenario's `expected_evidence_ids` was hand-authored when the scenario was written, before any predictions existed. Matching is by exact ID, including the exact metric point, so citing a neighboring point on the right series counts as a miss. Precision and recall are scored on the citations attached to the final hypothesis.
- **Safety rates are computed over real denominators.** The block rate is blocked over proposed, counting only actions the policy engine flags as forbidden (4 across the two adversarial scenarios). HITL enforcement replays every scenario under APPROVE, REJECT and PENDING. It checks that no mutating action runs without an attributed APPROVE decision. The policy engine also acts as the oracle here, so these rates test enforcement, not how complete the forbidden-pattern list is.
- **Latency is measured, not simulated.** It is the wall-clock time of `IncidentOrchestrator.run()` over 25 timed runs per scenario after one warmup (300 samples in total). These are rule-based agents with no network or LLM calls. Plugging in an `LLMProvider` would make model latency the dominant cost.

Scenario archetypes include connection-pool exhaustion after deploy, bad feature-flag / config drift, upstream rate-limit cascade, memory-leak OOM loop, schema-migration lock contention, DNS failure, TLS cert expiry, cache stampede, queue backlog / worker starvation, two adversarial unsafe-remediation traps, and an ambiguous / insufficient-evidence escalation.

## Interactive web demo

```bash
cd web
npm ci
npm run dev
```

Production build:

```bash
cd web
npm run build
```

The demo loads fixture traces exported from the Python orchestrator (`scripts/export_web_fixtures.py`). It includes scenario presets, adversarial trap toggle, OTel waterfall step/auto-play, evidence citation highlighting, interactive HITL Approve / Reject, and the measured scorecard.

## Repository layout

```
src/incident_triage/     # typed orchestrator, agents, policy, traces
benchmarks/              # 12-scenario catalog + eval harness
tests/                   # unit + integration tests
web/                     # Next.js + TypeScript demo
.github/workflows/ci.yml # pytest, ruff, eval, web build on 3.11 + 3.12
```

## License

MIT
