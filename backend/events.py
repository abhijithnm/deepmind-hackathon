"""
Event schemas for SSE streaming to the frontend.

Each event type represents a distinct moment in the incident response lifecycle
that the frontend needs to render in real-time.
"""

import time
import json
from enum import Enum
from dataclasses import dataclass, field, asdict
from typing import Optional, Any


class EventType(str, Enum):
    # Metrics updates
    METRICS_UPDATE = "metrics_update"

    # Incident lifecycle
    INCIDENT_CREATED = "incident_created"
    INCIDENT_RESOLVED = "incident_resolved"
    INCIDENT_ESCALATED = "incident_escalated"

    # Agent activity
    AGENT_ACTIVATED = "agent_activated"
    AGENT_THINKING = "agent_thinking"
    AGENT_TOOL_CALL = "agent_tool_call"
    AGENT_RESULT = "agent_result"
    AGENT_ERROR = "agent_error"

    # Handoff between agents
    HANDOFF = "handoff"

    # Fix lifecycle
    FIX_PROPOSED = "fix_proposed"
    FIX_APPLIED = "fix_applied"
    FIX_VERIFIED = "fix_verified"
    FIX_FAILED = "fix_failed"

    # Escalation
    ESCALATION_TRIGGERED = "escalation_triggered"

    # System
    SYSTEM_MESSAGE = "system_message"


class AgentRole(str, Enum):
    DIAGNOSER = "diagnoser"
    REMEDIATOR = "remediator"
    EXECUTOR = "executor"
    ORCHESTRATOR = "orchestrator"


@dataclass
class SSEEvent:
    """Base event for SSE streaming."""
    event_type: str
    data: dict
    timestamp: float = field(default_factory=time.time)
    incident_id: Optional[str] = None

    def to_sse(self) -> str:
        """Format as an SSE message string."""
        payload = {
            "event_type": self.event_type,
            "timestamp": self.timestamp,
            "incident_id": self.incident_id,
            "data": self.data,
        }
        return f"data: {json.dumps(payload)}\n\n"


def metrics_update(snapshot: dict) -> SSEEvent:
    return SSEEvent(event_type=EventType.METRICS_UPDATE.value, data=snapshot)


def incident_created(incident_id: str, service: str, anomaly: dict) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.INCIDENT_CREATED.value,
        incident_id=incident_id,
        data={"service": service, "anomaly": anomaly},
    )


def agent_activated(incident_id: str, agent_role: str, message: str) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.AGENT_ACTIVATED.value,
        incident_id=incident_id,
        data={"agent": agent_role, "message": message},
    )


def agent_thinking(incident_id: str, agent_role: str, thought: str) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.AGENT_THINKING.value,
        incident_id=incident_id,
        data={"agent": agent_role, "thought": thought},
    )


def agent_tool_call(incident_id: str, agent_role: str, tool: str, args: dict) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.AGENT_TOOL_CALL.value,
        incident_id=incident_id,
        data={"agent": agent_role, "tool": tool, "arguments": args},
    )


def agent_result(incident_id: str, agent_role: str, result: Any) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.AGENT_RESULT.value,
        incident_id=incident_id,
        data={"agent": agent_role, "result": result},
    )


def handoff(incident_id: str, from_agent: str, to_agent: str, payload: dict) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.HANDOFF.value,
        incident_id=incident_id,
        data={"from": from_agent, "to": to_agent, "payload": payload},
    )


def fix_proposed(incident_id: str, fix_type: str, rationale: str) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.FIX_PROPOSED.value,
        incident_id=incident_id,
        data={"fix_type": fix_type, "rationale": rationale},
    )


def fix_verified(incident_id: str, success: bool, metrics_after: dict) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.FIX_VERIFIED.value,
        incident_id=incident_id,
        data={"success": success, "metrics_after": metrics_after},
    )


def incident_resolved(incident_id: str, post_mortem: dict) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.INCIDENT_RESOLVED.value,
        incident_id=incident_id,
        data=post_mortem,
    )


def incident_escalated(incident_id: str, summary: dict) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.INCIDENT_ESCALATED.value,
        incident_id=incident_id,
        data=summary,
    )


def system_message(message: str, incident_id: Optional[str] = None) -> SSEEvent:
    return SSEEvent(
        event_type=EventType.SYSTEM_MESSAGE.value,
        incident_id=incident_id,
        data={"message": message},
    )
