"""
FakeDeployHistory — Returns canned recent deploy/commit list.

Includes a "guilty" commit when the injection is a bad_deploy,
giving the Diagnoser agent something to correlate with log patterns.
"""

import time
import random
from .metrics import InjectionType


# Canned deploy entries — the "guilty" one is marked and only appears for bad_deploy
INNOCENT_DEPLOYS = [
    {
        "commit_hash": "e4f1a9c",
        "author": "dev-alice",
        "message": "chore: update logging format to structured JSON",
        "files_changed": ["src/utils/logger.py", "config/logging.yaml"],
        "minutes_ago": 180,
    },
    {
        "commit_hash": "b2d8e71",
        "author": "dev-bob",
        "message": "feat: add retry logic to inventory sync",
        "files_changed": ["src/services/inventory_sync.py", "tests/test_inventory.py"],
        "minutes_ago": 120,
    },
    {
        "commit_hash": "7c9f3d2",
        "author": "dev-diana",
        "message": "fix: correct timezone handling in billing reports",
        "files_changed": ["src/reports/billing.py"],
        "minutes_ago": 60,
    },
]

GUILTY_DEPLOY_BAD_INDEX = {
    "commit_hash": "a3f7b2d",
    "author": "dev-charlie",
    "message": "refactor: clean up legacy database migrations, remove unused indexes",
    "files_changed": [
        "migrations/005_cleanup.sql",
        "migrations/README.md",
    ],
    "minutes_ago": 8,
    "diff_summary": (
        "--- a/migrations/005_cleanup.sql\n"
        "+++ b/migrations/005_cleanup.sql\n"
        "@@ -1,4 +1,6 @@\n"
        " -- Cleanup legacy indexes that are no longer needed\n"
        "+DROP INDEX IF EXISTS idx_payments_transaction_id;\n"
        "+DROP INDEX IF EXISTS idx_payments_created_at;\n"
        " DROP INDEX IF EXISTS idx_legacy_audit_log;\n"
        " DROP INDEX IF EXISTS idx_deprecated_sessions;\n"
    ),
}


class FakeDeployHistory:
    """
    Returns canned deploy history for a service.
    
    When the active injection is BAD_DEPLOY, the deploy list includes
    a recent "guilty" commit that removed a critical database index.
    """

    def __init__(self, metrics_simulator):
        self.simulator = metrics_simulator

    def get_recent_deploys(self, service_name: str, limit: int = 5) -> dict:
        """
        Return recent deploys for a service.
        
        If the service has a BAD_DEPLOY injection active, includes
        the guilty commit that caused the outage.
        """
        svc = self.simulator.services.get(service_name)
        if not svc:
            return {"service": service_name, "deploys": [], "error": "Service not found"}

        now = time.time()
        deploys = []

        # If bad deploy injection is active, include the guilty commit
        if svc.active_injection == InjectionType.BAD_DEPLOY:
            guilty = GUILTY_DEPLOY_BAD_INDEX.copy()
            guilty["deployed_at"] = now - (guilty["minutes_ago"] * 60)
            guilty["is_suspect"] = False  # Don't label it — let the agent figure it out
            deploys.append(guilty)

        # Always include innocent deploys
        for deploy in INNOCENT_DEPLOYS:
            entry = deploy.copy()
            entry["deployed_at"] = now - (entry["minutes_ago"] * 60)
            deploys.append(entry)

        # Sort by deploy time (most recent first)
        deploys.sort(key=lambda x: x["deployed_at"], reverse=True)

        return {
            "service": service_name,
            "deploys": deploys[:limit],
            "total_deploys_24h": len(deploys),
        }

    def get_deploy_summary(self, service_name: str) -> str:
        """Return a human-readable deploy summary for the Diagnoser agent's prompt."""
        data = self.get_recent_deploys(service_name)
        lines = []
        lines.append(f"=== Recent Deploys for {service_name} (last 24h) ===")
        lines.append(f"Total: {data['total_deploys_24h']} deploys")
        lines.append("")

        for deploy in data["deploys"]:
            ago = deploy.get("minutes_ago", "?")
            lines.append(f"  [{deploy['commit_hash']}] {ago}min ago by {deploy['author']}")
            lines.append(f"    Message: {deploy['message']}")
            lines.append(f"    Files: {', '.join(deploy['files_changed'])}")
            if "diff_summary" in deploy:
                lines.append(f"    Diff:")
                for diff_line in deploy["diff_summary"].split("\n"):
                    lines.append(f"      {diff_line}")
            lines.append("")

        return "\n".join(lines)
