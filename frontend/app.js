/**
 * Incident Response Orchestrator — Frontend Application
 * 
 * Handles:
 * - SSE connection for real-time events
 * - Service health visualization with live metrics
 * - Agent activity log with color-coded entries
 * - Handoff payload visualization (JSON inspector)
 * - Post-mortem and escalation rendering
 * - Disruption trigger controls
 */

// ── Configuration ─────────────────────────────────────────────────
const API_BASE = window.location.origin;
const SSE_URL = `${API_BASE}/api/events`;

// ── State ─────────────────────────────────────────────────────────
let eventSource = null;
let services = {};
let activeIncidentId = null;
let isProcessing = false;

// ── DOM References ────────────────────────────────────────────────
const servicesGrid = document.getElementById('servicesGrid');
const servicesSubtitle = document.getElementById('servicesSubtitle');
const activityLog = document.getElementById('activityLog');
const emptyState = document.getElementById('emptyState');
const handoffContainer = document.getElementById('handoffContainer');
const handoffEmpty = document.getElementById('handoffEmpty');
const incidentStatus = document.getElementById('incidentStatus');
const incidentCard = document.getElementById('incidentCard');
const resultPanel = document.getElementById('resultPanel');
const resultContent = document.getElementById('resultContent');
const connectionStatus = document.getElementById('connectionStatus');
const targetService = document.getElementById('targetService');
const resetBtn = document.getElementById('resetBtn');

// Disruption buttons
const btnBadDeploy = document.getElementById('btnBadDeploy');
const btnResourceExhaustion = document.getElementById('btnResourceExhaustion');
const btnUnrecoverable = document.getElementById('btnUnrecoverable');

// ── SSE Connection ────────────────────────────────────────────────

function connectSSE() {
    if (eventSource) {
        eventSource.close();
    }

    eventSource = new EventSource(SSE_URL);

    eventSource.onopen = () => {
        connectionStatus.className = 'connection-status connected';
        connectionStatus.querySelector('.status-text').textContent = 'Connected';
    };

    eventSource.onmessage = (event) => {
        try {
            const data = JSON.parse(event.data);
            handleEvent(data);
        } catch (e) {
            console.error('Failed to parse SSE event:', e);
        }
    };

    eventSource.onerror = () => {
        connectionStatus.className = 'connection-status disconnected';
        connectionStatus.querySelector('.status-text').textContent = 'Disconnected';

        // Reconnect after 3 seconds
        setTimeout(connectSSE, 3000);
    };
}

// ── Event Router ──────────────────────────────────────────────────

function handleEvent(event) {
    const { event_type, data, incident_id, timestamp } = event;

    switch (event_type) {
        case 'metrics_update':
            updateServiceHealth(data);
            break;
        case 'incident_created':
            onIncidentCreated(data, incident_id);
            break;
        case 'agent_activated':
            onAgentActivated(data, timestamp);
            break;
        case 'agent_thinking':
            onAgentThinking(data, timestamp);
            break;
        case 'agent_tool_call':
            onAgentToolCall(data, timestamp);
            break;
        case 'agent_result':
            onAgentResult(data, timestamp);
            break;
        case 'handoff':
            onHandoff(data, timestamp);
            break;
        case 'fix_proposed':
            onFixProposed(data, timestamp);
            break;
        case 'fix_verified':
            onFixVerified(data, timestamp);
            break;
        case 'incident_resolved':
            onIncidentResolved(data, incident_id);
            break;
        case 'incident_escalated':
            onIncidentEscalated(data, incident_id);
            break;
        case 'system_message':
            onSystemMessage(data, timestamp);
            break;
    }
}

// ── Service Health ────────────────────────────────────────────────

function updateServiceHealth(snapshot) {
    if (!snapshot || !snapshot.services) return;

    services = snapshot.services;
    let hasCritical = false;
    let hasDegraded = false;

    Object.values(services).forEach(svc => {
        if (svc.status === 'critical') hasCritical = true;
        if (svc.status === 'degraded') hasDegraded = true;
    });

    // Update subtitle
    if (hasCritical) {
        servicesSubtitle.textContent = 'Incident in progress';
        servicesSubtitle.className = 'panel-subtitle has-incident';
    } else if (hasDegraded) {
        servicesSubtitle.textContent = 'Degraded performance detected';
        servicesSubtitle.className = 'panel-subtitle has-incident';
    } else {
        servicesSubtitle.textContent = 'All systems operational';
        servicesSubtitle.className = 'panel-subtitle';
    }

    renderServiceCards(services);
}

