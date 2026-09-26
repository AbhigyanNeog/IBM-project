/**
 * HIERARCHICAL AI SYSTEM — UNIFIED MONITORING DASHBOARD
 * Module: api.js (Frontend API Client & Demo Provider)
 *
 * Implements:
 * 1. Abstraction layer for planned backend REST endpoints (/api/overview, /api/health, etc.)
 * 2. Server-Sent Events (SSE) connector for /api/stream
 * 3. Graceful offline/disconnected state handling (no fake data silently substituted)
 * 4. Explicit Demo Mode provider strictly separated from live operational feeds
 * 5. Static contract registry fallback matching schemas/registry.json
 */

(function (window) {
  "use strict";

  // Base API configuration
  const API_CONFIG = {
    baseUrl: "",
    timeoutMs: 3000,
    streamEndpoint: "/api/stream",
    endpoints: {
      overview: "/api/overview",
      health: "/api/health",
      messages: "/api/messages",
      registry: "/api/registry",
      audit: "/api/audit"
    }
  };

  /**
   * Authoritative static Topic Registry derived from schemas/registry.json.
   * Guarantees that the Message Routing view remains functional offline
   * even when no backend HTTP server is running.
   */
  const STATIC_TOPIC_REGISTRY = {
    version: "v1",
    messages: [
      {
        message_type: "SourceFrame",
        subject: "hev.v1.source.frame",
        producer: "Module 1",
        consumers: ["Module 2", "Module 6"],
        schema_file: "v1/source_frame.json"
      },
      {
        message_type: "SourceHealth",
        subject: "hev.v1.source.health",
        producer: "Module 1",
        consumers: ["Module 3", "Module 5", "Module 6"],
        schema_file: "v1/source_health.json"
      },
      {
        message_type: "UnitEvent",
        subject: "hev.v1.unit.event",
        producer: "Module 2",
        consumers: ["Module 3", "Module 5", "Module 6"],
        schema_file: "v1/unit_event.json"
      },
      {
        message_type: "DomainAlert",
        subject: "hev.v1.domain.alert",
        producer: "Module 3",
        consumers: ["Module 4", "Module 5", "Module 6"],
        schema_file: "v1/domain_alert.json"
      },
      {
        message_type: "Recommendation",
        subject: "hev.v1.recommendation",
        producer: "Module 4",
        consumers: ["Module 5", "Module 6"],
        schema_file: "v1/recommendation.json"
      },
      {
        message_type: "ApprovalDecision",
        subject: "hev.v1.approval.decision",
        producer: "Module 5",
        consumers: ["Module 4", "Module 6"],
        schema_file: "v1/approval_decision.json"
      },
      {
        message_type: "DecisionStatus",
        subject: "hev.v1.decision.status",
        producer: "Module 4",
        consumers: ["Module 5", "Module 6"],
        schema_file: "v1/decision_status.json"
      },
      {
        message_type: "StateUpdate",
        subject: "hev.v1.state.update",
        producer: "Module 5 projector",
        consumers: ["Operator API", "God's Eye View clients"],
        schema_file: "v1/state_update.json"
      },
      {
        message_type: "ServiceHealth",
        subject: "hev.v1.service.health",
        producer: "every module",
        consumers: ["Module 6 health aggregator", "Module 5 status view"],
        schema_file: "v1/service_health.json"
      }
    ]
  };

  /**
   * Safe fetch with timeout
   */
  async function safeFetch(url, options = {}) {
    const controller = new AbortController();
    const timeoutId = setTimeout(() => controller.abort(), API_CONFIG.timeoutMs);
    try {
      const response = await fetch(url, {
        ...options,
        signal: controller.signal
      });
      clearTimeout(timeoutId);
      if (!response.ok) {
        throw new Error(`HTTP Error ${response.status}: ${response.statusText}`);
      }
      return await response.json();
    } catch (err) {
      clearTimeout(timeoutId);
      throw err;
    }
  }

  /**
   * Main API Client
   */
  class ApiClient {
    constructor() {
      this.isBackendConnected = false;
      this.eventSource = null;
      this.statusListeners = [];
    }

    onStatusChange(callback) {
      if (typeof callback === "function") {
        this.statusListeners.push(callback);
      }
    }

    _notifyStatus(connected, message = "") {
      if (this.isBackendConnected !== connected) {
        this.isBackendConnected = connected;
        this.statusListeners.forEach((cb) => cb(connected, message));
      }
    }

    async getOverview() {
      try {
        const data = await safeFetch(API_CONFIG.endpoints.overview);
        this._notifyStatus(true);
        return { success: true, data };
      } catch (err) {
        this._notifyStatus(false, err.message);
        return { success: false, error: err.message };
      }
    }

    async getHealth() {
      try {
        const data = await safeFetch(API_CONFIG.endpoints.health);
        this._notifyStatus(true);
        return { success: true, data };
      } catch (err) {
        this._notifyStatus(false, err.message);
        return { success: false, error: err.message };
      }
    }

    async getMessages(params = {}) {
      try {
        const query = new URLSearchParams(params).toString();
        const url = `${API_CONFIG.endpoints.messages}${query ? "?" + query : ""}`;
        const data = await safeFetch(url);
        this._notifyStatus(true);
        return { success: true, data };
      } catch (err) {
        this._notifyStatus(false, err.message);
        return { success: false, error: err.message };
      }
    }

    async getRegistry() {
      try {
        const data = await safeFetch(API_CONFIG.endpoints.registry);
        this._notifyStatus(true);
        return { success: true, data };
      } catch (err) {
        // Fallback gracefully to static frozen registry, but don't claim backend connected
        this._notifyStatus(false, err.message);
        return { success: true, data: STATIC_TOPIC_REGISTRY, isStaticFallback: true };
      }
    }

    async getAudit() {
      try {
        const data = await safeFetch(API_CONFIG.endpoints.audit);
        this._notifyStatus(true);
        return { success: true, data };
      } catch (err) {
        this._notifyStatus(false, err.message);
        return { success: false, error: err.message };
      }
    }

    connectStream(onMessage, onError) {
      if (this.eventSource) {
        this.eventSource.close();
      }

      try {
        this.eventSource = new EventSource(API_CONFIG.streamEndpoint);

        this.eventSource.onopen = () => {
          this._notifyStatus(true);
        };

        this.eventSource.onmessage = (event) => {
          try {
            const parsed = JSON.parse(event.data);
            if (typeof onMessage === "function") {
              onMessage(parsed);
            }
          } catch (e) {
            console.error("SSE JSON parse error:", e);
          }
        };

        this.eventSource.onerror = (err) => {
          this._notifyStatus(false, "SSE Connection Error");
          if (typeof onError === "function") {
            onError(err);
          }
        };
      } catch (err) {
        this._notifyStatus(false, err.message);
      }
    }

    closeStream() {
      if (this.eventSource) {
        this.eventSource.close();
        this.eventSource = null;
      }
    }
  }

  /**
   * Explicit Demo Data Generator
   * Used strictly when DEMO MODE is toggled ON by user.
   * Generates schema-valid payloads matching schemas/v1/*.json.
   */
  class DemoDataProvider {
    constructor() {
      this.seqCounter = 1;
      this.timerId = null;
    }

    generateSourceHealth() {
      const nowIso = new Date().toISOString();
      return {
        message_id: `msg-demo-sh-${Date.now()}-${this.seqCounter++}`,
        message_type: "SourceHealth",
        producer: "Module 1",
        run_id: "demo-synthetic-run",
        produced_at: nowIso,
        schema_version: "1.0.0",
        is_synthetic: true,
        validation_status: "VALID_SYNTHETIC",
        payload: {
          source_id: "camera-tabletop-01",
          status: "HEALTHY",
          fps: 29.97,
          dropped_frames: 0,
          checked_at: nowIso,
          details: { temperature_c: 42.1, sensor: "4k-optical" }
        }
      };
    }

    generateUnitEvent() {
      const classes = ["person", "vehicle", "box", "backpack", "laboratory_equipment"];
      const cls = classes[Math.floor(Math.random() * classes.length)];
      const nowIso = new Date().toISOString();
      return {
        message_id: `msg-demo-ue-${Date.now()}-${this.seqCounter++}`,
        message_type: "UnitEvent",
        producer: "Module 2",
        run_id: "demo-synthetic-run",
        produced_at: nowIso,
        schema_version: "1.0.0",
        is_synthetic: true,
        validation_status: "VALID_SYNTHETIC",
        payload: {
          event_id: `ue-${this.seqCounter}`,
          parent_frame_id: `sf-${this.seqCounter - 1}`,
          model_id: "yolov8-tabletop-v1",
          model_hash: "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
          class: cls,
          track_id: `trk-${100 + (this.seqCounter % 15)}`,
          confidence: parseFloat((0.82 + Math.random() * 0.17).toFixed(3)),
          region: {
            x: Math.floor(Math.random() * 800),
            y: Math.floor(Math.random() * 500),
            width: 140,
            height: 220
          },
          observed_at: nowIso
        }
      };
    }

    generateDomainAlert() {
      const levels = ["LOW", "MEDIUM", "HIGH", "CRITICAL"];
      const level = levels[Math.floor(Math.random() * levels.length)];
      const nowIso = new Date().toISOString();
      const validUntil = new Date(Date.now() + 60000).toISOString();
      return {
        message_id: `msg-demo-da-${Date.now()}-${this.seqCounter++}`,
        message_type: "DomainAlert",
        producer: "Module 3",
        run_id: "demo-synthetic-run",
        produced_at: nowIso,
        schema_version: "1.0.0",
        is_synthetic: true,
        validation_status: "VALID_SYNTHETIC",
        payload: {
          alert_id: `alert-synth-${Date.now()}`,
          supporting_event_ids: [`ue-${this.seqCounter}`],
          risk_level: level,
          confidence: 0.89,
          explanation: `Automated domain rule triggered: unauthorized ${level.toLowerCase()} risk entity in monitored zone.`,
          missing_evidence: ["secondary_lidar_feed"],
          valid_until: validUntil
        }
      };
    }

    generateRecommendation() {
      const nowIso = new Date().toISOString();
      const validUntil = new Date(Date.now() + 120000).toISOString();
      return {
        message_id: `msg-demo-rec-${Date.now()}-${this.seqCounter++}`,
        message_type: "Recommendation",
        producer: "Module 4",
        run_id: "demo-synthetic-run",
        produced_at: nowIso,
        schema_version: "1.0.0",
        is_synthetic: true,
        validation_status: "VALID_SYNTHETIC",
        payload: {
          recommendation_id: `rec-${Date.now()}`,
          alert_ids: [`alert-synth-${Date.now() - 5000}`],
          proposed_task: "Reroute patrol unit Alpha to inspect containment perimeter",
          rationale: "Mitigates persistent risk alert with minimal operational expenditure",
          evidence_hash: "sha256:4f4d1e60ac324ed02e8a652cf47a1f14040c510fc9cfa8216cd61f64c71c87fd",
          policy_version: "rulebook-2026.1",
          status: "PROPOSED",
          valid_until: validUntil
        }
      };
    }

    generateApprovalDecision() {
      const nowIso = new Date().toISOString();
      return {
        message_id: `msg-demo-dec-${Date.now()}-${this.seqCounter++}`,
        message_type: "ApprovalDecision",
        producer: "Module 5",
        run_id: "demo-synthetic-run",
        produced_at: nowIso,
        schema_version: "1.0.0",
        is_synthetic: true,
        validation_status: "VALID_SYNTHETIC",
        payload: {
          decision_id: `dec-${Date.now()}`,
          recommendation_id: `rec-${Date.now() - 3000}`,
          evidence_hash: "sha256:4f4d1e60ac324ed02e8a652cf47a1f14040c510fc9cfa8216cd61f64c71c87fd",
          operator_id: "operator-neog",
          role: "COMMANDER",
          decision: "APPROVED",
          reason: "Verified telemetry and concurred with containment response",
          signed_at: nowIso
        }
      };
    }

    generateDecisionStatus() {
      const nowIso = new Date().toISOString();
      return {
        message_id: `msg-demo-stat-${Date.now()}-${this.seqCounter++}`,
        message_type: "DecisionStatus",
        producer: "Module 4",
        run_id: "demo-synthetic-run",
        produced_at: nowIso,
        schema_version: "1.0.0",
        is_synthetic: true,
        validation_status: "VALID_SYNTHETIC",
        payload: {
          event_id: `dstat-${Date.now()}`,
          recommendation_id: `rec-${Date.now() - 6000}`,
          decision_id: `dec-${Date.now() - 3000}`,
          status: "EXECUTING",
          reason: "Dispatch command acknowledged by patrol unit controller",
          committed_at: nowIso,
          audit_ref: "audit-ledger-20260926-0042"
        }
      };
    }

    generateServiceHealth(serviceId) {
      const nowIso = new Date().toISOString();
      return {
        message_id: `msg-demo-hlth-${Date.now()}-${this.seqCounter++}`,
        message_type: "ServiceHealth",
        producer: serviceId,
        run_id: "demo-synthetic-run",
        produced_at: nowIso,
        schema_version: "1.0.0",
        is_synthetic: true,
        validation_status: "VALID_SYNTHETIC",
        payload: {
          service_id: serviceId,
          state: "healthy",
          version: "1.0.0",
          checked_at: nowIso,
          details: { memory_mb: 184, thread_pool_active: 4 },
          event_id: `sh-evt-${Date.now()}`
        }
      };
    }

    getDemoHealthSnapshot() {
      const now = new Date();
      return {
        summary: {
          healthy: 5,
          degraded: 1,
          unhealthy: 0,
          stale: 0,
          unknown: 0,
          total_services: 6
        },
        services: {
          "module-1": {
            service_id: "module-1",
            module_name: "Module 1: Data Acquisition",
            state: "healthy",
            version: "1.0.0",
            age_seconds: 2.1,
            last_heartbeat: new Date(now - 2100).toISOString(),
            details: "Cameras online (4/4), FPS 29.9, Synthetic Feed"
          },
          "module-2": {
            service_id: "module-2",
            module_name: "Module 2: Unit AI",
            state: "healthy",
            version: "1.0.0",
            age_seconds: 3.4,
            last_heartbeat: new Date(now - 3400).toISOString(),
            details: "YOLOv8 weights verified, tracking active"
          },
          "module-3": {
            service_id: "module-3",
            module_name: "Module 3: Domain Fusion & Risk",
            state: "healthy",
            version: "1.0.0",
            age_seconds: 1.8,
            last_heartbeat: new Date(now - 1800).toISOString(),
            details: "Rule engine v2026.1 loaded, 0 unhandled alerts"
          },
          "module-4": {
            service_id: "module-4",
            module_name: "Module 4: Recommendation & Human Approval",
            state: "degraded",
            version: "1.0.0",
            age_seconds: 5.2,
            last_heartbeat: new Date(now - 5200).toISOString(),
            details: "Secondary action planner lagging (+420ms)"
          },
          "module-5": {
            service_id: "module-5",
            module_name: "Module 5: Shared Operational Picture",
            state: "healthy",
            version: "1.0.0",
            age_seconds: 2.9,
            last_heartbeat: new Date(now - 2900).toISOString(),
            details: "God's Eye View projection buffer synchronized"
          },
          "module-6": {
            service_id: "module-6",
            module_name: "Module 6: Integration Bus & Assurance",
            state: "healthy",
            version: "1.0.0",
            age_seconds: 0.8,
            last_heartbeat: new Date(now - 800).toISOString(),
            details: "NATS JetStream active, Draft-07 validator operational"
          }
        }
      };
    }
  }

  // Export to global scope
  window.ApiClient = ApiClient;
  window.DemoDataProvider = DemoDataProvider;
  window.STATIC_TOPIC_REGISTRY = STATIC_TOPIC_REGISTRY;

})(window);
