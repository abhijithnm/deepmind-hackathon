"""
Tests for the orchestrator routing logic.

Verifies:
- Incident lifecycle state transitions
- Correct agent routing order (diagnoser → remediator → executor)
- Context-preserving handoff (diagnosis fields used in fix rationale)
- Escalation after N failed verifications
- Post-mortem generation on resolution
- Reset clears state
"""

import sys
import os
import asyncio

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from simulator.metrics import MetricsSimulator, InjectionType
from simulator.logs import FakeLogStore
from simulator.deploys import FakeDeployHistory
from simulator.fixer import FixExecutor
from agents.client import AgentClient
from agents.orchestrator import IncidentOrchestrator, IncidentState


def create_orchestrator():
    """Create a fresh orchestrator with all dependencies."""
    sim = MetricsSimulator()
    log_store = FakeLogStore(sim)
    deploy_store = FakeDeployHistory(sim)
    fix_executor = FixExecutor(sim)
    agent_client = AgentClient()
    return IncidentOrchestrator(
        simulator=sim,
        log_store=log_store,
        deploy_store=deploy_store,
        fix_executor=fix_executor,
        agent_client=agent_client,
    )


def run_async(coro):
    """Run an async coroutine synchronously."""
    loop = asyncio.new_event_loop()
    try:
        return loop.run_until_complete(coro)
    finally:
        loop.close()


async def collect_events(orchestrator, timeout=30):
    """Collect all events from an orchestrator until it stops producing."""
    events = []
    try:
        while True:
            event = await asyncio.wait_for(orchestrator.get_event(), timeout=timeout)
            events.append(event)
    except asyncio.TimeoutError:
        pass
    return events


def test_bad_deploy_resolves():
    """Bad deploy triggers full pipeline and resolves."""

    async def _test():
        orch = create_orchestrator()
        incident_id = await orch.trigger_incident("payment-processor", "bad_deploy")
        assert incident_id, "Should create incident"

        events = await collect_events(orch, timeout=20)
        event_types = [e.event_type for e in events]

        # Verify incident lifecycle events
        assert "incident_created" in event_types, "Should emit incident_created"
        assert "agent_activated" in event_types, "Should emit agent_activated"
        assert "handoff" in event_types, "Should emit handoff"
        assert "incident_resolved" in event_types, f"Should resolve. Got events: {event_types}"

        # Verify the incident resolved
        assert orch.active_incident.state == IncidentState.RESOLVED
        assert orch.active_incident.post_mortem is not None

        # Verify context-preserving handoff: diagnosis fields appear in fix rationale
        diagnosis = orch.active_incident.diagnosis
        assert diagnosis is not None, "Should have diagnosis"
        assert "root_cause" in diagnosis, "Diagnosis should have root_cause"

        fix_proposals = orch.active_incident.fix_proposals
        assert len(fix_proposals) > 0, "Should have at least one fix proposal"
        rationale = fix_proposals[0].get("rationale", "")
        assert "a3f7b2d" in rationale or "index" in rationale.lower(), \
            f"Fix rationale should reference diagnosis evidence, got: {rationale}"

        print("[PASS] test_bad_deploy_resolves")

    run_async(_test())


def test_unrecoverable_escalates():
    """Unrecoverable failure triggers pipeline, fails fixes, and escalates."""

    async def _test():
        orch = create_orchestrator()
        incident_id = await orch.trigger_incident("auth-service", "unrecoverable")
        assert incident_id, "Should create incident"

        events = await collect_events(orch, timeout=40)
        event_types = [e.event_type for e in events]

        # Should escalate, NOT resolve
        assert "incident_escalated" in event_types, f"Should escalate. Got events: {event_types}"
        assert "incident_resolved" not in event_types, "Should NOT resolve"

        # Verify state
        assert orch.active_incident.state == IncidentState.ESCALATED
        assert orch.active_incident.escalation_summary is not None

        # Verify multiple fix attempts
        assert orch.active_incident.attempt == 2, \
            f"Should have 2 attempts, got {orch.active_incident.attempt}"
        assert len(orch.active_incident.fix_proposals) == 2, \
            f"Should have 2 fix proposals, got {len(orch.active_incident.fix_proposals)}"
        assert len(orch.active_incident.failed_fix_types) == 2, \
            f"Should have 2 failed fix types, got {len(orch.active_incident.failed_fix_types)}"

        # Verify escalation summary has required fields
        summary = orch.active_incident.escalation_summary
        assert "attempted_fixes" in summary, "Escalation should list attempted fixes"
        assert "recommendation" in summary, "Escalation should have recommendation"
        assert len(summary["attempted_fixes"]) == 2, "Should have 2 attempted fixes in summary"

        print("[PASS] test_unrecoverable_escalates")

    run_async(_test())