function renderServiceCards(services) {
    // Build or update cards
    const serviceNames = Object.keys(services);
    
    // Only rebuild if structure changed
    if (servicesGrid.children.length !== serviceNames.length) {
        servicesGrid.innerHTML = '';
        serviceNames.forEach(name => {
            const card = createServiceCard(name, services[name]);
            servicesGrid.appendChild(card);
        });
    } else {
        // Update existing cards
        serviceNames.forEach((name, i) => {
            updateServiceCard(servicesGrid.children[i], services[name]);
        });
    }
}

function createServiceCard(name, svc) {
    const card = document.createElement('div');
    card.className = `service-card ${svc.status}`;
    card.id = `service-${name}`;
    card.innerHTML = getServiceCardHTML(svc);
    return card;
}

function updateServiceCard(card, svc) {
    card.className = `service-card ${svc.status}`;
    card.innerHTML = getServiceCardHTML(svc);
}

function getServiceCardHTML(svc) {
    return `
        <div class="service-name">
            <span>${svc.name}</span>
            <span class="service-status-badge ${svc.status}">${svc.status}</span>
        </div>
        <div class="service-metrics">
            <div class="metric">
                <div class="metric-label">Error Rate</div>
                <div class="metric-value ${getMetricClass('error_rate', svc.error_rate)}">${svc.error_rate}%</div>
            </div>
            <div class="metric">
                <div class="metric-label">Latency</div>
                <div class="metric-value ${getMetricClass('latency', svc.latency_ms)}">${Math.round(svc.latency_ms)}ms</div>
            </div>
            <div class="metric">
                <div class="metric-label">CPU</div>
                <div class="metric-value ${getMetricClass('cpu', svc.cpu_pct)}">${svc.cpu_pct}%</div>
            </div>
        </div>
    `;
}

function getMetricClass(type, value) {
    switch (type) {
        case 'error_rate':
            return value > 20 ? 'alert' : value > 5 ? 'warn' : 'ok';
        case 'latency':
            return value > 1500 ? 'alert' : value > 500 ? 'warn' : 'ok';
        case 'cpu':
            return value > 85 ? 'alert' : value > 60 ? 'warn' : 'ok';
        default:
            return 'ok';
    }
}

// ── Activity Log ──────────────────────────────────────────────────

function addLogEntry(agent, message, type = 'info', timestamp = null) {
    // Remove empty state if present
    if (emptyState && emptyState.parentNode === activityLog) {
        activityLog.removeChild(emptyState);
    }

    const entry = document.createElement('div');
    entry.className = `log-entry ${type}`;

    const ts = timestamp ? new Date(timestamp * 1000) : new Date();
    const timeStr = ts.toLocaleTimeString('en-US', { 
        hour12: false, 
        hour: '2-digit', 
        minute: '2-digit', 
        second: '2-digit' 
    });

    const agentClass = agent.toLowerCase().replace(/\s+/g, '');

    entry.innerHTML = `
        <span class="log-timestamp">${timeStr}</span>
        <span class="log-agent-tag ${agentClass}">${agent}</span>
        <span class="log-message">${escapeHtml(message)}</span>
    `;

    activityLog.appendChild(entry);
    activityLog.scrollTop = activityLog.scrollHeight;
}

function addAgentActivatedBanner(agent, message) {
    if (emptyState && emptyState.parentNode === activityLog) {
        activityLog.removeChild(emptyState);
    }

    const banner = document.createElement('div');
    banner.className = `agent-active-indicator ${agent.toLowerCase()}`;
    banner.textContent = message;
    activityLog.appendChild(banner);
    activityLog.scrollTop = activityLog.scrollHeight;
}

// ── Event Handlers ────────────────────────────────────────────────

function onIncidentCreated(data, incidentId) {
    activeIncidentId = incidentId;
    isProcessing = true;
    setButtonsDisabled(true);

    // Show incident status
    incidentStatus.style.display = 'block';
    incidentCard.className = 'incident-card';
    incidentCard.innerHTML = `
        <div class="incident-id">${incidentId}</div>
        <div class="incident-state">DETECTED — ${data.service}</div>
    `;

    // Clear previous handoffs and results
    handoffContainer.innerHTML = `<div class="empty-state" id="handoffEmpty">
        <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" width="40" height="40" aria-hidden="true">
            <polyline points="15 14 20 9 15 4"/>
            <path d="M4 20v-7a4 4 0 0 1 4-4h12"/>
        </svg>
        <p>Agent handoffs will appear here</p>
        <p class="empty-sub">Watch structured data flow between agents</p>
    </div>`;
    resultPanel.style.display = 'none';

    addLogEntry('System', `Incident ${incidentId} created for ${data.service} — severity: ${data.anomaly?.severity || 'high'}`, 'info');
}

