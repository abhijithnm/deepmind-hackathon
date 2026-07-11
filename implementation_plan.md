# Incident Response Orchestrator — Implementation Plan

## Goal

Build a multi-agent Incident Response Orchestrator that autonomously detects, diagnoses, fixes, and verifies microservice outages — escalating to humans only when it can't self-heal. Optimized for a **3-minute demo** at the Google AI hackathon (PS2: Autonomous Orchestration with Managed Agents).

---

## Demo Script: What Fails, How It's Resolved, Timing

### Primary Demo Flow (~90 seconds)

| Time | What Happens On Screen | What's Happening Under the Hood |
|------|----------------------|-------------------------------|
| **0:00** | Dashboard shows 3 microservices all **green** (payment-processor, auth-service, inventory-service) with healthy metrics | Frontend renders live metrics from simulator via SSE |
| **0:05** | User clicks **"Simulate Bad Deploy"** → `payment-processor` flashes **red**, latency spikes from 45ms to 2800ms, error rate jumps to 68% | `inject_bad_deploy("payment-processor")` called → simulator mutates metrics → SSE pushes update |
| **0:10** | **Agent Activity Log** lights up: "🔍 Diagnoser Agent activated..." streams reasoning live | FastAPI orchestrator detects anomaly (simple threshold check in code, NOT an LLM call), triggers Diagnoser agent via Interactions API |
| **0:20** | Diagnoser streams: *"Analyzing logs... found 847 'QueryTimeout' errors in last 5min... Checking deploy history... commit `a]3f7b2` by dev-charlie removed index on `payments.transaction_id`... Root cause: full table scans after index removal"* | Diagnoser agent calls `get_logs()` and `get_recent_deploys()` tools, correlates evidence, produces diagnosis |
| **0:30** | **Handoff Visualizer** shows the diagnosis JSON payload sliding from Diagnoser → Remediator. Remediator Agent activates: *"Received diagnosis: index removal caused full table scans. Proposing fix: migration_script to restore index..."* | Orchestrator extracts diagnoser output, injects into remediator prompt. The handoff payload is rendered on screen |
| **0:45** | **Executor Agent** activates: *"Reviewing fix... Fix is safe (no data mutation, idempotent). Applying migration... Verifying health..."* Metrics start recovering on the health bar | Executor calls `apply_fix()` → simulator decays metrics back to healthy. Executor calls `get_metrics()` to verify |
| **0:55** | All services **green** again. **Post-Mortem Panel** renders: root cause, fix applied, verification result, timeline | Orchestrator marks incident RESOLVED, generates post-mortem from accumulated context |

### Escalation Demo Flow (~60 seconds, immediately after)

| Time | What Happens | Under the Hood |
|------|-------------|----------------|
| **1:00** | User clicks **"Simulate Unrecoverable"** → `auth-service` goes red | `inject_unrecoverable("auth-service")` — metrics spike in a way no automated fix resolves |
| **1:10** | Diagnoser runs, produces diagnosis. Remediator proposes `restart` fix | Normal pipeline, but the fix won't work |
| **1:20** | Executor applies fix, checks health → **still failing**. Log shows: *"⚠️ Verification failed. Attempt 1/2"* | Orchestrator loops: re-triggers Remediator with updated context ("restart didn't work") |
| **1:35** | Second attempt: Remediator tries `scale_up`. Executor applies → **still failing**. *"⚠️ Verification failed. Attempt 2/2. Escalating to human..."* | Orchestrator hits max retries |
| **1:45** | **Escalation Panel** appears: clean summary with root cause, both attempted fixes, why they failed, recommended human action | Orchestrator formats escalation from full incident history — no LLM call needed, just structured summary |
| **1:55** | Narrator explains: *"The system knows its own limits. Rather than hallucinating a fix, it pages a human with full context."* | — |

### Remaining ~60 seconds: Architecture walkthrough

| Time | What to Show |
|------|-------------|
| **2:00** | Show the agent skill files (AGENTS.md, SKILL.md) — "each agent has domain-specific instructions" |
| **2:15** | Show the orchestrator routing code — "deterministic routing, not LLM-decided" |
| **2:30** | Show the handoff visualizer — "actual structured data flows between agents, not re-prompted" |
| **2:45** | Closing: "3 agents, genuine collaboration, context-preserving handoffs, self-healing with safe escalation" |

---

## What Specifically "Fails" and How Each Failure Is Resolved

### Failure Type 1: Bad Deploy (Primary Demo)

