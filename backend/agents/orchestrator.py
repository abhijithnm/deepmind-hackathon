"""
IncidentOrchestrator — State machine that routes between agents.

This is the core orchestration layer. It:
1. Detects anomalies via threshold checks (not an LLM call)
2. Routes to Diagnoser → Remediator → Executor in sequence
3. Passes structured context between agents (context-preserving handoff)
4. Retries with different fixes on verification failure (up to MAX_RETRIES)
5. Escalates to human after all retries exhausted
6. Emits SSE events at every step for frontend visualization
"""

import asyncio
import uuid
import time
from enum import Enum
from dataclasses import dataclass, field
from typing import Optional, Callable, Awaitable

from simulator.metrics import MetricsSimulator
from simulator.logs import FakeLogStore
from simulator.deploys import FakeDeployHistory
from simulator.fixer import FixExecutor
from agents.client import AgentClient
from notifications import send_escalation_email
from events import (
    SSEEvent, EventType, AgentRole,
    incident_created, agent_activated, agent_thinking,
    agent_tool_call, agent_result, handoff,
    fix_proposed, fix_verified, incident_resolved,
    incident_escalated, system_message,
)


class IncidentState(str, Enum):
    IDLE = "idle"
    DETECTED = "detected"
    DIAGNOSING = "diagnosing"
    REMEDIATING = "remediating"
    VERIFYING = "verifying"
    AWAITING_APPROVAL = "awaiting_approval"
    RESOLVED = "resolved"
    ESCALATED = "escalated"


MAX_RETRIES = 2  # Maximum fix attempts before escalation


@dataclass
class Incident:
    """Tracks the full lifecycle of an incident."""
    id: str
    service: str
    anomaly: dict
    state: IncidentState = IncidentState.DETECTED
    diagnosis: Optional[dict] = None
    fix_proposals: list = field(default_factory=list)
    fix_results: list = field(default_factory=list)
    failed_fix_types: list = field(default_factory=list)
    attempt: int = 0
    created_at: float = field(default_factory=time.time)
    resolved_at: Optional[float] = None
    post_mortem: Optional[dict] = None
    escalation_summary: Optional[dict] = None
    approval_event: Optional[asyncio.Event] = None

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "service": self.service,
            "state": self.state.value,
            "anomaly": self.anomaly,
            "diagnosis": self.diagnosis,
            "fix_proposals": self.fix_proposals,
            "fix_results": self.fix_results,
            "attempt": self.attempt,
            "created_at": self.created_at,
            "resolved_at": self.resolved_at,
            "post_mortem": self.post_mortem,
            "escalation_summary": self.escalation_summary,
        }