function onAgentActivated(data, timestamp) {
    addAgentActivatedBanner(data.agent, data.message);
    updateIncidentState(data.agent);
}

function onAgentThinking(data, timestamp) {
    addLogEntry(data.agent, data.thought, 'thinking', timestamp);
}

function onAgentToolCall(data, timestamp) {
    const argsStr = data.arguments ? JSON.stringify(data.arguments) : '';
    addLogEntry(data.agent, `→ ${data.tool}(${argsStr})`, 'tool-call', timestamp);
}

function onAgentResult(data, timestamp) {
    const summary = data.result?.summary || data.result?.fix_type || data.result?.verdict || 'Complete';
    addLogEntry(data.agent, `Result: ${summary}`, 'result', timestamp);
}

function onHandoff(data, timestamp) {
    // Add to activity log
    addLogEntry(
        'System',
        `Handoff: ${formatAgentName(data.from)} → ${formatAgentName(data.to)}`,
        'handoff-entry',
        timestamp
    );

    // Add to handoff inspector
    addHandoffCard(data);
}

function onFixProposed(data, timestamp) {
    addLogEntry('Remediator', `Proposed fix: ${data.fix_type} — ${data.rationale.substring(0, 100)}...`, 'result', timestamp);
}

function onFixVerified(data, timestamp) {
    if (data.success) {
        addLogEntry('Executor', `Verification PASSED — all metrics recovered`, 'result', timestamp);
    } else {
        addLogEntry('Executor', `Verification FAILED — metrics still elevated`, 'error', timestamp);
    }
}

function onIncidentResolved(data, incidentId) {
    isProcessing = false;
    setButtonsDisabled(false);

    // Update incident card
    incidentCard.className = 'incident-card resolved';
    incidentCard.innerHTML = `
        <div class="incident-id">${incidentId}</div>
        <div class="incident-state" style="color: var(--healthy);">RESOLVED</div>
    `;

    addLogEntry('System', `Incident ${incidentId} RESOLVED — service recovered`, 'result');

    // Render post-mortem
    renderPostMortem(data);
}

function onIncidentEscalated(data, incidentId) {
    isProcessing = false;
    setButtonsDisabled(false);

    // Update incident card
    incidentCard.className = 'incident-card escalated';
    incidentCard.innerHTML = `
        <div class="incident-id">${incidentId}</div>
        <div class="incident-state" style="color: #a855f7;">ESCALATED — Human Required</div>
    `;

    addLogEntry('System', `Incident ${incidentId} ESCALATED — automated fixes exhausted`, 'error');

    // Render escalation summary
    renderEscalation(data);
}

function onSystemMessage(data, timestamp) {
    addLogEntry('System', data.message, 'info', timestamp);
}

// ── Handoff Visualizer ────────────────────────────────────────────

function addHandoffCard(data) {
    // Remove empty state
    const empty = document.getElementById('handoffEmpty');
    if (empty) empty.remove();

    const card = document.createElement('div');
    card.className = 'handoff-card';

    const fromColor = getAgentColor(data.from);
    const toColor = getAgentColor(data.to);

    card.innerHTML = `
        <div class="handoff-header">
            <span style="color: ${fromColor}">${formatAgentName(data.from)}</span>
            <span class="handoff-arrow">→</span>
            <span style="color: ${toColor}">${formatAgentName(data.to)}</span>
        </div>
        <div class="handoff-body">
            <div class="handoff-json">${syntaxHighlightJSON(JSON.stringify(data.payload, null, 2))}</div>
        </div>
    `;

    handoffContainer.appendChild(card);
    handoffContainer.scrollTop = handoffContainer.scrollHeight;
}

// ── Post-Mortem Rendering ─────────────────────────────────────────