- **What breaks:** A recent deploy removed a database index on `payments.transaction_id`
- **Symptoms:** Latency spikes (45ms → 2800ms), error rate jumps (0.1% → 68%), `QueryTimeout` errors flood logs
- **How agents resolve it:**
  1. Diagnoser correlates log pattern (`QueryTimeout` spike) + deploy history (commit removed index) → concludes "full table scans"
  2. Remediator selects `migration_script` fix type — writes a `CREATE INDEX` migration
  3. Executor applies it → metrics recover within seconds
- **Why this is a good demo failure:** It's realistic, requires correlation of two data sources (logs + deploys), and the fix is specific and verifiable

### Failure Type 2: Resource Exhaustion (Optional/Alternate)

- **What breaks:** Memory leak causes CPU to spike to 94%, latency degrades
- **Symptoms:** CPU spikes, latency increases, but error rate stays moderate
- **How agents resolve it:** Diagnoser sees CPU pattern, no bad deploy → recommends `restart`. Executor restarts, metrics recover
- **Why useful:** Shows agents adapt reasoning to different failure signatures, not hardcoded

### Failure Type 3: Unrecoverable (Escalation Demo)

- **What breaks:** Upstream dependency failure (e.g., third-party payment gateway is down)
- **Symptoms:** Error rate spikes, but root cause is external — no local fix can help
- **How agents handle it:**
  1. Diagnoser identifies errors but notes: "No correlated deploy changes, no resource exhaustion. Possible external dependency failure."
  2. Remediator tries `restart` → doesn't help
  3. Remediator tries `scale_up` → doesn't help
  4. Orchestrator escalates with full context: "2 fixes attempted, both failed. Likely external dependency. Recommend human investigation of upstream payment gateway."
- **Why this is powerful for judges:** Proves the system doesn't hallucinate solutions — it knows when to stop

---

## Judge Questions & How Our System Answers Them

### Q1: "How do your agents actually collaborate? Is this just sequential LLM calls?"

**Our answer:** "No — each agent receives the *actual output* of the previous agent as structured context, not a fresh prompt. Look at the Handoff Visualizer: the Diagnoser's specific evidence (commit hash, error pattern, confidence score) flows directly into the Remediator's prompt. The Remediator's fix rationale explicitly references the Diagnoser's findings. This is context-preserving handoff, not independent LLM calls."

**Proof in code:** The orchestrator injects `diagnoser_output` verbatim into the remediator's prompt template. The handoff payload is rendered on screen.

### Q2: "What happens when an agent fails or produces bad output?"

**Our answer:** "Three layers of resilience:
1. **Output validation** — the orchestrator validates each agent's output for required fields before passing to the next agent. If parsing fails, it retries with a clarifying prompt.
2. **Verification loop** — the Executor agent checks health metrics *after* applying a fix. If metrics don't recover, the orchestrator loops back to try a different fix (up to N attempts).
3. **Graceful escalation** — after N failed attempts, the system escalates to a human with full context rather than hallucinating."

**Proof in code:** The escalation demo path shows this live.

### Q3: "Why did you use Managed Agents / Antigravity instead of just calling Gemini directly?"

**Our answer:** "Managed Agents give us three things we'd have to build from scratch otherwise:
1. **Isolated sandboxes** — each agent runs in its own environment, so the Remediator can safely write/test fix scripts without affecting other agents
2. **Stateful sessions** — context persists across turns within each agent, so the Executor can reference its own previous verification attempts
3. **Filesystem-native configuration** — each agent's persona and rules are defined in SKILL.md files, making the system auditable and version-controllable"

**Proof in code:** Show the AGENTS.md and SKILL.md files, show the `client.interactions.create()` calls.

### Q4: "How is this different from a single agent with a long prompt?"

**Our answer:** "A single agent would have to hold the entire incident lifecycle in one context window. Our architecture splits concerns:
- The Diagnoser only knows how to analyze logs and deploys
- The Remediator only knows how to write fixes
- The Executor only knows how to apply and verify

This means each agent can be tested, debugged, and improved independently. It also means the orchestrator can make *deterministic* routing decisions (retry, escalate) without asking an LLM 'what should we do next?'"

### Q5: "Is there any human in the loop?"

**Our answer:** "Only when the system decides it needs one. The primary flow is fully autonomous. The escalation path is triggered by a deterministic rule (N failed verifications), not by the LLM deciding to ask for help. When it does escalate, it provides a structured summary — root cause hypothesis, all attempted fixes, why they failed — so the human can act immediately, not start debugging from scratch."

### Q6: "What Google services are you using?"

