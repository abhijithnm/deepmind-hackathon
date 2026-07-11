"""
Tests for the simulator engine.

Verifies:
- Services start healthy
- Disruption injection spikes metrics correctly
- Correct fix type recovers metrics
- Wrong fix type partially helps but doesn't resolve
- Unrecoverable injection resists all fixes
- Anomaly detection triggers on unhealthy services
- Reset restores all services to healthy
"""

import sys
import os

# Add backend to path so we can import simulator
sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from simulator.metrics import MetricsSimulator, ServiceStatus, InjectionType
from simulator.logs import FakeLogStore
from simulator.deploys import FakeDeployHistory
from simulator.fixer import FixExecutor


def test_initial_state():
    """All services start healthy."""
    sim = MetricsSimulator()
    snapshot = sim.get_snapshot()

    assert len(snapshot["services"]) == 3, "Should have 3 services"
    for name, svc in snapshot["services"].items():
        assert svc["status"] == "healthy", f"{name} should be healthy, got {svc['status']}"
        assert svc["error_rate"] < 1.0, f"{name} error_rate should be near 0"
        assert svc["latency_ms"] < 100, f"{name} latency should be low"
    print("✅ test_initial_state passed")


def test_bad_deploy_injection():
    """Bad deploy spikes error_rate and latency."""
    sim = MetricsSimulator()
    result = sim.inject_bad_deploy("payment-processor")
    assert result is True, "Injection should succeed"

    svc = sim.get_service_metrics("payment-processor")
    assert svc["status"] == "critical", f"Should be critical, got {svc['status']}"
    assert svc["error_rate"] > 50, f"Error rate should spike, got {svc['error_rate']}"
    assert svc["latency_ms"] > 2000, f"Latency should spike, got {svc['latency_ms']}"

    # Other services should still be healthy
    auth = sim.get_service_metrics("auth-service")
    assert auth["status"] == "healthy", "auth-service should be unaffected"
    print("✅ test_bad_deploy_injection passed")


def test_correct_fix_recovers():
    """migration_script fix recovers a bad_deploy injection."""
    sim = MetricsSimulator()
    sim.inject_bad_deploy("payment-processor")

    result = sim.apply_fix("payment-processor", "migration_script")
    assert result["success"] is True, f"Fix should succeed: {result['reason']}"

    svc = sim.get_service_metrics("payment-processor")
    assert svc["status"] == "healthy", f"Should be healthy after fix, got {svc['status']}"
    assert svc["error_rate"] < 1.0, f"Error rate should recover, got {svc['error_rate']}"
    print("✅ test_correct_fix_recovers passed")


def test_wrong_fix_doesnt_resolve():
    """restart doesn't fix a bad_deploy (wrong fix type)."""
    sim = MetricsSimulator()
    sim.inject_bad_deploy("payment-processor")

    result = sim.apply_fix("payment-processor", "restart")
    assert result["success"] is False, "Wrong fix should not fully resolve"

    svc = sim.get_service_metrics("payment-processor")
    assert svc["status"] != "healthy", f"Should still be unhealthy, got {svc['status']}"
    print("✅ test_wrong_fix_doesnt_resolve passed")


def test_resource_exhaustion():
    """Resource exhaustion spikes CPU, restart fixes it."""
    sim = MetricsSimulator()
    sim.inject_resource_exhaustion("auth-service")

    svc = sim.get_service_metrics("auth-service")
    assert svc["cpu_pct"] > 80, f"CPU should spike, got {svc['cpu_pct']}"
    assert svc["status"] == "critical", f"Should be critical, got {svc['status']}"

    result = sim.apply_fix("auth-service", "restart")
    assert result["success"] is True, f"Restart should fix resource exhaustion: {result['reason']}"

    svc = sim.get_service_metrics("auth-service")
    assert svc["status"] == "healthy", f"Should be healthy after restart, got {svc['status']}"
    print("✅ test_resource_exhaustion passed")


def test_unrecoverable_resists_all_fixes():
    """Unrecoverable injection cannot be fixed by any fix type."""
    sim = MetricsSimulator()
    sim.inject_unrecoverable("auth-service")

    for fix_type in ["restart", "rollback", "scale_up", "migration_script", "clear_cache"]:
        result = sim.apply_fix("auth-service", fix_type)
        assert result["success"] is False, f"Unrecoverable should resist {fix_type}"

    svc = sim.get_service_metrics("auth-service")
    assert svc["status"] != "healthy", f"Should still be unhealthy, got {svc['status']}"
    print("✅ test_unrecoverable_resists_all_fixes passed")


def test_anomaly_detection():
    """Anomaly detection triggers on unhealthy services."""
    sim = MetricsSimulator()

    # No anomalies when all healthy
    anomalies = sim.detect_anomalies()
    assert len(anomalies) == 0, "No anomalies when all healthy"

    # Inject and detect
    sim.inject_bad_deploy("payment-processor")
    anomalies = sim.detect_anomalies()
    assert len(anomalies) == 1, f"Should detect 1 anomaly, got {len(anomalies)}"
    assert anomalies[0]["service"] == "payment-processor"
    assert anomalies[0]["severity"] == "high"
    print("✅ test_anomaly_detection passed")


