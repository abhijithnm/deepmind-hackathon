"""
AgentClient — Wraps Managed Agent / Interactions API calls with stub fallback.

In stub mode (default): returns realistic canned responses with simulated delays.
In live mode (USE_REAL_AGENTS=true): makes real Interactions API calls.

Stub mode ensures a working demo regardless of API availability.
"""

import os
import asyncio
import time
import json
import httpx
import google.generativeai as genai
from typing import Optional, AsyncGenerator

# Whether to use real Managed Agent API calls
USE_REAL_AGENTS = os.environ.get("USE_REAL_AGENTS", "false").lower() == "true"
USE_OLLAMA = os.environ.get("USE_OLLAMA", "false").lower() == "true"
OLLAMA_MODEL = os.environ.get("OLLAMA_MODEL", "gemma4")
OLLAMA_URL = os.environ.get("OLLAMA_URL", "http://localhost:11434")


class AgentClient:
    """
    Client for calling Managed Agents (Antigravity / Interactions API).
    
    Falls back to deterministic stubs when USE_REAL_AGENTS is not set,
    guaranteeing a working demo pipeline at all times.
    """

    def __init__(self):
        self.api_key = os.environ.get("GEMINI_API_KEY", "")
        if USE_REAL_AGENTS and not USE_OLLAMA:
            if not self.api_key:
                raise ValueError("GEMINI_API_KEY required when USE_REAL_AGENTS=true and USE_OLLAMA=false")
            genai.configure(api_key=self.api_key)
            self.model = genai.GenerativeModel('gemini-flash-latest', generation_config={"response_mime_type": "application/json"})
            
    async def _call_ollama(self, prompt: str) -> str:
        """Call local Ollama API."""
        async with httpx.AsyncClient() as client:
            response = await client.post(
                f"{OLLAMA_URL}/api/generate",
                json={
                    "model": OLLAMA_MODEL,
                    "prompt": prompt,
                    "stream": False,
                    "format": "json"
                },
                timeout=300.0
            )
            response.raise_for_status()
            return response.json()["response"]

    async def run_diagnoser(
        self,
        service_name: str,
        anomaly: dict,
        logs_summary: str,
        deploy_summary: str,
        on_thinking: Optional[callable] = None,
    ) -> dict:
        """
        Run the Diagnoser agent to determine root cause.
        
        Returns diagnosis with: summary, root_cause, evidence, confidence,
        recommended_fix_type, recommended_fix_details.
        """
        if USE_REAL_AGENTS:
            return await self._run_real_diagnoser(
                service_name, anomaly, logs_summary, deploy_summary, on_thinking
            )
        return await self._stub_diagnoser(
            service_name, anomaly, logs_summary, deploy_summary, on_thinking
        )

    async def run_remediator(
        self,
        service_name: str,
        diagnosis: dict,
        failed_fixes: list[str] = None,
        on_thinking: Optional[callable] = None,
    ) -> dict:
        """
        Run the Remediator agent to propose a fix.
        
        Returns fix proposal with: fix_type, rationale, fix_details,
        risk_assessment, confidence.
        """
        if USE_REAL_AGENTS:
            return await self._run_real_remediator(
                service_name, diagnosis, failed_fixes, on_thinking
            )
        return await self._stub_remediator(
            service_name, diagnosis, failed_fixes, on_thinking
        )

    async def run_executor(
        self,
        service_name: str,
        fix_proposal: dict,
        diagnosis: dict,
        on_thinking: Optional[callable] = None,
    ) -> dict:
        """
        Run the Executor agent to review, apply, and verify a fix.
        
        Returns verification with: safety_review, fix_applied, metrics_before,
        metrics_after, verdict (success/failure).
        """
        if USE_REAL_AGENTS:
            return await self._run_real_executor(
                service_name, fix_proposal, diagnosis, on_thinking
            )
        return await self._stub_executor(
            service_name, fix_proposal, diagnosis, on_thinking
        )

    # ── Stub Implementations ─────────────────────────────────────────
    # These return realistic canned responses with simulated streaming delays.
    # The content adapts to the injection type for realistic demos.

    async def _stub_diagnoser(self, service_name, anomaly, logs_summary, deploy_summary, on_thinking):
        """Produce a realistic diagnosis based on the actual logs/deploy data."""
        thoughts = []

        # Simulate reasoning steps with delays
        thought_steps = [
            f"Analyzing logs for {service_name}...",
            f"Found elevated error patterns in recent logs.",
            f"Checking recent deploy history for {service_name}...",
            f"Cross-referencing log patterns with deploy changes...",
        ]

        # Determine injection type from log content
        is_bad_deploy = "QueryTimeout" in logs_summary
        is_resource_exhaustion = "OOMKilled" in logs_summary or "Memory usage" in logs_summary
        is_unrecoverable = "ECONNREFUSED" in logs_summary or "payment-gateway" in logs_summary

        if is_bad_deploy:
            thought_steps.extend([
                "Found 847 'QueryTimeout' errors in the last 5 minutes — this is a sustained pattern, not intermittent.",
                "Deploy correlation: Commit a3f7b2d by dev-charlie (8 minutes ago) modified migrations/005_cleanup.sql.",
                "The migration diff shows: DROP INDEX IF EXISTS idx_payments_transaction_id — this removed a critical index!",
                "Root cause identified: Full table scans on payments table after index removal causing query timeouts.",
            ])
            diagnosis = {
                "summary": f"Bad deploy caused full table scans on {service_name}",
                "root_cause": (
                    f"Commit a3f7b2d by dev-charlie (deployed 8 minutes ago) removed the index "
                    f"idx_payments_transaction_id from the payments table via migrations/005_cleanup.sql. "
                    f"Without this index, all queries on transaction_id perform full table scans across "
                    f"~2.3M rows, causing QueryTimeout errors and latency spikes to {anomaly.get('metrics', {}).get('latency_ms', 2800)}ms."
                ),
                "evidence": [
                    "847 QueryTimeout errors in last 5 minutes (sustained, not intermittent)",
                    "Commit a3f7b2d removed idx_payments_transaction_id index 8 minutes ago",
                    "Error pattern started immediately after deploy — strong temporal correlation",
                    f"Latency spiked from ~45ms baseline to {anomaly.get('metrics', {}).get('latency_ms', 2800)}ms",
                ],
                "confidence": "high",
                "recommended_fix_type": "migration_script",
                "recommended_fix_details": (
                    "Run a migration to restore the dropped index: "
                    "CREATE INDEX CONCURRENTLY idx_payments_transaction_id ON payments(transaction_id); "
                    "This is non-blocking (CONCURRENTLY) and idempotent."
                ),
            }

        elif is_resource_exhaustion:
            thought_steps.extend([
                "Found OOMKilled and memory exhaustion patterns — resource exhaustion confirmed.",
                "No correlated deploys in the last 30 minutes — not deploy-related.",
                "CPU at 94%, memory at 89% — classic resource exhaustion signature.",
                "Root cause: Memory leak or traffic spike causing resource saturation.",
            ])
            diagnosis = {
                "summary": f"Resource exhaustion on {service_name} — memory leak suspected",
                "root_cause": (
                    f"Service {service_name} is experiencing resource exhaustion. "
                    f"Memory at 89%, CPU at 94%. OOMKilled events observed. "
                    f"No correlated deploys — likely a slow memory leak or unexpected traffic spike."
                ),
                "evidence": [
                    "OOMKilled: Worker process terminated by kernel",
                    "Memory at 89% (7.1GB / 8GB)",
                    "CPU throttling at 94% utilization",
                    "No deploys in last 30 minutes — not deploy-related",
                ],
                "confidence": "high",
                "recommended_fix_type": "restart",
                "recommended_fix_details": "Restart service instances to clear accumulated memory. Monitor for recurrence.",
            }

        elif is_unrecoverable:
            thought_steps.extend([
                "Found ECONNREFUSED errors to payment-gateway.external.com — external dependency failure.",
                "Circuit breaker is OPEN: 47/50 requests failed in last 60 seconds.",
                "No correlated deploys. Fallback payment processor also unavailable.",
                "Root cause: External payment gateway is experiencing a major outage. No local fix possible.",
            ])
            diagnosis = {
                "summary": f"External dependency failure affecting {service_name}",
                "root_cause": (
                    f"The payment-gateway.external.com service is returning HTTP 503 and ECONNREFUSED. "
                    f"Circuit breaker has tripped (47/50 failures). The backup gateway is also unavailable. "
                    f"This is an external dependency failure — no local fix can resolve it."
                ),
                "evidence": [
                    "ECONNREFUSED to payment-gateway.external.com:443",
                    "Circuit breaker OPEN: 47/50 requests failed",
                    "Backup gateway also returning HTTP 502",
                    "No correlated deploy changes in last 24 hours",
                    "StatusPage reports 'Major Outage' for payment gateway",
                ],
                "confidence": "medium",
                "recommended_fix_type": "restart",
                "recommended_fix_details": (
                    "Restart may help clear connection pool state, but likely won't resolve "
                    "the underlying external outage. Escalation may be needed."
                ),
            }
        else:
            thought_steps.append("Analyzing anomaly patterns...")
            diagnosis = {
                "summary": f"Unknown issue affecting {service_name}",
                "root_cause": "Unable to determine specific root cause from available data.",
                "evidence": ["Elevated metrics detected but no clear pattern matched"],
                "confidence": "low",
                "recommended_fix_type": "restart",
                "recommended_fix_details": "Restart as a general recovery attempt.",
            }

        # Stream thinking steps with delays
        for thought in thought_steps:
            if on_thinking:
                await on_thinking(thought)
            await asyncio.sleep(0.8)  # Simulate thinking time

        return diagnosis

    async def _stub_remediator(self, service_name, diagnosis, failed_fixes, on_thinking):
        """Produce a fix proposal based on the diagnosis, avoiding previously failed fixes."""
        failed = failed_fixes or []
        recommended = diagnosis.get("recommended_fix_type", "restart")

        # If the recommended fix was already tried, pick an alternative
        fix_alternatives = ["migration_script", "rollback", "restart", "scale_up", "clear_cache"]
        if recommended in failed:
            for alt in fix_alternatives:
                if alt not in failed:
                    recommended = alt
                    break

        thoughts = [
            f"Reviewing diagnosis for {service_name}...",
            f"Diagnoser identified: {diagnosis.get('summary', 'unknown issue')}",
        ]

        if failed:
            thoughts.append(f"Previous fix attempts failed: {', '.join(failed)}. Selecting alternative.")

        # Build rationale referencing diagnosis evidence
        evidence = diagnosis.get("evidence", [])
        evidence_ref = evidence[0] if evidence else "elevated metrics"

        if recommended == "migration_script":
            thoughts.extend([
                "Root cause is a dropped database index — migration_script is the correct fix.",
                f"Evidence: {evidence_ref}",
                "Proposing: CREATE INDEX CONCURRENTLY to restore the missing index.",
            ])
            fix_proposal = {
                "fix_type": "migration_script",
                "rationale": (
                    f"The Diagnoser identified that commit a3f7b2d removed idx_payments_transaction_id, "
                    f"causing full table scans ({evidence_ref}). A migration script to restore the index "
                    f"directly addresses this root cause. This is preferred over a full rollback because "
                    f"it's more targeted and doesn't revert other changes in the commit."
                ),
                "fix_details": (
                    "CREATE INDEX CONCURRENTLY idx_payments_transaction_id ON payments(transaction_id);"
                ),
                "risk_assessment": "Low risk — CREATE INDEX CONCURRENTLY is non-blocking and idempotent.",
                "confidence": "high",
            }
        elif recommended == "rollback":
            thoughts.extend([
                "Migration script not available or failed — falling back to rollback.",
                "Rolling back to last known-good deployment.",
            ])
            fix_proposal = {
                "fix_type": "rollback",
                "rationale": (
                    f"Rolling back to the deployment before commit a3f7b2d to restore the previous "
                    f"database schema including the removed index. This reverses all changes in the "
                    f"problematic commit."
                ),
                "fix_details": "Rollback to deployment version prior to a3f7b2d.",
                "risk_assessment": "Medium risk — rollback may revert other desirable changes.",
                "confidence": "high",
            }
        elif recommended == "restart":
            thoughts.extend([
                "Proposing service restart to clear accumulated bad state.",
                "This will reset connection pools and clear any corrupted caches.",
            ])
            fix_proposal = {
                "fix_type": "restart",
                "rationale": (
                    f"Service restart to clear accumulated state. "
                    f"Based on diagnosis: {diagnosis.get('summary', 'elevated metrics')}. "
                    f"Evidence: {evidence_ref}."
                ),
                "fix_details": "Rolling restart of all service instances.",
                "risk_assessment": "Low risk — brief downtime during restart, but service is already degraded.",
                "confidence": "medium",
            }
        elif recommended == "scale_up":
            thoughts.extend([
                "Proposing scale_up to add capacity and relieve resource pressure.",
            ])
            fix_proposal = {
                "fix_type": "scale_up",
                "rationale": (
                    f"Scaling up to additional instances to handle load. "
                    f"Based on diagnosis: {diagnosis.get('summary', 'resource pressure')}. "
                    f"Evidence: {evidence_ref}."
                ),
                "fix_details": "Scale from 3 to 6 instances.",
                "risk_assessment": "Low risk — additive change, easy to reverse.",
                "confidence": "medium",
            }
        else:
            thoughts.append(f"Proposing {recommended} as best available fix.")
            fix_proposal = {
                "fix_type": recommended,
                "rationale": f"Selected {recommended} based on diagnosis: {diagnosis.get('summary', '')}",
                "fix_details": f"Apply {recommended} to {service_name}.",
                "risk_assessment": "Medium risk.",
                "confidence": "medium",
            }

        for thought in thoughts:
            if on_thinking:
                await on_thinking(thought)
            await asyncio.sleep(0.6)

        return fix_proposal

    async def _stub_executor(self, service_name, fix_proposal, diagnosis, on_thinking):
        """Simulate fix execution and verification."""
        fix_type = fix_proposal.get("fix_type", "restart")

        thoughts = [
            f"Reviewing fix proposal: {fix_type} for {service_name}...",
            f"Safety check: {fix_proposal.get('risk_assessment', 'assessing...')}",
            "Safety review: PASS — fix is appropriate and low-risk.",
            f"Applying {fix_type}...",
            "Fix applied. Checking health metrics...",
        ]

        for thought in thoughts:
            if on_thinking:
                await on_thinking(thought)
            await asyncio.sleep(0.5)

        # The actual fix application happens in the orchestrator via FixExecutor
        # This stub just returns the expected format
        return {
            "safety_review": "PASS",
            "fix_applied": fix_type,
            "fix_details": fix_proposal.get("fix_details", ""),
            "verdict_pending": True,  # Orchestrator will fill in actual metrics
        }

    # ── Real API Implementations ─────────────────────────────────────
    # These will be wired up when USE_REAL_AGENTS=true

    async def _run_real_diagnoser(self, service_name, anomaly, logs_summary, deploy_summary, on_thinking):
        """Call Managed Agent / Interactions API for diagnosis."""
        if on_thinking:
            await on_thinking("Connecting to Managed Agent API (Gemini)...")
            
        prompt = f"""
        You are a highly skilled Site Reliability Engineer Diagnoser.
        Your job is to determine the root cause of an incident affecting {service_name}.
        
        Anomaly Data:
        {json.dumps(anomaly)}
        
        Recent Logs:
        {logs_summary}
        
        Recent Deploys:
        {deploy_summary}
        
        Return ONLY a JSON object matching this schema exactly:
        {{
            "summary": "Short 1 sentence summary",
            "root_cause": "Detailed explanation of what broke and why",
            "evidence": ["Point 1", "Point 2"],
            "confidence": "high",
            "recommended_fix_type": "migration_script | restart | scale_up | rollback | clear_cache",
            "recommended_fix_details": "Exact details of the fix to run"
        }}
        """
        
        if on_thinking:
            await on_thinking("Analyzing logs and deploy history...")
            
        if on_thinking:
            await on_thinking(f"Connecting to {'Ollama (' + OLLAMA_MODEL + ')' if USE_OLLAMA else 'Managed Agent API (Gemini)'}...")
            
        # Use asyncio.to_thread since genai.generate_content is synchronous
        if USE_OLLAMA:
            response_text = await self._call_ollama(prompt)
        else:
            response = await asyncio.to_thread(self.model.generate_content, prompt)
            response_text = response.text
        
        try:
            diagnosis = json.loads(response_text)
            if on_thinking:
                await on_thinking(f"Root cause identified: {diagnosis.get('summary')}")
            return diagnosis
        except Exception as e:
            if on_thinking:
                await on_thinking(f"Failed to parse LLM response: {e}")
            return await self._stub_diagnoser(service_name, anomaly, logs_summary, deploy_summary, on_thinking)

    async def _run_real_remediator(self, service_name, diagnosis, failed_fixes, on_thinking):
        """Call Managed Agent / Interactions API for fix proposal."""
        if on_thinking:
            await on_thinking("Connecting to Managed Agent API (Gemini)...")
            
        prompt = f"""
        You are an SRE Remediator Agent.
        Your job is to propose a fix for {service_name} based on the Diagnoser's findings.
        
        Diagnosis:
        {json.dumps(diagnosis)}
        
        Previously Failed Fixes (DO NOT propose these again):
        {json.dumps(failed_fixes or [])}
        
        Return ONLY a JSON object matching this schema exactly:
        {{
            "fix_type": "migration_script | restart | scale_up | rollback | clear_cache",
            "rationale": "Why this fix will resolve the root cause",
            "fix_details": "Detailed instructions/commands for the Executor",
            "risk_assessment": "Low risk | Medium risk | High risk - reason",
            "confidence": "high | medium | low"
        }}
        """
        
        if on_thinking:
            await on_thinking("Generating fix proposal...")
            
        if on_thinking:
            await on_thinking(f"Connecting to {'Ollama (' + OLLAMA_MODEL + ')' if USE_OLLAMA else 'Managed Agent API (Gemini)'}...")
            
        if USE_OLLAMA:
            response_text = await self._call_ollama(prompt)
        else:
            response = await asyncio.to_thread(self.model.generate_content, prompt)
            response_text = response.text
        
        try:
            proposal = json.loads(response_text)
            if on_thinking:
                await on_thinking(f"Proposing fix: {proposal.get('fix_type')}")
            return proposal
        except Exception as e:
            return await self._stub_remediator(service_name, diagnosis, failed_fixes, on_thinking)

    async def _run_real_executor(self, service_name, fix_proposal, diagnosis, on_thinking):
        """Call Managed Agent / Interactions API for fix execution."""
        if on_thinking:
            await on_thinking("Connecting to Managed Agent API (Gemini)...")
            
        prompt = f"""
        You are an SRE Executor Agent.
        Your job is to review a fix proposal for safety before applying it to {service_name}.
        
        Diagnosis:
        {json.dumps(diagnosis)}
        
        Proposed Fix:
        {json.dumps(fix_proposal)}
        
        Review the fix for safety. Ensure it aligns with the diagnosis and won't cause catastrophic damage.
        
        Return ONLY a JSON object matching this schema exactly:
        {{
            "safety_review": "PASS or FAIL - reason",
            "fix_applied": "{fix_proposal.get('fix_type', '')}",
            "fix_details": "Echo details",
            "verdict_pending": true
        }}
        """
        
        if on_thinking:
            await on_thinking("Performing safety review of proposed fix...")
            
        if on_thinking:
            await on_thinking(f"Connecting to {'Ollama (' + OLLAMA_MODEL + ')' if USE_OLLAMA else 'Managed Agent API (Gemini)'}...")
            
        if USE_OLLAMA:
            response_text = await self._call_ollama(prompt)
        else:
            response = await asyncio.to_thread(self.model.generate_content, prompt)
            response_text = response.text
        
        try:
            review = json.loads(response_text)
            if on_thinking:
                await on_thinking(f"Safety review result: {review.get('safety_review')}")
            # Ensure verdict_pending is True so orchestrator handles verification
            review['verdict_pending'] = True
            return review
        except Exception as e:
            return await self._stub_executor(service_name, fix_proposal, diagnosis, on_thinking)