**Our answer:** "Managed Agents via the Interactions API (Antigravity) — this is the core of our orchestration. Each agent step is a real `client.interactions.create()` call to a managed agent with domain-specific skills defined in SKILL.md files. We're using the filesystem-native configuration pattern (AGENTS.md + skills/) that's idiomatic to the platform."

---

## Architecture (Revised from Original Plan)

### 3 Core Agents (not 6)

```
┌─────────────────────────────────────────────────────┐
│                  FastAPI Orchestrator                │
│  (deterministic routing, state machine, SSE stream)  │
│                                                       │
│  Incident State: IDLE → DETECTED → DIAGNOSING →      │
│    REMEDIATING → VERIFYING → RESOLVED / ESCALATED     │
└───────────┬──────────────┬──────────────┬────────────┘
            │              │              │
   ┌────────▼────────┐ ┌──▼───────────┐ ┌▼──────────────┐
   │  Diagnoser Agent │ │ Remediator   │ │ Executor Agent │
   │  (Detective)     │ │ Agent (Engr) │ │ (SRE)          │
   │                  │ │              │ │                │
   │ Tools:           │ │ Tools:       │ │ Tools:         │
   │ • get_logs()     │ │ • propose_fix│ │ • apply_fix()  │
   │ • get_deploys()  │ │              │ │ • get_metrics()│
   └──────────────────┘ └──────────────┘ └────────────────┘
```

### Why No Detector Agent
Anomaly detection is a **threshold check** in Python (`if error_rate > 10% or latency > 1000ms`). Making an LLM "detect" an anomaly you injected wastes 15-20 seconds and proves nothing about AI capability. The orchestrator does this deterministically.

### Why No Escalator Agent
Escalation is formatting a summary from known data (diagnosis + attempted fixes). An LLM call adds latency and hallucination risk for zero benefit. The orchestrator formats this deterministically.

### Handoff Flow

```
Orchestrator detects anomaly (threshold check)
    │
    ▼
Diagnoser Agent ──produces──▶ diagnosis_text (free-text reasoning with evidence)
    │
    │  Orchestrator wraps diagnosis_text + incident metadata into remediator prompt
    ▼
Remediator Agent ──produces──▶ fix recommendation (fix_type + rationale)
    │
    │  Orchestrator wraps fix + original diagnosis into executor prompt
    ▼
Executor Agent ──produces──▶ applies fix, checks health
    │
    ├── SUCCESS → incident resolved, generate post-mortem
    └── FAILURE → orchestrator loops (up to N times), then escalates
```

---

## Project Structure

```
e:\DeepMind\deepmind-hackathon\
├── backend/
│   ├── main.py                    # FastAPI app, SSE endpoint, disruption triggers
│   ├── requirements.txt
│   ├── simulator/
│   │   ├── __init__.py
│   │   ├── metrics.py             # MetricsSimulator (3 services, inject/tick/recover)
│   │   ├── logs.py                # FakeLogStore (canned logs per failure type)
│   │   ├── deploys.py             # FakeDeployHistory (canned deploy list)
│   │   └── fixer.py               # FixExecutor (mutates simulator on apply)
│   ├── agents/
│   │   ├── __init__.py
│   │   ├── config/
│   │   │   ├── AGENTS.md          # Global incident-response rules
│   │   │   └── skills/
│   │   │       ├── diagnoser/SKILL.md
│   │   │       ├── remediator/SKILL.md
│   │   │       └── executor/SKILL.md
│   │   ├── client.py              # Wraps Interactions API calls (with stub fallback)
│   │   └── orchestrator.py        # State machine, routing, retry/escalation logic
│   ├── events.py                  # SSE event schemas
│   └── tests/
│       ├── test_simulator.py
│       └── test_orchestrator.py
├── frontend/
│   ├── index.html                 # Single-page app (vanilla HTML + CSS + JS)
│   ├── styles.css                 # Modern dark theme, glassmorphism, animations
│   └── app.js                     # SSE client, UI rendering, state management
└── README.md
```

---

## Proposed Changes — Build Order

### Phase 1: Simulator Engine (build and test independently)

#### [NEW] [metrics.py](file:///e:/DeepMind/deepmind-hackathon/backend/simulator/metrics.py)
- `MetricsSimulator` class with 3 services, each tracking `error_rate`, `latency_ms`, `cpu_pct`
- `inject_bad_deploy(service)`, `inject_resource_exhaustion(service)`, `inject_unrecoverable(service)`
- `apply_fix(service, fix_type)` — recovers metrics (except unrecoverable)
- `tick()` — gradual decay toward baseline
- `get_snapshot()` — returns current state of all services

#### [NEW] [logs.py](file:///e:/DeepMind/deepmind-hackathon/backend/simulator/logs.py)
- `FakeLogStore` — returns canned log lines based on active injection type

