/**
 * NEXORA — Unified Operations Intelligence
 * Module: components.js (Enterprise UI Renderers & Visual Helpers)
 *
 * Implements:
 * 1. Safe HTML encoding & escaping
 * 2. Enterprise status pill rendering (Healthy, Degraded, Unavailable, Not Connected)
 * 3. Compact module health card renderer (Modules 1 through 6)
 * 4. Activity feed table row renderer
 * 5. Recent alerts row renderer
 * 6. Message registry row renderer
 * 7. Audit log row renderer
 * 8. Empty state helper
 */

(function (window) {
  "use strict";

  function escapeHtml(str) {
    if (str === null || str === undefined) return "";
    return String(str)
      .replace(/&/g, "&amp;")
      .replace(/</g, "&lt;")
      .replace(/>/g, "&gt;")
      .replace(/"/g, "&quot;")
      .replace(/'/g, "&#039;");
  }

  function formatTimestamp(isoStr) {
    if (!isoStr) return "--:--:--";
    try {
      const d = new Date(isoStr);
      if (isNaN(d.getTime())) return String(isoStr);
      return d.toLocaleTimeString([], { hour12: false, hour: "2-digit", minute: "2-digit", second: "2-digit" });
    } catch {
      return String(isoStr);
    }
  }

  function renderStatusPill(status) {
    const s = String(status || "Not Connected").toLowerCase().trim();
    let pillClass = "status-neutral";
    let label = "Not Connected";

    if (s === "healthy" || s === "operational" || s === "valid" || s === "connected") {
      pillClass = "status-healthy";
      label = "Healthy";
    } else if (s === "degraded" || s === "warning" || s === "stale") {
      pillClass = "status-degraded";
      label = "Degraded";
    } else if (s === "unavailable" || s === "unhealthy" || s === "critical" || s === "error" || s === "failed") {
      pillClass = "status-critical";
      label = "Unavailable";
    } else {
      pillClass = "status-neutral";
      label = "Not Connected";
    }

    return `<span class="status-pill ${pillClass}"><span class="status-dot"></span>${escapeHtml(label)}</span>`;
  }

  /**
   * Render a compact Module Health Card (strictly per specification)
   * Shows only: Module name, Health status, Last heartbeat
   */
  function renderModuleCard(modDef, healthData) {
    const data = healthData || {};
    const status = data.state || "Not Connected";
    const lastHeartbeat = data.last_heartbeat
      ? `${formatTimestamp(data.last_heartbeat)} (${(data.age_seconds || 0).toFixed(1)}s ago)`
      : "No heartbeat received";

    return `
      <div class="module-card" id="card-${escapeHtml(modDef.id)}">
        <div class="module-card-header">
          <div>
            <h3 class="module-name">${escapeHtml(modDef.name)}</h3>
            <span class="module-sub">${escapeHtml(modDef.subtext)}</span>
          </div>
          ${renderStatusPill(status)}
        </div>
        <div class="module-meta-row">
          <span class="meta-label">Last Heartbeat</span>
          <span class="meta-val mono">${escapeHtml(lastHeartbeat)}</span>
        </div>
      </div>
    `;
  }

  /**
   * Render a row in the Live Activity Feed
   */
  function renderActivityRow(msg) {
    const isSynthetic = msg.is_synthetic || false;
    const statusPill = msg.validation_status === "INVALID"
      ? `<span class="status-pill status-critical"><span class="status-dot"></span>Invalid</span>`
      : isSynthetic
        ? `<span class="status-pill status-neutral"><span class="status-dot"></span>Demo Valid</span>`
        : `<span class="status-pill status-healthy"><span class="status-dot"></span>Valid</span>`;

    return `
      <tr data-msg-id="${escapeHtml(msg.message_id)}">
        <td class="mono">${formatTimestamp(msg.produced_at)}</td>
        <td><strong>${escapeHtml(msg.message_type)}</strong></td>
        <td>${escapeHtml(msg.producer)}</td>
        <td class="mono">${escapeHtml(msg.message_id.slice(0, 16))}...</td>
        <td>${statusPill}</td>
        <td>
          <button class="demo-toggle-btn" style="padding: 2px 6px; font-size: 11px;" onclick="window.nexoraApp.inspectMessage('${escapeHtml(msg.message_id)}')">
            Inspect
          </button>
        </td>
      </tr>
    `;
  }

  /**
   * Render a row in Recent Alerts
   */
  function renderAlertRow(alertMsg) {
    const payload = alertMsg.payload || {};
    const riskLevel = payload.risk_level || "MEDIUM";
    let pillClass = "status-degraded";
    if (riskLevel === "CRITICAL" || riskLevel === "HIGH") {
      pillClass = "status-critical";
    }

    return `
      <tr>
        <td class="mono"><strong>${escapeHtml(payload.alert_id || alertMsg.message_id)}</strong></td>
        <td>${escapeHtml(alertMsg.producer || "Module 3")}</td>
        <td><span class="status-pill ${pillClass}"><span class="status-dot"></span>${escapeHtml(riskLevel)}</span></td>
        <td>${escapeHtml(payload.explanation || "Domain alert triggered")}</td>
        <td class="mono">${formatTimestamp(alertMsg.produced_at)}</td>
      </tr>
    `;
  }

  /**
   * Render a row in Message Registry
   */
  function renderRegistryRow(contract) {
    const consumers = Array.isArray(contract.consumers) ? contract.consumers.join(", ") : String(contract.consumers);
    return `
      <tr>
        <td class="mono"><strong>${escapeHtml(contract.subject)}</strong></td>
        <td><span class="status-pill status-neutral">${escapeHtml(contract.message_type)}</span></td>
        <td>${escapeHtml(contract.producer)}</td>
        <td>${escapeHtml(consumers)}</td>
        <td class="mono">${escapeHtml(contract.schema_file)}</td>
      </tr>
    `;
  }

  /**
   * Render a row in Audit Logs
   */
  function renderAuditRow(entry) {
    const typePill = entry.type === "VALIDATION_FAILURE"
      ? `<span class="status-pill status-critical"><span class="status-dot"></span>Fail</span>`
      : `<span class="status-pill status-healthy"><span class="status-dot"></span>Info</span>`;

    return `
      <tr>
        <td class="mono">${formatTimestamp(entry.timestamp)}</td>
        <td>${typePill}</td>
        <td><strong>${escapeHtml(entry.message)}</strong></td>
        <td class="mono">${escapeHtml(entry.details)}</td>
      </tr>
    `;
  }

  // Export to global scope
  window.NexoraComponents = {
    escapeHtml,
    formatTimestamp,
    renderStatusPill,
    renderModuleCard,
    renderActivityRow,
    renderAlertRow,
    renderRegistryRow,
    renderAuditRow
  };

})(window);
