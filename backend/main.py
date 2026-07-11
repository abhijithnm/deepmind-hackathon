"""
Incident Response Orchestrator — FastAPI Backend

Provides:
- SSE streaming endpoint for live agent activity
- REST endpoints for triggering disruptions and querying state
- Periodic metrics updates via SSE
- Static file serving for the frontend
"""

import asyncio
import json
import time
import os
from contextlib import asynccontextmanager

from dotenv import load_dotenv
load_dotenv()

from fastapi import FastAPI, Request, Query
from fastapi.responses import StreamingResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles

from simulator.metrics import MetricsSimulator
from simulator.logs import FakeLogStore
from simulator.deploys import FakeDeployHistory
from simulator.fixer import FixExecutor
from agents.client import AgentClient
from agents.orchestrator import IncidentOrchestrator
from events import metrics_update, system_message


# ── Application State ─────────────────────────────────────────────

simulator = MetricsSimulator()
log_store = FakeLogStore(simulator)
deploy_store = FakeDeployHistory(simulator)
fix_executor = FixExecutor(simulator)
agent_client = AgentClient()
orchestrator = IncidentOrchestrator(
    simulator=simulator,
    log_store=log_store,
    deploy_store=deploy_store,
    fix_executor=fix_executor,
    agent_client=agent_client,
)

# Track all connected SSE clients
sse_clients: list[asyncio.Queue] = []


async def broadcast_event(event_data: dict):
    """Send an event to all connected SSE clients."""
    msg = f"data: {json.dumps(event_data)}\n\n"
    disconnected = []
    for i, queue in enumerate(sse_clients):
        try:
            await queue.put(msg)
        except Exception:
            disconnected.append(i)
    # Clean up disconnected clients
    for i in reversed(disconnected):
        sse_clients.pop(i)


async def metrics_ticker():
    """Periodically tick the simulator and broadcast metrics updates."""
    while True:
        await asyncio.sleep(1)
        simulator.tick()
        snapshot = simulator.get_snapshot()
        event = metrics_update(snapshot)
        payload = {
            "event_type": event.event_type,
            "timestamp": event.timestamp,
            "incident_id": event.incident_id,
            "data": event.data,
        }
        await broadcast_event(payload)


async def orchestrator_event_forwarder():
    """Forward orchestrator events to all SSE clients."""
    while True:
        try:
            event = await asyncio.wait_for(orchestrator.get_event(), timeout=0.5)
            payload = {
                "event_type": event.event_type,
                "timestamp": event.timestamp,
                "incident_id": event.incident_id,
                "data": event.data,
            }
            await broadcast_event(payload)
        except asyncio.TimeoutError:
            continue
        except Exception:
            await asyncio.sleep(0.1)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Start background tasks on startup, clean up on shutdown."""
    ticker_task = asyncio.create_task(metrics_ticker())
    forwarder_task = asyncio.create_task(orchestrator_event_forwarder())
    yield
    ticker_task.cancel()
    forwarder_task.cancel()


# ── FastAPI App ───────────────────────────────────────────────────

app = FastAPI(
    title="Incident Response Orchestrator",
    description="Multi-agent autonomous incident response system",
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],  # For hackathon demo — restrict in production
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ── SSE Streaming Endpoint ────────────────────────────────────────

@app.get("/api/events")
async def event_stream(request: Request):
    """
    Server-Sent Events stream for real-time agent activity.
    
    Frontend connects here and receives:
    - Periodic metrics updates (every 1s)
    - Agent thinking/tool-call/result events
    - Handoff payloads between agents
    - Incident resolution/escalation events
    """
    client_queue = asyncio.Queue()
    sse_clients.append(client_queue)

    async def generate():
        try:
            # Send initial metrics snapshot
            snapshot = simulator.get_snapshot()
            initial = {
                "event_type": "metrics_update",
                "timestamp": time.time(),
                "incident_id": None,
                "data": snapshot,
            }
            yield f"data: {json.dumps(initial)}\n\n"

            # Stream events as they come
            while True:
                if await request.is_disconnected():
                    break
                try:
                    msg = await asyncio.wait_for(client_queue.get(), timeout=30)
                    yield msg
                except asyncio.TimeoutError:
                    # Send keepalive comment
                    yield ": keepalive\n\n"
        finally:
            if client_queue in sse_clients:
                sse_clients.remove(client_queue)

    return StreamingResponse(
        generate(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


# ── REST Endpoints ────────────────────────────────────────────────

@app.get("/api/metrics")
async def get_metrics():
    """Get current metrics snapshot for all services."""
    return simulator.get_snapshot()


@app.get("/api/incident")
async def get_incident():
    """Get current incident status."""
    status = orchestrator.get_incident_status()
    if status:
        return status
    return {"status": "idle", "message": "No active incident"}


@app.post("/api/incident/trigger")
async def trigger_incident(
    service: str = Query(default="payment-processor", description="Target service"),
    disruption: str = Query(default="bad_deploy", description="Disruption type: bad_deploy, resource_exhaustion, unrecoverable"),
):
    """
    Trigger a simulated incident.
    
    Valid services: payment-processor, auth-service, inventory-service
    Valid disruptions: bad_deploy, resource_exhaustion, unrecoverable
    """
    # Input validation
    valid_services = list(simulator.services.keys())
    valid_disruptions = ["bad_deploy", "resource_exhaustion", "unrecoverable"]

    if service not in valid_services:
        return JSONResponse(
            status_code=400,
            content={"error": f"Invalid service. Valid: {valid_services}"},
        )

    if disruption not in valid_disruptions:
        return JSONResponse(
            status_code=400,
            content={"error": f"Invalid disruption. Valid: {valid_disruptions}"},
        )

    incident_id = await orchestrator.trigger_incident(service, disruption)

    if incident_id:
        return {"incident_id": incident_id, "service": service, "disruption": disruption}
    return JSONResponse(
        status_code=409,
        content={"error": "An incident is already being processed"},
    )


@app.post("/api/reset")
async def reset_system():
    """Reset all services and clear active incident."""
    orchestrator.reset()
    return {"status": "reset", "message": "All services reset to healthy"}

@app.post("/api/incident/approve")
async def approve_incident(
    incident_id: str = Query(..., description="ID of the incident to approve")
):
    """Approve a pending high-risk fix."""
    success = orchestrator.approve_fix(incident_id)
    if success:
        return {"status": "approved", "message": f"Fix approved for incident {incident_id}"}
    return JSONResponse(
        status_code=400,
        content={"error": "Incident not found or not awaiting approval"},
    )


# ── Serve Frontend ────────────────────────────────────────────────

frontend_path = os.path.join(os.path.dirname(__file__), "..", "frontend")
if os.path.exists(frontend_path):
    app.mount("/", StaticFiles(directory=frontend_path, html=True), name="frontend")


# ── Entry Point ───────────────────────────────────────────────────

if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