def test_handoff_events_contain_payload():
    """Handoff events should contain the actual structured data passed between agents."""

    async def _test():
        orch = create_orchestrator()
        await orch.trigger_incident("payment-processor", "bad_deploy")
        events = await collect_events(orch, timeout=20)

        handoff_events = [e for e in events if e.event_type == "handoff"]
        assert len(handoff_events) >= 2, \
            f"Should have at least 2 handoffs (diag->rem, rem->exec), got {len(handoff_events)}"

        # First handoff: diagnoser → remediator
        first_handoff = handoff_events[0]
        assert first_handoff.data["from"] == "diagnoser"
        assert first_handoff.data["to"] == "remediator"
        assert "diagnosis" in first_handoff.data["payload"], \
            "Handoff payload should contain diagnosis"

        # Second handoff: remediator → executor
        second_handoff = handoff_events[1]
        assert second_handoff.data["from"] == "remediator"
        assert second_handoff.data["to"] == "executor"
        assert "fix_proposal" in second_handoff.data["payload"], \
            "Handoff payload should contain fix_proposal"

        print("[PASS] test_handoff_events_contain_payload")

    run_async(_test())


def test_post_mortem_has_required_fields():
    """Post-mortem should contain all required fields for the demo."""

    async def _test():
        orch = create_orchestrator()
        await orch.trigger_incident("payment-processor", "bad_deploy")
        await collect_events(orch, timeout=20)

        pm = orch.active_incident.post_mortem
        assert pm is not None, "Should have post-mortem"

        required_fields = [
            "incident_id", "service", "duration_seconds", "root_cause",
            "fix_applied", "fix_rationale", "attempts", "verification", "timeline",
        ]
        for field in required_fields:
            assert field in pm, f"Post-mortem missing field: {field}"

        assert pm["fix_applied"] == "migration_script", \
            f"Should have applied migration_script, got {pm['fix_applied']}"
        assert len(pm["timeline"]) > 0, "Timeline should not be empty"

        print("[PASS] test_post_mortem_has_required_fields")

    run_async(_test())


def test_reset_clears_state():
    """Reset should clear the incident and return simulator to healthy."""

    async def _test():
        orch = create_orchestrator()
        await orch.trigger_incident("payment-processor", "bad_deploy")
        await collect_events(orch, timeout=20)

        # State should be set
        assert orch.active_incident is not None

        # Reset
        orch.reset()

        assert orch.active_incident is None, "Active incident should be None after reset"
        assert orch.get_incident_status() is None, "Incident status should be None"

        # Simulator should be healthy
        snapshot = orch.simulator.get_snapshot()
        for name, svc in snapshot["services"].items():
            assert svc["status"] == "healthy", f"{name} should be healthy after reset"

        print("[PASS] test_reset_clears_state")

    run_async(_test())


def test_different_fix_on_retry():
    """On retry after failed fix, the remediator should propose a DIFFERENT fix type."""

    async def _test():
        orch = create_orchestrator()
        await orch.trigger_incident("auth-service", "unrecoverable")
        await collect_events(orch, timeout=40)

        fixes = orch.active_incident.fix_proposals
        assert len(fixes) == 2, f"Should have 2 proposals, got {len(fixes)}"

        fix_types = [f["fix_type"] for f in fixes]
        assert fix_types[0] != fix_types[1], \
            f"Second fix should be DIFFERENT from first. Got: {fix_types}"

        print("[PASS] test_different_fix_on_retry")

    run_async(_test())


if __name__ == "__main__":
    tests = [
        test_bad_deploy_resolves,
        test_unrecoverable_escalates,
        test_handoff_events_contain_payload,
        test_post_mortem_has_required_fields,
        test_reset_clears_state,
        test_different_fix_on_retry,
    ]

    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"[FAIL] {test.__name__}: {e}")
            failed += 1
        except Exception as e:
            print(f"[ERROR] {test.__name__}: {e}")
            import traceback
            traceback.print_exc()
            failed += 1

    print(f"\n{'='*50}")
    print(f"Results: {passed} passed, {failed} failed, {passed + failed} total")
    if failed == 0:
        print("All orchestrator tests passed!")
    else:
        print("Some tests failed!")
        sys.exit(1)
