/**
 * NEXORA — Unified Operations Intelligence
 * Module: dashboard.js (Dashboard State & Domain Controller)
 *
 * Implements:
 * 1. Standard module definitions for Modules 1 through 6
 * 2. Real-time metric computations (4 Overview Cards)
 * 3. Pipeline step status synchronization
 * 4. In-memory message ring buffer (bounded to 150 items)
 * 5. Recent Alerts aggregation and empty states
 * 6. Audit & Assurance log management
 */

(function (window) {
  "use strict";

  const NEXORA_MODULES = [
    {
      id: "module-1",
      name: "Module 1 — Trusted Ingestion",
      subtext: "Optical framing & sensor telemetry"
    },
    {
      id: "module-2",
      name: "Module 2 — Unit Event Production",
      subtext: "Edge detection & tracking inferences"
    },
    {
      id: "module-3",
      name: "Module 3 — Domain Fusion",
      subtext: "Multi-sensor reasoning & threat alerts"
    },
    {
      id: "module-4",
      name: "Module 4 — Central Recommendation",
      subtext: "Course of action & policy alignment"
    },
    {
      id: "module-5",
      name: "Module 5 — Shared Operational Picture",
      subtext: "Human-in-the-loop decisions & tactical projection"
    },
    {
      id: "module-6",
      name: "Module 6 — Integration & Assurance",
      subtext: "NATS JetStream bus, schemas & verification"
    }
  ];

  class NexoraDashboard {
    constructor() {
      this.modules = NEXORA_MODULES;
      this.healthData = {};
      this.messages = [];
      this.alerts = [];
      this.auditLogs = [];
      this.maxBuffer = 150;
      this.totalIngested = 0;
      this.isBackendConnected = false;
      this.isDemoActive = false;
    }

    resetState() {
      this.healthData = {};
      this.messages = [];
      this.alerts = [];
      this.auditLogs = [];
      this.totalIngested = 0;
      this.renderAll();
    }

    setConnectionStatus(connected, isDemo = false) {
      this.isBackendConnected = connected;
      this.isDemoActive = isDemo;
      this.renderOverview();
      this.renderPipeline();
    }

    setHealthData(services) {
      this.healthData = services || {};
      this.renderOverview();
      this.renderModuleHealth();
      this.renderPipeline();
    }

    addMessage(envelope) {
      if (!envelope || !envelope.message_id) return;

      this.totalIngested++;
      this.messages.unshift(envelope);
      if (this.messages.length > this.maxBuffer) {
        this.messages.pop();
      }

      // If DomainAlert, add to alerts feed
      if (envelope.message_type === "DomainAlert") {
        this.alerts.unshift(envelope);
        if (this.alerts.length > 50) this.alerts.pop();
        this.renderAlerts();
      }

      // If ServiceHealth, update health map
      if (envelope.message_type === "ServiceHealth" && envelope.payload) {
        const sid = envelope.payload.service_id;
        if (sid) {
          this.healthData[sid] = {
            service_id: sid,
            state: envelope.payload.state || "Healthy",
            version: envelope.payload.version || "1.0.0",
            last_heartbeat: envelope.payload.checked_at || envelope.produced_at,
            age_seconds: 0.0
          };
          this.renderOverview();
          this.renderModuleHealth();
          this.renderPipeline();
        }
      }

      // If validation error, log to audit
      if (envelope.validation_status === "INVALID") {
        this.addAuditLog({
          type: "VALIDATION_FAILURE",
          message: `Envelope ${envelope.message_id} rejected by contract validator`,
          timestamp: envelope.produced_at,
          details: envelope.validation_error || "Unknown validation failure"
        });
      }

      this.renderOverview();
      this.renderActivityFeed();
    }

    addAuditLog(entry) {
      this.auditLogs.unshift({
        timestamp: entry.timestamp || new Date().toISOString(),
        type: entry.type || "INFO",
        message: entry.message || "",
        details: entry.details || ""
      });
      if (this.auditLogs.length > 100) this.auditLogs.pop();
      this.renderAuditLogs();
    }

    clearActivity() {
      this.messages = [];
      this.renderActivityFeed();
    }

    /* -------------------------------------------------------------------------
       View Renderers
       ------------------------------------------------------------------------- */

    renderOverview() {
      // 1. Overall System Status
      const elStatus = document.getElementById("metric-system-status");
      const elStatusSub = document.getElementById("metric-system-sub");
      if (elStatus) {
        if (this.isDemoActive) {
          elStatus.textContent = "Demo Active";
          elStatus.style.color = "var(--status-degraded)";
          if (elStatusSub) elStatusSub.textContent = "Synthetic test streams running";
        } else if (this.isBackendConnected) {
          elStatus.textContent = "Operational";
          elStatus.style.color = "var(--status-healthy)";
          if (elStatusSub) elStatusSub.textContent = "NATS JetStream bus synchronized";
        } else {
          elStatus.textContent = "Not Connected";
          elStatus.style.color = "var(--status-neutral)";
          if (elStatusSub) elStatusSub.textContent = "Backend listener offline";
        }
      }

      // 2. Healthy Modules Count
      let healthyCount = 0;
      this.modules.forEach((mod) => {
        const h = this.healthData[mod.id];
        if (h && (h.state === "healthy" || h.state === "Healthy")) {
          healthyCount++;
        }
      });

      const elHealthy = document.getElementById("metric-healthy-modules");
      const elHealthySub = document.getElementById("metric-healthy-sub");
      if (elHealthy) {
        elHealthy.textContent = `${healthyCount} / 6`;
        if (elHealthySub) {
          elHealthySub.textContent = healthyCount === 0
            ? "No confirmed heartbeats"
            : `${healthyCount} active heartbeats`;
        }
      }

      // 3. Active Services
      const elActive = document.getElementById("metric-active-services");
      if (elActive) {
        if (this.isDemoActive) {
          elActive.textContent = "6 Active (Demo)";
        } else if (this.isBackendConnected) {
          elActive.textContent = `${Object.keys(this.healthData).length || 1} Registered`;
        } else {
          elActive.textContent = "Unavailable";
        }
      }

      // 4. Recent Events Ingested
      const elEvents = document.getElementById("metric-recent-events");
      if (elEvents) {
        elEvents.textContent = `${this.totalIngested} Ingested`;
      }
    }

    renderModuleHealth() {
      const cardsHtml = this.modules
        .map((mod) => {
          const h = this.healthData[mod.id];
          return window.NexoraComponents.renderModuleCard(mod, h);
        })
        .join("");

      const overviewGrid = document.getElementById("overview-module-grid");
      if (overviewGrid) overviewGrid.innerHTML = cardsHtml;

      const fullGrid = document.getElementById("full-health-grid");
      if (fullGrid) fullGrid.innerHTML = cardsHtml;
    }

    renderPipeline() {
      [1, 2, 3, 4, 5].forEach((idx) => {
        const modId = `module-${idx}`;
        const badgeEl = document.getElementById(`pipe-badge-${idx}`);
        const stepEl = document.getElementById(`pipe-step-${idx}`);
        const h = this.healthData[modId];
        const status = h && h.state ? h.state : "Not Connected";

        if (badgeEl) {
          badgeEl.className = `status-pill ${this._getStatusClass(status)}`;
          badgeEl.innerHTML = `<span class="status-dot"></span>${window.NexoraComponents.escapeHtml(this._capitalize(status))}`;
        }
        if (stepEl) {
          stepEl.style.borderColor = (status === "healthy" || status === "Healthy")
            ? "var(--status-healthy-border)"
            : "var(--border-subtle)";
        }
      });

      // Module 6 shared infrastructure
      const busBadge = document.getElementById("pipe-bus-status");
      if (busBadge) {
        const h6 = this.healthData["module-6"];
        const busStatus = h6 && h6.state ? h6.state : (this.isBackendConnected ? "Healthy" : "Not Connected");
        busBadge.className = `status-pill ${this._getStatusClass(busStatus)}`;
        busBadge.innerHTML = `<span class="status-dot"></span>${window.NexoraComponents.escapeHtml(this._capitalize(busStatus))}`;
      }
    }

    renderActivityFeed() {
      const tbody = document.getElementById("activity-table-body");
      if (!tbody) return;

      if (this.messages.length === 0) {
        tbody.innerHTML = `
          <tr>
            <td colspan="6">
              <div class="empty-box">
                <span class="empty-title">No live events in current window.</span>
                <span class="empty-desc">Connect backend API or engage Demo Mode to observe live activity on NATS JetStream.</span>
              </div>
            </td>
          </tr>
        `;
        return;
      }

      tbody.innerHTML = this.messages
        .slice(0, 50)
        .map((msg) => window.NexoraComponents.renderActivityRow(msg))
        .join("");
    }

    renderAlerts() {
      const tbody = document.getElementById("overview-alerts-body");
      if (!tbody) return;

      if (this.alerts.length === 0) {
        tbody.innerHTML = `
          <tr>
            <td colspan="5">
              <div class="empty-box">
                <span class="empty-title">No active alerts.</span>
                <span class="empty-desc">Zero security alerts, perimeter breaches, or risk anomalies reported in current observation window.</span>
              </div>
            </td>
          </tr>
        `;
        return;
      }

      tbody.innerHTML = this.alerts
        .slice(0, 10)
        .map((alert) => window.NexoraComponents.renderAlertRow(alert))
        .join("");
    }

    renderRegistry(registryData) {
      const tbody = document.getElementById("registry-table-body");
      if (!tbody) return;

      const list = (registryData && registryData.messages) || window.STATIC_TOPIC_REGISTRY.messages;
      tbody.innerHTML = list.map((item) => window.NexoraComponents.renderRegistryRow(item)).join("");
    }

    renderAuditLogs() {
      const tbody = document.getElementById("audit-table-body");
      if (!tbody) return;

      if (this.auditLogs.length === 0) {
        tbody.innerHTML = `
          <tr>
            <td colspan="4">
              <div class="empty-box">
                <span class="empty-title">Audit Ledger Clean</span>
                <span class="empty-desc">Zero validation failures, schema rejections, or broker errors recorded.</span>
              </div>
            </td>
          </tr>
        `;
        return;
      }

      tbody.innerHTML = this.auditLogs
        .map((entry) => window.NexoraComponents.renderAuditRow(entry))
        .join("");
    }

    renderAll() {
      this.renderOverview();
      this.renderModuleHealth();
      this.renderPipeline();
      this.renderActivityFeed();
      this.renderAlerts();
      this.renderRegistry();
      this.renderAuditLogs();
    }

    _getStatusClass(status) {
      const s = String(status || "").toLowerCase();
      if (s === "healthy" || s === "operational") return "status-healthy";
      if (s === "degraded" || s === "warning") return "status-degraded";
      if (s === "unavailable" || s === "critical" || s === "unhealthy") return "status-critical";
      return "status-neutral";
    }

    _capitalize(str) {
      if (!str) return "Not Connected";
      return str.charAt(0).toUpperCase() + str.slice(1);
    }
  }

  // Export to global scope
  window.NexoraDashboard = NexoraDashboard;

})(window);