function renderPostMortem(data) {
    resultPanel.style.display = 'block';

    let timelineHTML = '';
    if (data.timeline) {
        timelineHTML = `
            <div class="result-section">
                <div class="result-section-title">Timeline</div>
                <ul class="result-timeline">
                    ${data.timeline.map(t => `
                        <li>${t.event} <span class="elapsed">${t.elapsed}</span></li>
                    `).join('')}
                </ul>
            </div>
        `;
    }

    resultContent.innerHTML = `
        <div class="result-card resolved">
            <div class="result-title">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18">
                    <path d="M22 11.08V12a10 10 0 1 1-5.93-9.14"/>
                    <polyline points="22 4 12 14.01 9 11.01"/>
                </svg>
                Incident Resolved — Post-Mortem
            </div>
            <div class="result-section">
                <div class="result-section-title">Root Cause</div>
                <div class="result-section-content">${escapeHtml(data.root_cause || 'Unknown')}</div>
            </div>
            <div class="result-section">
                <div class="result-section-title">Fix Applied</div>
                <div class="result-section-content"><strong>${data.fix_applied || 'none'}</strong> — ${escapeHtml(data.fix_rationale || '')}</div>
            </div>
            <div class="result-section">
                <div class="result-section-title">Duration</div>
                <div class="result-section-content">${data.duration_seconds || 0}s (${data.attempts || 1} attempt${data.attempts !== 1 ? 's' : ''})</div>
            </div>
            ${timelineHTML}
            <div class="result-section">
                <div class="result-section-title">Verification</div>
                <div class="result-section-content" style="color: var(--healthy);">${data.verification || 'PASSED'}</div>
            </div>
        </div>
    `;

    resultPanel.scrollTop = 0;
}

function renderEscalation(data) {
    resultPanel.style.display = 'block';

    let fixesHTML = '';
    if (data.attempted_fixes && data.attempted_fixes.length > 0) {
        fixesHTML = `
            <div class="result-section">
                <div class="result-section-title">Attempted Fixes (All Failed)</div>
                <ul class="attempted-fixes">
                    ${data.attempted_fixes.map(f => `
                        <li><strong>${f.fix_type}</strong> — ${escapeHtml(f.rationale || f.result || '')}</li>
                    `).join('')}
                </ul>
            </div>
        `;
    }

    resultContent.innerHTML = `
        <div class="result-card escalated">
            <div class="result-title">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" width="18" height="18">
                    <path d="M10.29 3.86L1.82 18a2 2 0 0 0 1.71 3h16.94a2 2 0 0 0 1.71-3L13.71 3.86a2 2 0 0 0-3.42 0z"/>
                    <line x1="12" y1="9" x2="12" y2="13"/><line x1="12" y1="17" x2="12.01" y2="17"/>
                </svg>
                Escalation — Human Intervention Required
            </div>
            <div class="result-section">
                <div class="result-section-title">Severity</div>
                <div class="result-section-content" style="color: var(--critical); font-weight: 700;">${data.severity || 'HIGH'}</div>
            </div>
            <div class="result-section">
                <div class="result-section-title">Root Cause Hypothesis</div>
                <div class="result-section-content">${escapeHtml(data.root_cause_hypothesis || data.root_cause_detail || 'Unknown')}</div>
            </div>
            <div class="result-section">
                <div class="result-section-title">Confidence</div>
                <div class="result-section-content">${data.confidence || 'low'}</div>
            </div>
            ${fixesHTML}
            <div class="result-section">
                <div class="result-section-title">Recommendation</div>
                <div class="result-section-content">${escapeHtml(data.recommendation || 'Human investigation required.')}</div>
            </div>
        </div>
    `;

    resultPanel.scrollTop = 0;
}

// ── Disruption Controls ───────────────────────────────────────────

async function triggerDisruption(disruption) {
    if (isProcessing) return;

    const service = targetService.value;
    isProcessing = true;
    setButtonsDisabled(true);

    // Clear previous activity
    activityLog.innerHTML = '';
    handoffContainer.innerHTML = '';
    resultPanel.style.display = 'none';

    try {
        const response = await fetch(`${API_BASE}/api/incident/trigger?service=${service}&disruption=${disruption}`, {
            method: 'POST',
        });

        if (!response.ok) {
            const err = await response.json();
            addLogEntry('System', `Error: ${err.error || 'Failed to trigger incident'}`, 'error');
            isProcessing = false;
            setButtonsDisabled(false);
        }
    } catch (e) {
        addLogEntry('System', `Connection error: ${e.message}`, 'error');
        isProcessing = false;
        setButtonsDisabled(false);
    }
}