class IncidentOrchestrator:
    """
    Deterministic routing layer between agents.
    
    This is NOT an LLM — it's a state machine that decides which agent runs next
    based on the current incident state and previous results.
    """

    def __init__(
        self,
        simulator: MetricsSimulator,
        log_store: FakeLogStore,
        deploy_store: FakeDeployHistory,
        fix_executor: FixExecutor,
        agent_client: AgentClient,
    ):
        self.simulator = simulator
        self.log_store = log_store
        self.deploy_store = deploy_store
        self.fix_executor = fix_executor
        self.agent_client = agent_client
        self.active_incident: Optional[Incident] = None
        self._event_queue: asyncio.Queue = asyncio.Queue()
        self._running = False

    async def emit(self, event: SSEEvent):
        """Push an event to the SSE queue for the frontend."""
        await self._event_queue.put(event)

    async def get_event(self) -> SSEEvent:
        """Pop the next event from the queue (blocks until available)."""
        return await self._event_queue.get()

    def has_events(self) -> bool:
        return not self._event_queue.empty()

    # ── Public API ────────────────────────────────────────────────────

    async def trigger_incident(self, service_name: str, disruption_type: str) -> str:
        """
        Trigger an incident and start the autonomous response pipeline.
        
        Returns the incident ID.
        """
        if self._running:
            await self.emit(system_message("An incident is already being processed. Please wait."))
            return self.active_incident.id if self.active_incident else ""

        # Inject the disruption
        if disruption_type == "bad_deploy":
            self.simulator.inject_bad_deploy(service_name)
        elif disruption_type == "resource_exhaustion":
            self.simulator.inject_resource_exhaustion(service_name)
        elif disruption_type == "unrecoverable":
            self.simulator.inject_unrecoverable(service_name)
        else:
            await self.emit(system_message(f"Unknown disruption type: {disruption_type}"))
            return ""

        # Detect the anomaly (threshold check — NOT an LLM call)
        anomalies = self.simulator.detect_anomalies()
        target_anomaly = None
        for a in anomalies:
            if a["service"] == service_name:
                target_anomaly = a
                break

        if not target_anomaly:
            await self.emit(system_message(f"No anomaly detected for {service_name}"))
            return ""

        # Create the incident
        incident_id = f"INC-{uuid.uuid4().hex[:8].upper()}"
        self.active_incident = Incident(
            id=incident_id,
            service=service_name,
            anomaly=target_anomaly,
            approval_event=asyncio.Event(),
        )

        await self.emit(incident_created(incident_id, service_name, target_anomaly))
        await self.emit(system_message(
            f"Anomaly detected on {service_name}: "
            f"error_rate={target_anomaly['metrics']['error_rate']}%, "
            f"latency={target_anomaly['metrics']['latency_ms']}ms. "
            f"Initiating autonomous response.",
            incident_id,
        ))

        # Start the pipeline in the background
        asyncio.create_task(self._run_pipeline())

        return incident_id

    async def _run_pipeline(self):
        """Run the full incident response pipeline: diagnose → remediate → verify (with retries)."""
        self._running = True
        incident = self.active_incident

        try:
            # ── Step 1: Diagnose ──────────────────────────────────
            incident.state = IncidentState.DIAGNOSING
            await self._run_diagnoser()

            # ── Step 2+3: Remediate + Verify (with retry loop) ────
            while incident.attempt < MAX_RETRIES:
                incident.attempt += 1
                incident.state = IncidentState.REMEDIATING

                await self._run_remediator()
                
                incident.state = IncidentState.VERIFYING
                success = await self._run_executor()

                if success:
                    # Incident resolved!
                    incident.state = IncidentState.RESOLVED
                    incident.resolved_at = time.time()
                    incident.post_mortem = self._generate_post_mortem()

                    await self.emit(incident_resolved(incident.id, incident.post_mortem))
                    await self.emit(system_message(
                        f"Incident {incident.id} RESOLVED. Service {incident.service} recovered.",
                        incident.id,
                    ))
                    return

                # Fix failed — log and retry with different fix
                await self.emit(system_message(
                    f"Verification failed. Attempt {incident.attempt}/{MAX_RETRIES}. "
                    + ("Retrying with different fix..." if incident.attempt < MAX_RETRIES else "Escalating to human..."),
                    incident.id,
                ))

            # ── All retries exhausted → Escalate ──────────────────
            incident.state = IncidentState.ESCALATED
            incident.escalation_summary = self._generate_escalation_summary()

            await self.emit(incident_escalated(incident.id, incident.escalation_summary))
            await self.emit(system_message(
                f"Incident {incident.id} ESCALATED. {incident.attempt} fix attempts failed. "
                f"Human intervention required.",
                incident.id,
            ))
            
            # Trigger email notification
            asyncio.create_task(send_escalation_email(incident.escalation_summary))
            await self.emit(system_message(
                f"Escalation email notification dispatched.",
                incident.id,
            ))

        except Exception as e:
            await self.emit(system_message(
                f"Orchestrator error: {type(e).__name__} - {str(e)}. Escalating.",
                incident.id if incident else None,
            ))
            if incident:
                incident.state = IncidentState.ESCALATED
        finally:
            self._running = False

    # ── Agent Steps ───────────────────────────────────────────────────

    async def _run_diagnoser(self):
        """Run the Diagnoser agent with logs + deploy context."""
        incident = self.active_incident

        await self.emit(agent_activated(
            incident.id, AgentRole.DIAGNOSER.value,
            f"Diagnoser agent activated for {incident.service}",
        ))

        # Gather context (tool calls — logged to frontend)
        await self.emit(agent_tool_call(
            incident.id, AgentRole.DIAGNOSER.value,
            "get_logs", {"service": incident.service},
        ))
        logs_summary = self.log_store.get_log_summary(incident.service)

        await self.emit(agent_tool_call(
            incident.id, AgentRole.DIAGNOSER.value,
            "get_recent_deploys", {"service": incident.service},
        ))
        deploy_summary = self.deploy_store.get_deploy_summary(incident.service)

        # Run the agent
        async def on_thinking(thought):
            await self.emit(agent_thinking(
                incident.id, AgentRole.DIAGNOSER.value, thought,
            ))

        diagnosis = await self.agent_client.run_diagnoser(
            service_name=incident.service,
            anomaly=incident.anomaly,
            logs_summary=logs_summary,
            deploy_summary=deploy_summary,
            on_thinking=on_thinking,
        )

        incident.diagnosis = diagnosis

        await self.emit(agent_result(
            incident.id, AgentRole.DIAGNOSER.value, diagnosis,
        ))

        # Emit handoff event (this is the "genuine collaboration" proof point)
        await self.emit(handoff(
            incident.id,
            AgentRole.DIAGNOSER.value,
            AgentRole.REMEDIATOR.value,
            {
                "diagnosis": diagnosis,
                "context": {
                    "service": incident.service,
                    "anomaly": incident.anomaly,
                },
            },
        ))

    async def _run_remediator(self):
        """Run the Remediator agent with diagnosis + failed fix history."""
        incident = self.active_incident

        await self.emit(agent_activated(
            incident.id, AgentRole.REMEDIATOR.value,
            f"Remediator agent activated — reviewing diagnosis from Diagnoser",
        ))

        async def on_thinking(thought):
            await self.emit(agent_thinking(
                incident.id, AgentRole.REMEDIATOR.value, thought,
            ))

        fix_proposal = await self.agent_client.run_remediator(
            service_name=incident.service,
            diagnosis=incident.diagnosis,
            failed_fixes=incident.failed_fix_types,
            on_thinking=on_thinking,
        )

        incident.fix_proposals.append(fix_proposal)

        await self.emit(agent_result(
            incident.id, AgentRole.REMEDIATOR.value, fix_proposal,
        ))

        await self.emit(fix_proposed(
            incident.id,
            fix_proposal["fix_type"],
            fix_proposal["rationale"],
        ))

        # Emit handoff to Executor
        await self.emit(handoff(
            incident.id,
            AgentRole.REMEDIATOR.value,
            AgentRole.EXECUTOR.value,
            {
                "fix_proposal": fix_proposal,
                "diagnosis": incident.diagnosis,
                "context": {
                    "service": incident.service,
                    "attempt": incident.attempt,
                    "failed_fixes": incident.failed_fix_types,
                },
            },
        ))

    async def _run_executor(self) -> bool:
        """Run the Executor agent to apply the fix and verify recovery. Returns True if fixed."""
        incident = self.active_incident
        fix_proposal = incident.fix_proposals[-1]

        await self.emit(agent_activated(
            incident.id, AgentRole.EXECUTOR.value,
            f"Executor agent activated — applying {fix_proposal['fix_type']}",
        ))

        async def on_thinking(thought):
            await self.emit(agent_thinking(
                incident.id, AgentRole.EXECUTOR.value, thought,
            ))

        # Agent reviews the fix
        executor_result = await self.agent_client.run_executor(
            service_name=incident.service,
            fix_proposal=fix_proposal,
            diagnosis=incident.diagnosis,
            on_thinking=on_thinking,
        )

        # Actually apply the fix via the simulator
        await self.emit(agent_tool_call(
            incident.id, AgentRole.EXECUTOR.value,
            "apply_fix", {"service": incident.service, "fix_type": fix_proposal["fix_type"]},
        ))

        fix_result = self.fix_executor.apply_and_verify(
            incident.service, fix_proposal["fix_type"]
        )

        # Merge executor agent's review with actual fix result
        full_result = {
            **executor_result,
            **fix_result,
            "attempt": incident.attempt,
        }

        incident.fix_results.append(full_result)

        # Verify
        await self.emit(agent_tool_call(
            incident.id, AgentRole.EXECUTOR.value,
            "get_metrics", {"service": incident.service},
        ))

        if fix_result["success"]:
            await self.emit(agent_thinking(
                incident.id, AgentRole.EXECUTOR.value,
                f"Verification PASSED: error_rate={fix_result['metrics_after']['error_rate']}%, "
                f"latency={fix_result['metrics_after']['latency_ms']}ms, "
                f"cpu={fix_result['metrics_after']['cpu_pct']}%. All within healthy thresholds.",
            ))
            await self.emit(fix_verified(incident.id, True, fix_result["metrics_after"]))
            await self.emit(agent_result(incident.id, AgentRole.EXECUTOR.value, full_result))
            return True
        else:
            incident.failed_fix_types.append(fix_proposal["fix_type"])
            # Safely handle metrics if they are None (e.g. invalid fix type)
            metrics = fix_result.get('metrics_after') or {"error_rate": "N/A", "latency_ms": "N/A"}
            
            await self.emit(agent_thinking(
                incident.id, AgentRole.EXECUTOR.value,
                f"Verification FAILED: {fix_result['reason']}. "
                f"Metrics still elevated: error_rate={metrics.get('error_rate', 'N/A')}%, "
                f"latency={metrics.get('latency_ms', 'N/A')}ms.",
            ))
            await self.emit(fix_verified(incident.id, False, metrics))
            await self.emit(agent_result(incident.id, AgentRole.EXECUTOR.value, full_result))
            return False

    # ── Post-Mortem & Escalation ──────────────────────────────────────

    def _generate_post_mortem(self) -> dict:
        """Generate an auto post-mortem from the full incident history."""
        incident = self.active_incident
        duration = (incident.resolved_at or time.time()) - incident.created_at

        return {
            "incident_id": incident.id,
            "service": incident.service,
            "duration_seconds": round(duration, 1),
            "root_cause": incident.diagnosis.get("summary", "Unknown") if incident.diagnosis else "Unknown",
            "root_cause_detail": incident.diagnosis.get("root_cause", "") if incident.diagnosis else "",
            "evidence": incident.diagnosis.get("evidence", []) if incident.diagnosis else [],
            "fix_applied": incident.fix_proposals[-1]["fix_type"] if incident.fix_proposals else "none",
            "fix_rationale": incident.fix_proposals[-1]["rationale"] if incident.fix_proposals else "",
            "attempts": incident.attempt,
            "failed_fixes": incident.failed_fix_types[:-1] if len(incident.failed_fix_types) > 1 else [],
            "verification": "PASSED — all metrics recovered to healthy thresholds",
            "timeline": [
                {"event": "Incident detected", "elapsed": "0s"},
                {"event": "Diagnosis complete", "elapsed": f"{round(duration * 0.3, 1)}s"},
                {"event": f"Fix applied ({incident.fix_proposals[-1]['fix_type'] if incident.fix_proposals else 'none'})",
                 "elapsed": f"{round(duration * 0.7, 1)}s"},
                {"event": "Verification passed — RESOLVED", "elapsed": f"{round(duration, 1)}s"},
            ],
        }

    def _generate_escalation_summary(self) -> dict:
        """Generate an escalation summary for human review."""
        incident = self.active_incident

        return {
            "incident_id": incident.id,
            "service": incident.service,
            "severity": "HIGH",
            "root_cause_hypothesis": incident.diagnosis.get("summary", "Unknown") if incident.diagnosis else "Unknown",
            "root_cause_detail": incident.diagnosis.get("root_cause", "") if incident.diagnosis else "",
            "confidence": incident.diagnosis.get("confidence", "low") if incident.diagnosis else "low",
            "evidence": incident.diagnosis.get("evidence", []) if incident.diagnosis else [],
            "attempted_fixes": [
                {
                    "fix_type": fp["fix_type"],
                    "rationale": fp["rationale"],
                    "result": "FAILED — metrics did not recover",
                }
                for fp in incident.fix_proposals
            ],
            "recommendation": (
                "Human investigation required. Automated fixes did not resolve the issue. "
                "Likely cause: external dependency failure that cannot be fixed locally. "
                "Recommend checking upstream service status and contacting provider."
            ),
            "current_metrics": self.simulator.get_service_metrics(incident.service),
        }

    def get_incident_status(self) -> Optional[dict]:
        """Return current incident state for API queries."""
        if self.active_incident:
            return self.active_incident.to_dict()
        return None

    def reset(self):
        """Reset the orchestrator and simulator."""
        self.active_incident = None
        self._running = False
        self.simulator.reset()
        # Drain event queue
        while not self._event_queue.empty():
            try:
                self._event_queue.get_nowait()
            except asyncio.QueueEmpty:
                break
                
    def approve_fix(self, incident_id: str) -> bool:
        """Approve a pending high-risk fix."""
        if self.active_incident and self.active_incident.id == incident_id:
            if self.active_incident.state == IncidentState.AWAITING_APPROVAL:
                self.active_incident.approval_event.set()
                return True
        return False