def test_log_store():
    """FakeLogStore returns correlated logs."""
    sim = MetricsSimulator()
    log_store = FakeLogStore(sim)

    # Healthy service: info-level logs
    logs = log_store.get_logs("payment-processor")
    assert logs["summary"]["error_count"] == 0, "Healthy service should have no errors"

    # After injection: error-level logs
    sim.inject_bad_deploy("payment-processor")
    logs = log_store.get_logs("payment-processor")
    assert logs["summary"]["error_count"] > 0, "Injected service should have errors"

    # Human-readable summary
    summary = log_store.get_log_summary("payment-processor")
    assert "QueryTimeout" in summary, "Bad deploy logs should mention QueryTimeout"
    print("✅ test_log_store passed")


def test_deploy_history():
    """FakeDeployHistory includes guilty commit for bad_deploy."""
    sim = MetricsSimulator()
    deploy_store = FakeDeployHistory(sim)

    # No injection: only innocent deploys
    deploys = deploy_store.get_recent_deploys("payment-processor")
    commit_hashes = [d["commit_hash"] for d in deploys["deploys"]]
    assert "a3f7b2d" not in commit_hashes, "Guilty commit should NOT appear without injection"

    # After bad_deploy: guilty commit appears
    sim.inject_bad_deploy("payment-processor")
    deploys = deploy_store.get_recent_deploys("payment-processor")
    commit_hashes = [d["commit_hash"] for d in deploys["deploys"]]
    assert "a3f7b2d" in commit_hashes, "Guilty commit SHOULD appear with bad_deploy injection"

    # Human-readable summary
    summary = deploy_store.get_deploy_summary("payment-processor")
    assert "remove unused indexes" in summary, "Should show the guilty commit message"
    print("✅ test_deploy_history passed")


def test_fix_executor():
    """FixExecutor validates, applies, and verifies fixes."""
    sim = MetricsSimulator()
    executor = FixExecutor(sim)

    # Invalid fix type
    result = executor.apply_and_verify("payment-processor", "invalid_fix")
    assert result["success"] is False, "Invalid fix should fail"
    assert "Invalid fix type" in result["reason"]

    # Valid fix on injected service
    sim.inject_bad_deploy("payment-processor")
    result = executor.apply_and_verify("payment-processor", "migration_script")
    assert result["success"] is True, f"Should succeed: {result['reason']}"
    assert result["metrics_before"]["status"] == "critical"
    assert result["metrics_after"]["status"] == "healthy"
    assert result["verification"]["healthy"] is True
    print("✅ test_fix_executor passed")


def test_reset():
    """Reset restores all services to healthy."""
    sim = MetricsSimulator()
    sim.inject_bad_deploy("payment-processor")
    sim.inject_unrecoverable("auth-service")

    sim.reset()
    snapshot = sim.get_snapshot()
    for name, svc in snapshot["services"].items():
        assert svc["status"] == "healthy", f"{name} should be healthy after reset"
    print("✅ test_reset passed")


def test_tick_jitter():
    """Tick adds jitter without breaking status."""
    sim = MetricsSimulator()

    # Tick on healthy services — should stay healthy
    for _ in range(10):
        sim.tick()
    snapshot = sim.get_snapshot()
    for name, svc in snapshot["services"].items():
        assert svc["status"] == "healthy", f"{name} should stay healthy after ticks"

    # Tick on injected service — should stay unhealthy
    sim.inject_bad_deploy("payment-processor")
    for _ in range(5):
        sim.tick()
    svc = sim.get_service_metrics("payment-processor")
    assert svc["status"] != "healthy", "Injected service should stay unhealthy after ticks"
    print("✅ test_tick_jitter passed")


if __name__ == "__main__":
    tests = [
        test_initial_state,
        test_bad_deploy_injection,
        test_correct_fix_recovers,
        test_wrong_fix_doesnt_resolve,
        test_resource_exhaustion,
        test_unrecoverable_resists_all_fixes,
        test_anomaly_detection,
        test_log_store,
        test_deploy_history,
        test_fix_executor,
        test_reset,
        test_tick_jitter,
    ]

    passed = 0
    failed = 0
    for test in tests:
        try:
            test()
            passed += 1
        except AssertionError as e:
            print(f"❌ {test.__name__} FAILED: {e}")
            failed += 1
        except Exception as e:
            print(f"❌ {test.__name__} ERROR: {e}")
            failed += 1

    print(f"\n{'='*50}")
    print(f"Results: {passed} passed, {failed} failed, {passed + failed} total")
    if failed == 0:
        print("🎉 All tests passed!")
    else:
        print("⚠️  Some tests failed!")
        sys.exit(1)