async function resetSystem() {
    try {
        await fetch(`${API_BASE}/api/reset`, { method: 'POST' });
        
        // Clear UI
        activityLog.innerHTML = `
            <div class="empty-state" id="emptyState">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" width="48" height="48" aria-hidden="true">
                    <path d="M12 22s8-4 8-10V5l-8-3-8 3v7c0 6 8 10 8 10z"/>
                </svg>
                <p>Waiting for incident...</p>
                <p class="empty-sub">Trigger a disruption to see agents collaborate in real-time</p>
            </div>
        `;
        handoffContainer.innerHTML = `
            <div class="empty-state" id="handoffEmpty">
                <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.5" width="40" height="40" aria-hidden="true">
                    <polyline points="15 14 20 9 15 4"/>
                    <path d="M4 20v-7a4 4 0 0 1 4-4h12"/>
                </svg>
                <p>Agent handoffs will appear here</p>
                <p class="empty-sub">Watch structured data flow between agents</p>
            </div>
        `;
        resultPanel.style.display = 'none';
        incidentStatus.style.display = 'none';
        activeIncidentId = null;
        isProcessing = false;
        setButtonsDisabled(false);
    } catch (e) {
        console.error('Reset failed:', e);
    }
}

// ── Helpers ───────────────────────────────────────────────────────

function setButtonsDisabled(disabled) {
    btnBadDeploy.disabled = disabled;
    btnResourceExhaustion.disabled = disabled;
    btnUnrecoverable.disabled = disabled;
}

function updateIncidentState(agentRole) {
    if (!incidentCard) return;
    const stateMap = {
        'diagnoser': 'DIAGNOSING',
        'remediator': 'REMEDIATING',
        'executor': 'VERIFYING',
    };
    const state = stateMap[agentRole] || agentRole.toUpperCase();
    const stateEl = incidentCard.querySelector('.incident-state');
    if (stateEl) {
        stateEl.textContent = state;
    }
}

function formatAgentName(role) {
    const names = {
        'diagnoser': 'Diagnoser',
        'remediator': 'Remediator',
        'executor': 'Executor',
        'orchestrator': 'Orchestrator',
    };
    return names[role] || role;
}

function getAgentColor(role) {
    const colors = {
        'diagnoser': 'var(--agent-diagnoser)',
        'remediator': 'var(--agent-remediator)',
        'executor': 'var(--agent-executor)',
        'orchestrator': 'var(--agent-orchestrator)',
    };
    return colors[role] || 'var(--text-secondary)';
}

function escapeHtml(str) {
    if (!str) return '';
    const div = document.createElement('div');
    div.textContent = str;
    return div.innerHTML;
}

function syntaxHighlightJSON(json) {
    if (!json) return '';
    return json.replace(
        /("(\\u[a-zA-Z0-9]{4}|\\[^u]|[^\\"])*"(\s*:)?|\b(true|false|null)\b|-?\d+(?:\.\d*)?(?:[eE][+\-]?\d+)?)/g,
        function (match) {
            let cls = 'json-number';
            if (/^"/.test(match)) {
                if (/:$/.test(match)) {
                    cls = 'json-key';
                    // Remove the colon from the match for display, add it back unstyled
                    return `<span class="${cls}">${escapeHtml(match.slice(0, -1))}</span>:`;
                } else {
                    cls = 'json-string';
                }
            } else if (/true|false/.test(match)) {
                cls = 'json-boolean';
            } else if (/null/.test(match)) {
                cls = 'json-null';
            }
            return `<span class="${cls}">${escapeHtml(match)}</span>`;
        }
    );
}

// ── Event Listeners ───────────────────────────────────────────────

btnBadDeploy.addEventListener('click', () => triggerDisruption('bad_deploy'));
btnResourceExhaustion.addEventListener('click', () => triggerDisruption('resource_exhaustion'));
btnUnrecoverable.addEventListener('click', () => triggerDisruption('unrecoverable'));
resetBtn.addEventListener('click', resetSystem);

// Keyboard support for buttons
[btnBadDeploy, btnResourceExhaustion, btnUnrecoverable, resetBtn].forEach(btn => {
    btn.addEventListener('keydown', (e) => {
        if (e.key === 'Enter' || e.key === ' ') {
            e.preventDefault();
            btn.click();
        }
    });
});

// ── Initialize ────────────────────────────────────────────────────

connectSSE();
