"""
FixExecutor — Applies fixes to the simulator and returns verification results.

This is the bridge between the Executor agent's decisions and the MetricsSimulator.
It validates fix types, applies them, and checks whether metrics recovered.
"""

import time
from .metrics import MetricsSimulator, ServiceStatus


# Valid fix types the Remediator can propose
VALID_FIX_TYPES = {
    "rollback": "Roll back to previous known-good deployment",
    "restart": "Restart the service instances",
    "scale_up": "Scale up to additional instances to handle load",
    "migration_script": "Run a database migration to fix schema issues",
    "clear_cache": "Clear application and connection pool caches",
}


class FixExecutor:
    """
    Applies fixes to the simulated environment and verifies results.
    
    Usage:
        executor = FixExecutor(simulator)
        result = executor.apply_and_verify("payment-processor", "migration_script")
    """

    def __init__(self, simulator: MetricsSimulator):
        self.simulator = simulator

    def get_available_fix_types(self) -> dict:
        """Return all valid fix types and their descriptions."""
        return VALID_FIX_TYPES.copy()

    def apply_and_verify(self, service_name: str, fix_type: str) -> dict:
        """
        Apply a fix to a service and verify whether it recovered.
        
        Returns a structured result with:
        - success: bool
        - fix_type: the fix that was applied
        - reason: explanation of result
        - metrics_before: snapshot before fix
        - metrics_after: snapshot after fix
        - verification: health check result
        """
        # Validate fix type
        if fix_type not in VALID_FIX_TYPES:
            return {
                "success": False,
                "fix_type": fix_type,
                "reason": f"Invalid fix type '{fix_type}'. Valid types: {list(VALID_FIX_TYPES.keys())}",
                "metrics_before": None,
                "metrics_after": None,
                "verification": {"healthy": False, "reason": "Fix not applied — invalid type"},
            }

        # Snapshot before fix
        metrics_before = self.simulator.get_service_metrics(service_name)
        if not metrics_before:
            return {
                "success": False,
                "fix_type": fix_type,
                "reason": f"Service '{service_name}' not found",
                "metrics_before": None,
                "metrics_after": None,
                "verification": {"healthy": False, "reason": "Service not found"},
            }

        # Apply the fix
        apply_result = self.simulator.apply_fix(service_name, fix_type)

        # Verify health after fix
        metrics_after = self.simulator.get_service_metrics(service_name)
        is_healthy = metrics_after and metrics_after["status"] == ServiceStatus.HEALTHY.value

        return {
            "success": apply_result["success"],
            "fix_type": fix_type,
            "fix_description": VALID_FIX_TYPES[fix_type],
            "reason": apply_result["reason"],
            "metrics_before": metrics_before,
            "metrics_after": metrics_after,
            "verification": {
                "healthy": is_healthy,
                "timestamp": time.time(),
                "reason": "All metrics within healthy thresholds" if is_healthy else "Metrics still elevated after fix",
            },
        }
