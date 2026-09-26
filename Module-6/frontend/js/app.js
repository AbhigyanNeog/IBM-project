/**
 * NEXORA — Unified Operations Intelligence
 * Module: app.js (Main Application Orchestrator & Theme Management)
 *
 * Implements:
 * 1. Enterprise Light / Dark theme toggle with localStorage persistence & OS detection
 * 2. 5-section sidebar navigation switcher with page title updates
 * 3. Graceful backend API connection check (strictly avoids fabricating fake live data)
 * 4. Dedicated Demo Mode toggle with persistent visual indicators and synthetic streams
 * 5. Message envelope modal inspection
 */

(function (window) {
  "use strict";

  class NexoraApp {
    constructor() {
      this.api = new window.ApiClient();
      this.demo = new window.DemoDataProvider();
      this.dashboard = new window.NexoraDashboard();

      this.currentTheme = "dark";
      this.isDemoActive = false;
      this.demoTimerId = null;
      this.activeView = "overview";
    }

    init() {
      // 1. Initialize Theme (OS preference + localStorage)
      this.initTheme();

      // 2. Initial Dashboard State Render
      this.dashboard.renderAll();

      // 3. Setup Navigation & Controls
      this.setupNavigation();
      this.setupThemeToggle();
      this.setupDemoToggle();
      this.setupModal();

      // 4. Check Backend API Connection
      this.checkBackend();

      console.log("NEXORA — Unified Operations Intelligence Dashboard Ready.");
    }

    /* -------------------------------------------------------------------------
       Theme Management (Light / Dark with LocalStorage & OS Preference)
       ------------------------------------------------------------------------- */

    initTheme() {
      const savedTheme = localStorage.getItem("nexora_theme");
      if (savedTheme === "light" || savedTheme === "dark") {
        this.currentTheme = savedTheme;
      } else {
        const prefersDark = window.matchMedia && window.matchMedia("(prefers-color-scheme: dark)").matches;
        this.currentTheme = prefersDark ? "dark" : "light";
      }
      this.applyTheme(this.currentTheme);
    }

    applyTheme(theme) {
      this.currentTheme = theme;
      document.documentElement.setAttribute("data-theme", theme);
      localStorage.setItem("nexora_theme", theme);

      const sunIcon = document.getElementById("theme-icon-sun");
      const moonIcon = document.getElementById("theme-icon-moon");

      if (sunIcon && moonIcon) {
        if (theme === "dark") {
          sunIcon.style.display = "block";
          moonIcon.style.display = "none";
        } else {
          sunIcon.style.display = "none";
          moonIcon.style.display = "block";
        }
      }
    }

    setupThemeToggle() {
      const themeBtn = document.getElementById("theme-toggle-btn");
      if (themeBtn) {
        themeBtn.addEventListener("click", () => {
          const nextTheme = this.currentTheme === "dark" ? "light" : "dark";
          this.applyTheme(nextTheme);
        });
      }
    }

    /* -------------------------------------------------------------------------
       Sidebar Navigation
       ------------------------------------------------------------------------- */

    setupNavigation() {
      const navLinks = document.querySelectorAll(".sidebar-nav .nav-link");
      const viewTitles = {
        overview: "Operations Overview",
        activity: "Live Activity",
        health: "System Health",
        registry: "Message Registry",
        audit: "Audit & Assurance"
      };

      navLinks.forEach((link) => {
        link.addEventListener("click", (e) => {
          e.preventDefault();
          const targetView = link.getAttribute("data-view");
          if (!targetView) return;

          navLinks.forEach((l) => l.classList.remove("active"));
          link.classList.add("active");

          document.querySelectorAll(".view-section").forEach((sec) => {
            sec.classList.remove("active");
          });

          const targetEl = document.getElementById(`view-${targetView}`);
          if (targetEl) targetEl.classList.add("active");

          const titleEl = document.getElementById("page-header-title");
          if (titleEl && viewTitles[targetView]) {
            titleEl.textContent = viewTitles[targetView];
          }

          this.activeView = targetView;
        });
      });

      // Clear Activity Button
      const clearBtn = document.getElementById("clear-activity-btn");
      if (clearBtn) {
        clearBtn.addEventListener("click", () => {
          this.dashboard.clearActivity();
        });
      }
    }

    /* -------------------------------------------------------------------------
       Backend Connection Check (Strictly Avoids Fabricating Data)
       ------------------------------------------------------------------------- */

    async checkBackend() {
      const badge = document.getElementById("system-connection-badge");
      const res = await this.api.getOverview();

      if (res.success && res.data) {
        if (badge) {
          badge.className = "status-pill status-healthy";
          badge.innerHTML = `<span class="status-dot"></span>BACKEND CONNECTED`;
        }
        this.dashboard.setConnectionStatus(true, false);

        // Fetch health
        const hRes = await this.api.getHealth();
        if (hRes.success && hRes.data) {
          this.dashboard.setHealthData(hRes.data.services);
        }

        // Fetch registry
        const rRes = await this.api.getRegistry();
        if (rRes.success && rRes.data) {
          this.dashboard.renderRegistry(rRes.data);
        }

        // Start SSE stream
        this.api.connectStream(
          (msg) => this.dashboard.addMessage(msg),
          (err) => console.warn("SSE stream closed:", err)
        );
      } else {
        if (badge && !this.isDemoActive) {
          badge.className = "status-pill status-neutral";
          badge.innerHTML = `<span class="status-dot"></span>BACKEND NOT CONNECTED`;
        }
        this.dashboard.setConnectionStatus(false, false);

        // Load static frozen registry fallback
        const rFallback = await this.api.getRegistry();
        this.dashboard.renderRegistry(rFallback.data);
      }
    }

    /* -------------------------------------------------------------------------
       Demo Mode (Strictly Labeled & Isolated)
       ------------------------------------------------------------------------- */

    setupDemoToggle() {
      const demoBtn = document.getElementById("demo-toggle-btn");
      if (demoBtn) {
        demoBtn.addEventListener("click", () => this.toggleDemoMode());
      }
    }

    toggleDemoMode() {
      this.isDemoActive = !this.isDemoActive;
      const demoBtn = document.getElementById("demo-toggle-btn");
      const banner = document.getElementById("demo-banner");
      const badge = document.getElementById("system-connection-badge");

      if (demoBtn) {
        demoBtn.classList.toggle("active", this.isDemoActive);
        demoBtn.innerHTML = this.isDemoActive
          ? `<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><rect x="6" y="6" width="12" height="12"></rect></svg> Stop Demo Mode`
          : `<svg width="12" height="12" viewBox="0 0 24 24" fill="currentColor"><polygon points="5 3 19 12 5 21 5 3"></polygon></svg> Run Demo Mode`;
      }

      if (banner) {
        banner.classList.toggle("visible", this.isDemoActive);
      }

      if (this.isDemoActive) {
        if (badge) {
          badge.className = "status-pill status-degraded";
          badge.innerHTML = `<span class="status-dot"></span>DEMO ACTIVE`;
        }
        this.dashboard.setConnectionStatus(true, true);
        this.startDemoFeeds();
      } else {
        this.stopDemoFeeds();
        this.dashboard.resetState();
        this.checkBackend();
      }
    }

    startDemoFeeds() {
      const demoHealth = this.demo.getDemoHealthSnapshot();
      this.dashboard.setHealthData(demoHealth.services);

      this.dashboard.addAuditLog({
        type: "INFO",
        message: "DEMO MODE ENGAGED",
        details: "Streaming synthetic test messages matching Version 1 frozen schemas"
      });

      // Seed initial messages
      this.dashboard.addMessage(this.demo.generateSourceHealth());
      this.dashboard.addMessage(this.demo.generateUnitEvent());
      this.dashboard.addMessage(this.demo.generateDomainAlert());
      this.dashboard.addMessage(this.demo.generateRecommendation());
      this.dashboard.addMessage(this.demo.generateApprovalDecision());
      this.dashboard.addMessage(this.demo.generateDecisionStatus());

      const generators = [
        () => this.demo.generateUnitEvent(),
        () => this.demo.generateSourceHealth(),
        () => this.demo.generateDomainAlert(),
        () => this.demo.generateRecommendation(),
        () => this.demo.generateApprovalDecision(),
        () => this.demo.generateDecisionStatus(),
        () => this.demo.generateServiceHealth("module-1"),
        () => this.demo.generateServiceHealth("module-2"),
        () => this.demo.generateServiceHealth("module-6")
      ];

      let idx = 0;
      this.demoTimerId = setInterval(() => {
        if (!this.isDemoActive) return;
        const fn = generators[idx % generators.length];
        idx++;
        this.dashboard.addMessage(fn());
      }, 1500);
    }

    stopDemoFeeds() {
      if (this.demoTimerId) {
        clearInterval(this.demoTimerId);
        this.demoTimerId = null;
      }
      this.dashboard.addAuditLog({
        type: "INFO",
        message: "DEMO MODE STOPPED",
        details: "Flushed synthetic test buffer; restored real baseline"
      });
    }

    /* -------------------------------------------------------------------------
       Envelope Inspector Modal
       ------------------------------------------------------------------------- */

    setupModal() {
      const backdrop = document.getElementById("modal-backdrop");
      const closeBtn = document.getElementById("modal-close-btn");

      if (closeBtn && backdrop) {
        closeBtn.addEventListener("click", () => backdrop.classList.remove("open"));
        backdrop.addEventListener("click", (e) => {
          if (e.target === backdrop) backdrop.classList.remove("open");
        });
      }
    }

    inspectMessage(msgId) {
      const msg = this.dashboard.messages.find((m) => m.message_id === msgId);
      if (!msg) return;

      const backdrop = document.getElementById("modal-backdrop");
      const title = document.getElementById("modal-title");
      const jsonView = document.getElementById("modal-json");

      if (title) title.textContent = `Envelope: ${msg.message_type} (${msg.message_id})`;
      if (jsonView) jsonView.textContent = JSON.stringify(msg, null, 2);
      if (backdrop) backdrop.classList.add("open");
    }
  }

  window.addEventListener("DOMContentLoaded", () => {
    window.nexoraApp = new NexoraApp();
    window.nexoraApp.init();
  });

})(window);