#### [NEW] [deploys.py](file:///e:/DeepMind/deepmind-hackathon/backend/simulator/deploys.py)
- `FakeDeployHistory` — returns canned deploy/commit list with "guilty" commit

#### [NEW] [fixer.py](file:///e:/DeepMind/deepmind-hackathon/backend/simulator/fixer.py)
- `FixExecutor` — applies fix to simulator, returns success/failure

---

### Phase 2: FastAPI Backend + SSE Streaming

#### [NEW] [main.py](file:///e:/DeepMind/deepmind-hackathon/backend/main.py)
- FastAPI app with routes:
  - `GET /api/metrics` — current service health
  - `POST /api/incident/trigger` — inject a disruption
  - `GET /api/events` — SSE stream for live agent activity
- CORS configured for frontend

#### [NEW] [events.py](file:///e:/DeepMind/deepmind-hackathon/backend/events.py)
- Typed event classes: `MetricsUpdate`, `AgentThought`, `HandoffPayload`, `IncidentResolved`, `Escalation`

---

### Phase 3: Agent Config + Client

#### [NEW] [AGENTS.md](file:///e:/DeepMind/deepmind-hackathon/backend/agents/config/AGENTS.md)
- Global rules: cite evidence, never claim success without verification, structured output format

#### [NEW] SKILL.md files for each agent role
- Diagnoser: log correlation, root cause analysis instructions
- Remediator: fix selection criteria, available fix types
- Executor: safety review checklist, verification protocol

#### [NEW] [client.py](file:///e:/DeepMind/deepmind-hackathon/backend/agents/client.py)
- `AgentClient` class wrapping `client.interactions.create()`
- **Stub mode**: returns realistic canned responses for demo safety
- **Live mode**: makes real Interactions API calls
- Toggle via environment variable `USE_REAL_AGENTS=true/false`

#### [NEW] [orchestrator.py](file:///e:/DeepMind/deepmind-hackathon/backend/agents/orchestrator.py)
- `IncidentOrchestrator` state machine
- Routes between agents based on state
- Retry logic (max 2 attempts before escalation)
- Emits SSE events at each step
- Formats escalation summary from accumulated context

---

### Phase 4: Frontend

#### [NEW] [index.html](file:///e:/DeepMind/deepmind-hackathon/frontend/index.html)
- Service health bars (3 services, animated metrics)
- Disruption control buttons
- Agent activity log (color-coded, live-streaming)
- Handoff visualizer (JSON payload between agents)
- Post-mortem / escalation panel

#### [NEW] [styles.css](file:///e:/DeepMind/deepmind-hackathon/frontend/styles.css)
- Dark theme with glassmorphism
- Agent-specific color coding (Diagnoser=blue, Remediator=amber, Executor=green)
- Pulse/glow animations for active agent
- Smooth metric transitions

#### [NEW] [app.js](file:///e:/DeepMind/deepmind-hackathon/frontend/app.js)
- SSE client connecting to backend
- Real-time UI updates
- Handoff animation

---

### Phase 5: Tests + Polish

#### [NEW] [test_simulator.py](file:///e:/DeepMind/deepmind-hackathon/backend/tests/test_simulator.py)
- Tests for injection, recovery, unrecoverable scenarios

#### [NEW] [test_orchestrator.py](file:///e:/DeepMind/deepmind-hackathon/backend/tests/test_orchestrator.py)
- Tests for routing logic, escalation after N failures, context passing

---

## Verification Plan

### Automated Tests
```bash
cd backend && python -m pytest tests/ -v
```

### Manual Verification
1. Start backend: `cd backend && uvicorn main:app --reload`
2. Open frontend in browser
3. Verify all 3 services show green
4. Click "Bad Deploy" → verify full agent pipeline runs → services recover to green
5. Click "Unrecoverable" → verify retry + escalation flow
6. Check agent activity log shows context-preserving handoffs
7. Check handoff visualizer shows actual data flowing between agents

---

> [!IMPORTANT]
> **Key Decision: Stub-First Development**
> I'll build with deterministic stubs first (realistic canned agent responses). The full pipeline will work end-to-end immediately. Real Managed Agent API calls can be wired in by toggling `USE_REAL_AGENTS=true` — but we always have a working demo regardless of API availability.

> [!NOTE]
> **On "iAPI"**: The plan proceeds using the Interactions API (`client.interactions.create()`) as the Managed Agents interface. If "iAPI" turns out to mean something different, the stub architecture means we only need to change `client.py`, not the entire pipeline.
