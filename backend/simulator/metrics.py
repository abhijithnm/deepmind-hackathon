"""
MetricsSimulator — In-memory fake microservice health metrics.

Tracks error_rate, latency_ms, and cpu_pct for 3 simulated services.
Supports disruption injection (bad deploy, resource exhaustion, unrecoverable)
and metric recovery when fixes are applied.
"""

import time
import random
from dataclasses import dataclass, field
from enum import Enum
from typing import Optional


class ServiceStatus(str, Enum):
    HEALTHY = "healthy"
    DEGRADED = "degraded"
    CRITICAL = "critical"


class InjectionType(str, Enum):
    NONE = "none"
    BAD_DEPLOY = "bad_deploy"
    RESOURCE_EXHAUSTION = "resource_exhaustion"
    UNRECOVERABLE = "unrecoverable"


@dataclass
class ServiceMetrics:
    """Current health metrics for a single service."""
    name: str
    error_rate: float = 0.1       # percentage (0-100)
    latency_ms: float = 45.0      # milliseconds
    cpu_pct: float = 12.0         # percentage (0-100)
    status: ServiceStatus = ServiceStatus.HEALTHY
    active_injection: InjectionType = InjectionType.NONE
    injection_time: Optional[float] = None
    fix_attempts: int = 0

    def to_dict(self) -> dict:
        return {
            "name": self.name,
            "error_rate": round(self.error_rate, 2),
            "latency_ms": round(self.latency_ms, 1),
            "cpu_pct": round(self.cpu_pct, 1),
            "status": self.status.value,
            "active_injection": self.active_injection.value,
            "fix_attempts": self.fix_attempts,
        }


# Baseline healthy metrics (services jitter slightly around these)
BASELINES = {
    "payment-processor": {"error_rate": 0.1, "latency_ms": 45.0, "cpu_pct": 12.0},
    "auth-service":      {"error_rate": 0.05, "latency_ms": 22.0, "cpu_pct": 8.0},
    "inventory-service": {"error_rate": 0.08, "latency_ms": 38.0, "cpu_pct": 15.0},
}

# What each injection does to metrics
INJECTION_PROFILES = {
    InjectionType.BAD_DEPLOY: {
        "error_rate": 68.0,
        "latency_ms": 2800.0,
        "cpu_pct": 45.0,
    },
    InjectionType.RESOURCE_EXHAUSTION: {
        "error_rate": 12.0,
        "latency_ms": 1500.0,
        "cpu_pct": 94.0,
    },
    InjectionType.UNRECOVERABLE: {
        "error_rate": 85.0,
        "latency_ms": 5000.0,
        "cpu_pct": 72.0,
    },
}

# Thresholds for status classification
ERROR_RATE_DEGRADED = 5.0
ERROR_RATE_CRITICAL = 20.0
LATENCY_DEGRADED = 500.0
LATENCY_CRITICAL = 1500.0
CPU_DEGRADED = 60.0
CPU_CRITICAL = 85.0


