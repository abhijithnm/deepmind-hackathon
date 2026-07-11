"""
FakeLogStore — Returns canned log lines correlated to active disruption type.

Each injection type produces a distinct log signature that the Diagnoser agent
can use to correlate with deploy history and determine root cause.
"""

import time
import random
from .metrics import InjectionType


# Canned log templates per injection type
# These are designed to be realistic and give the Diagnoser clear signal
LOG_TEMPLATES = {
    InjectionType.BAD_DEPLOY: [
        {"level": "ERROR", "message": "QueryTimeout: SELECT * FROM payments WHERE transaction_id = ? exceeded 30s timeout", "source": "db-connector"},
        {"level": "ERROR", "message": "QueryTimeout: Full table scan detected on payments.transaction_id — no index found", "source": "db-connector"},
        {"level": "WARN",  "message": "Connection pool exhausted: 50/50 connections in use, 23 requests queued", "source": "connection-pool"},
        {"level": "ERROR", "message": "HTTP 504 Gateway Timeout returned to client after 30012ms", "source": "api-gateway"},
        {"level": "ERROR", "message": "QueryTimeout: Sequential scan on payments table, estimated 2.3M rows", "source": "db-connector"},
        {"level": "WARN",  "message": "Response time P99 exceeded SLO: 2847ms (threshold: 500ms)", "source": "monitoring"},
        {"level": "ERROR", "message": "Transaction failed: PaymentProcessingError — upstream timeout after 30s", "source": "payment-handler"},
        {"level": "INFO",  "message": "Health check passed but degraded: latency=2801ms, error_rate=67.3%", "source": "health-checker"},
    ],
    InjectionType.RESOURCE_EXHAUSTION: [
        {"level": "WARN",  "message": "Memory usage at 89% (7.1GB / 8GB) — approaching OOM threshold", "source": "resource-monitor"},
        {"level": "ERROR", "message": "OOMKilled: Worker process pid=4821 terminated by kernel", "source": "container-runtime"},
        {"level": "WARN",  "message": "CPU throttling detected: 94% utilization, 340ms scheduling delay", "source": "resource-monitor"},
        {"level": "WARN",  "message": "GC pause exceeded 500ms: Full GC took 1247ms, heap=7.8GB", "source": "jvm-monitor"},
        {"level": "ERROR", "message": "Request rejected: thread pool saturated (200/200 active threads)", "source": "request-handler"},
        {"level": "WARN",  "message": "Memory leak suspected: RSS grew 1.2GB in last 30 minutes", "source": "resource-monitor"},
        {"level": "INFO",  "message": "Auto-scaling triggered but new instances not yet healthy", "source": "orchestrator"},
    ],
    InjectionType.UNRECOVERABLE: [
        {"level": "ERROR", "message": "Connection refused: payment-gateway.external.com:443 — ECONNREFUSED", "source": "http-client"},
        {"level": "ERROR", "message": "Upstream dependency failure: PaymentGateway API returned HTTP 503", "source": "payment-handler"},
        {"level": "ERROR", "message": "Circuit breaker OPEN for payment-gateway: 47/50 requests failed in last 60s", "source": "circuit-breaker"},
        {"level": "WARN",  "message": "Fallback payment processor also unavailable: backup-gateway.com HTTP 502", "source": "payment-handler"},
        {"level": "ERROR", "message": "All payment processing paths exhausted — no healthy upstream", "source": "payment-handler"},
        {"level": "INFO",  "message": "No correlated deploy changes in last 24h — external dependency suspected", "source": "deploy-correlator"},
        {"level": "ERROR", "message": "StatusPage: payment-gateway.external.com reports 'Major Outage' since 14:32 UTC", "source": "status-monitor"},
    ],
    InjectionType.NONE: [
        {"level": "INFO", "message": "Health check passed: latency=44ms, error_rate=0.1%", "source": "health-checker"},
        {"level": "INFO", "message": "Request processed successfully in 38ms", "source": "api-gateway"},
        {"level": "DEBUG", "message": "Connection pool utilization: 8/50 connections active", "source": "connection-pool"},
    ],
}


class FakeLogStore:
    """
    Returns canned log lines based on the active injection type for a service.
    
    Usage:
        log_store = FakeLogStore(simulator)
        logs = log_store.get_logs("payment-processor", num_lines=20)
    """

    def __init__(self, metrics_simulator):
        self.simulator = metrics_simulator

    def sanitize_logs(self, message: str) -> str:
        """Sanitize log messages to prevent prompt injection."""
        dangerous_keywords = ["system:", "instruction:", "ignore previous", "drop table", "```", "<", ">", "|"]
        sanitized = message
        for kw in dangerous_keywords:
            # Escape the keyword so special regex chars like '|' are treated literally
            import re
            sanitized = re.sub(re.escape(kw), "[REDACTED]", sanitized, flags=re.IGNORECASE)
        return sanitized

    def get_logs(self, service_name: str, num_lines: int = 15) -> list[dict]:
        """
        Return recent log lines for a service.
        
        Logs are correlated to the service's active injection type,
        so the Diagnoser can use them to determine root cause.
        """
        svc = self.simulator.services.get(service_name)
        if not svc:
            return [{"level": "ERROR", "message": f"Service '{service_name}' not found", "source": "log-store", "timestamp": time.time()}]

        injection = svc.active_injection
        templates = LOG_TEMPLATES.get(injection, LOG_TEMPLATES[InjectionType.NONE])

        logs = []
        base_time = time.time()

        for i in range(num_lines):
            template = random.choice(templates)
            log_entry = {
                "timestamp": base_time - (num_lines - i) * random.uniform(0.5, 3.0),
                "service": service_name,
                "level": template["level"],
                "message": template["message"],
                "source": template["source"],
            }
            logs.append(log_entry)

        # Sort by timestamp
        logs.sort(key=lambda x: x["timestamp"])

        # Add counts summary for the Diagnoser
        error_count = sum(1 for log in logs if log["level"] == "ERROR")
        warn_count = sum(1 for log in logs if log["level"] == "WARN")

        return {
            "service": service_name,
            "log_lines": logs,
            "summary": {
                "total_lines": len(logs),
                "error_count": error_count,
                "warn_count": warn_count,
                "time_range_seconds": round(logs[-1]["timestamp"] - logs[0]["timestamp"], 1) if logs else 0,
            },
        }

    def get_log_summary(self, service_name: str) -> str:
        """Return a human-readable log summary for the Diagnoser agent's prompt."""
        data = self.get_logs(service_name, num_lines=20)
        lines = []
        lines.append(f"=== Logs for {service_name} (last {data['summary']['time_range_seconds']}s) ===")
        lines.append(f"Total: {data['summary']['total_lines']} lines, "
                      f"{data['summary']['error_count']} ERRORs, "
                      f"{data['summary']['warn_count']} WARNs")
        lines.append("")
        for log in data["log_lines"]:
            ts = time.strftime("%H:%M:%S", time.localtime(log["timestamp"]))
            safe_msg = self.sanitize_logs(log['message'])
            lines.append(f"[{ts}] [{log['level']:5s}] [{log['source']}] {safe_msg}")
        return "\n".join(lines)
