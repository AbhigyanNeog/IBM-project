import React, { useState, useEffect } from 'react';
import { OperationalStateProvider, useOperationalState } from './context/OperationalStateContext';
import { StatusHeader } from './components/Header/StatusHeader';
import { GodsEyeViewer } from './components/Map/GodsEyeViewer';
import { LiveCameraGrid } from './components/Camera/LiveCameraGrid';
import { SynchronizedList } from './components/List/SynchronizedList';
import { OperationalTimeline } from './components/Timeline/OperationalTimeline';
import { EvidenceDrawer } from './components/Evidence/EvidenceDrawer';
import { ApprovalView } from './components/Approval/ApprovalView';
import { AlertsPanel } from './components/Alerts/AlertsPanel';
import { UnitAIPanel } from './components/UnitAI/UnitAIPanel';
import { ShieldCheck, AlertTriangle, Layers, LayoutList, Cpu } from 'lucide-react';
import './App.css';

export const AppContent: React.FC = () => {
  const [activeView, setActiveView] = useState<'globe' | 'cameras' | 'split'>('split');
  const [sidebarTab, setSidebarTab] = useState<'queue' | 'alerts' | 'unit_ai' | 'evidence' | 'all'>('queue');

  const {
    alerts,
    recommendations,
    selectedAlertId,
    setSelectedAlertId,
    selectedEntityId,
    selectedRecommendationId,
  } = useOperationalState();

  const recList = Object.values(recommendations);
  const alertList = Object.values(alerts);
  const pendingRecs = recList.filter(
    (r) => !['approved', 'rejected', 'expired'].includes((r.status || '').toLowerCase())
  );

  // Automatically switch sidebar tab when an item is selected
  useEffect(() => {
    if (selectedAlertId || selectedEntityId) {
      setSidebarTab('evidence');
    }
  }, [selectedAlertId, selectedEntityId]);

  useEffect(() => {
    if (selectedRecommendationId && !selectedAlertId && !selectedEntityId) {
      setSidebarTab('queue');
    }
  }, [selectedRecommendationId, selectedAlertId, selectedEntityId]);

  return (
    <div className="operator-dashboard-root">
      <StatusHeader activeView={activeView} setActiveView={setActiveView} />

      <main className="dashboard-grid">
        {/* Upper Center: God's Eye View Spatial Map / Live Multi-Camera Grid */}
        <section className="grid-cell cell-map" aria-label="God's Eye View & Multi-Camera Acquisition">
          <div className="view-content-area">
            {activeView === 'globe' && <GodsEyeViewer />}
            {activeView === 'cameras' && <LiveCameraGrid />}
            {activeView === 'split' && (
              <div className="split-view-container">
                <div className="split-pane">
                  <GodsEyeViewer />
                </div>
                <div className="split-pane">
                  <LiveCameraGrid />
                </div>
              </div>
            )}
          </div>
        </section>

        {/* Right Sidebar: Tabbed C2 Control Rail (Queue / Alerts / Lineage / Stacked) */}
        <aside className="grid-cell cell-sidebar" aria-label="Operator Inspection, Alerts, and Approval">
          <div className="sidebar-tab-header">
            <button
              className={`sidebar-tab-btn ${sidebarTab === 'queue' ? 'active' : ''}`}
              onClick={() => setSidebarTab('queue')}
              title="Operator Action Queue"
            >
              <ShieldCheck size={14} className="tab-icon text-cyan" />
              <span>Queue</span>
              {pendingRecs.length > 0 && (
                <span className="sidebar-badge badge-pending">{pendingRecs.length}</span>
              )}
            </button>

            <button
              className={`sidebar-tab-btn ${sidebarTab === 'alerts' ? 'active' : ''}`}
              onClick={() => setSidebarTab('alerts')}
              title="Domain Risk Alerts"
            >
              <AlertTriangle size={14} className="tab-icon text-rose" />
              <span>Alerts</span>
              {alertList.length > 0 && (
                <span className="sidebar-badge badge-alerts">{alertList.length}</span>
              )}
            </button>

            <button
              className={`sidebar-tab-btn ${sidebarTab === 'unit_ai' ? 'active' : ''}`}
              onClick={() => setSidebarTab('unit_ai')}
              title="Module 2 — Unit AI Processing"
            >
              <Cpu size={14} className="tab-icon text-cyan" />
              <span>Module 2</span>
            </button>

            <button
              className={`sidebar-tab-btn ${sidebarTab === 'evidence' ? 'active' : ''}`}
              onClick={() => setSidebarTab('evidence')}
              title="AI Traceability & Threat Analysis (Detection → Evidence → Risk → Decision)"
            >
              <Layers size={14} className="tab-icon text-emerald" />
              <span>Analysis</span>
              {(selectedEntityId || selectedAlertId) && (
                <span className="sidebar-badge badge-active">1</span>
              )}
            </button>

            <button
              className={`sidebar-tab-btn tab-all ${sidebarTab === 'all' ? 'active' : ''}`}
              onClick={() => setSidebarTab('all')}
              title="View all panels stacked vertically"
            >
              <LayoutList size={14} />
            </button>
          </div>

          <div className="sidebar-tab-content">
            {sidebarTab === 'queue' && <ApprovalView />}
            {sidebarTab === 'alerts' && (
              <AlertsPanel
                onOpenAnalysis={(alertId) => {
                  setSelectedAlertId(alertId);
                  setSidebarTab('evidence');
                }}
              />
            )}
            {sidebarTab === 'unit_ai' && <UnitAIPanel />}
            {sidebarTab === 'evidence' && <EvidenceDrawer />}
            {sidebarTab === 'all' && (
              <div className="sidebar-stacked-container">
                <ApprovalView />
                <AlertsPanel
                  onOpenAnalysis={(alertId) => {
                    setSelectedAlertId(alertId);
                    setSidebarTab('evidence');
                  }}
                />
                <UnitAIPanel />
                <EvidenceDrawer />
              </div>
            )}
          </div>
        </aside>

        {/* Lower Left: Synchronized Authoritative Fallback List */}
        <section className="grid-cell cell-list" aria-label="Synchronized Entity Registry">
          <SynchronizedList />
        </section>

        {/* Lower Right: Timeline History */}
        <section className="grid-cell cell-timeline" aria-label="Committed State Timeline">
          <OperationalTimeline />
        </section>
      </main>
    </div>
  );
};

export const App: React.FC = () => {
  return (
    <OperationalStateProvider>
      <AppContent />
    </OperationalStateProvider>
  );
};

export default App;