class MetricsSimulator:
    """
    In-memory simulator for 3 microservices.
    
    Supports:
    - Disruption injection (bad_deploy, resource_exhaustion, unrecoverable)
    - Fix application (recovers metrics except for unrecoverable)
    - Periodic tick() for natural jitter and gradual recovery
    """

    def __init__(self):
        self.services: dict[str, ServiceMetrics] = {}
        self._reset_all()

    def _reset_all(self):
        """Reset all services to healthy baselines."""
        for name, baseline in BASELINES.items():
            self.services[name] = ServiceMetrics(
                name=name,
                error_rate=baseline["error_rate"],
                latency_ms=baseline["latency_ms"],
                cpu_pct=baseline["cpu_pct"],
                status=ServiceStatus.HEALTHY,
            )

    def get_snapshot(self) -> dict:
        """Return current metrics for all services."""
        return {
            "timestamp": time.time(),
            "services": {name: svc.to_dict() for name, svc in self.services.items()},
        }

    def get_service_metrics(self, service_name: str) -> Optional[dict]:
        """Return metrics for a single service, or None if not found."""
        svc = self.services.get(service_name)
        return svc.to_dict() if svc else None

    def _classify_status(self, svc: ServiceMetrics) -> ServiceStatus:
        """Determine service health status from current metrics."""
        if (svc.error_rate >= ERROR_RATE_CRITICAL or
                svc.latency_ms >= LATENCY_CRITICAL or
                svc.cpu_pct >= CPU_CRITICAL):
            return ServiceStatus.CRITICAL

        if (svc.error_rate >= ERROR_RATE_DEGRADED or
                svc.latency_ms >= LATENCY_DEGRADED or
                svc.cpu_pct >= CPU_DEGRADED):
            return ServiceStatus.DEGRADED

        return ServiceStatus.HEALTHY

    # ── Disruption Injection ──────────────────────────────────────────

    def inject_bad_deploy(self, service_name: str) -> bool:
        """Simulate a bad deploy: spikes error_rate + latency."""
        return self._inject(service_name, InjectionType.BAD_DEPLOY)

    def inject_resource_exhaustion(self, service_name: str) -> bool:
        """Simulate resource exhaustion: spikes cpu_pct + latency."""
        return self._inject(service_name, InjectionType.RESOURCE_EXHAUSTION)

    def inject_unrecoverable(self, service_name: str) -> bool:
        """Simulate an unrecoverable failure (external dependency down)."""
        return self._inject(service_name, InjectionType.UNRECOVERABLE)

    def _inject(self, service_name: str, injection_type: InjectionType) -> bool:
        """Apply a disruption profile to a service."""
        svc = self.services.get(service_name)
        if not svc:
            return False

        profile = INJECTION_PROFILES[injection_type]
        svc.error_rate = profile["error_rate"] + random.uniform(-3, 3)
        svc.latency_ms = profile["latency_ms"] + random.uniform(-100, 100)
        svc.cpu_pct = min(99.0, profile["cpu_pct"] + random.uniform(-5, 5))
        svc.active_injection = injection_type
        svc.injection_time = time.time()
        svc.fix_attempts = 0
        svc.status = self._classify_status(svc)
        return True

    # ── Fix Application ───────────────────────────────────────────────

    def apply_fix(self, service_name: str, fix_type: str) -> dict:
        """
        Apply a fix to a service. Returns success/failure and post-fix metrics.
        
        For unrecoverable injections, fixes always fail (metrics don't recover).
        For other injections, the appropriate fix type recovers metrics.
        """
        svc = self.services.get(service_name)
        if not svc:
            return {"success": False, "reason": f"Unknown service: {service_name}"}

        svc.fix_attempts += 1

        # Unrecoverable: no fix works
        if svc.active_injection == InjectionType.UNRECOVERABLE:
            # Metrics stay bad, maybe slight temporary improvement to make it realistic
            svc.error_rate = max(60.0, svc.error_rate - random.uniform(2, 8))
            svc.latency_ms = max(3000.0, svc.latency_ms - random.uniform(50, 200))
            svc.status = self._classify_status(svc)
            return {
                "success": False,
                "reason": "Fix applied but metrics did not recover. Likely external dependency issue.",
                "metrics_after": svc.to_dict(),
            }

        # Bad deploy: migration_script or rollback fixes it
        if svc.active_injection == InjectionType.BAD_DEPLOY:
            if fix_type in ("migration_script", "rollback"):
                return self._recover_service(svc)
            else:
                # Wrong fix type — partial improvement but not resolved
                svc.error_rate = max(25.0, svc.error_rate - random.uniform(5, 15))
                svc.latency_ms = max(800.0, svc.latency_ms - random.uniform(100, 400))
                svc.status = self._classify_status(svc)
                return {
                    "success": False,
                    "reason": f"Fix type '{fix_type}' partially helped but did not resolve the root cause.",
                    "metrics_after": svc.to_dict(),
                }

        # Resource exhaustion: restart or scale_up fixes it
        if svc.active_injection == InjectionType.RESOURCE_EXHAUSTION:
            if fix_type in ("restart", "scale_up"):
                return self._recover_service(svc)
            else:
                svc.cpu_pct = max(70.0, svc.cpu_pct - random.uniform(3, 8))
                svc.status = self._classify_status(svc)
                return {
                    "success": False,
                    "reason": f"Fix type '{fix_type}' did not address resource exhaustion.",
                    "metrics_after": svc.to_dict(),
                }

        # No active injection — already healthy
        return {
            "success": True,
            "reason": "Service is already healthy.",
            "metrics_after": svc.to_dict(),
        }

    def _recover_service(self, svc: ServiceMetrics) -> dict:
        """Recover a service back to healthy baselines."""
        baseline = BASELINES[svc.name]
        svc.error_rate = baseline["error_rate"] + random.uniform(0, 0.5)
        svc.latency_ms = baseline["latency_ms"] + random.uniform(-5, 10)
        svc.cpu_pct = baseline["cpu_pct"] + random.uniform(-2, 3)
        svc.active_injection = InjectionType.NONE
        svc.injection_time = None
        svc.status = ServiceStatus.HEALTHY
        return {
            "success": True,
            "reason": "Fix applied successfully. Metrics recovered to healthy baselines.",
            "metrics_after": svc.to_dict(),
        }

    # ── Tick (natural jitter) ─────────────────────────────────────────

    def tick(self):
        """
        Called periodically to add natural jitter to metrics.
        Healthy services get tiny random fluctuations.
        Unhealthy services with no injection slowly decay toward baseline.
        """
        for svc in self.services.values():
            if svc.active_injection == InjectionType.NONE:
                # Healthy: tiny jitter
                baseline = BASELINES[svc.name]
                svc.error_rate = max(0, baseline["error_rate"] + random.uniform(-0.05, 0.05))
                svc.latency_ms = max(1, baseline["latency_ms"] + random.uniform(-3, 3))
                svc.cpu_pct = max(1, baseline["cpu_pct"] + random.uniform(-2, 2))
            else:
                # Injected: small random fluctuation around injected values (looks realistic)
                svc.error_rate = max(0, svc.error_rate + random.uniform(-2, 2))
                svc.latency_ms = max(10, svc.latency_ms + random.uniform(-50, 50))
                svc.cpu_pct = max(1, min(99, svc.cpu_pct + random.uniform(-3, 3)))

            svc.status = self._classify_status(svc)

    # ── Anomaly Detection (threshold-based, NOT an LLM call) ──────────

    def detect_anomalies(self) -> list[dict]:
        """
        Simple threshold-based anomaly detection.
        Returns a list of anomaly events for services in degraded/critical state.
        """
        anomalies = []
        for svc in self.services.values():
            if svc.status in (ServiceStatus.DEGRADED, ServiceStatus.CRITICAL):
                anomaly = {
                    "service": svc.name,
                    "status": svc.status.value,
                    "severity": "high" if svc.status == ServiceStatus.CRITICAL else "medium",
                    "metrics": {
                        "error_rate": round(svc.error_rate, 2),
                        "latency_ms": round(svc.latency_ms, 1),
                        "cpu_pct": round(svc.cpu_pct, 1),
                    },
                    "injection_type": svc.active_injection.value,
                    "detected_at": time.time(),
                }
                anomalies.append(anomaly)
        return anomalies

    def reset(self):
        """Reset all services to healthy state."""
        self._reset_all()
