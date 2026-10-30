import React from 'react';
import { OperationalStateProvider } from './context/OperationalStateContext';
import { StatusHeader } from './components/Header/StatusHeader';
import { GodsEyeViewer } from './components/Map/GodsEyeViewer';
import { SynchronizedList } from './components/List/SynchronizedList';
import { OperationalTimeline } from './components/Timeline/OperationalTimeline';
import { EvidenceDrawer } from './components/Evidence/EvidenceDrawer';
import { ApprovalView } from './components/Approval/ApprovalView';
import './App.css';

export const AppContent: React.FC = () => {
  return (
    <div className="operator-dashboard-root">
      <StatusHeader />

      <main className="dashboard-grid">
        {/* Upper Center: God's Eye View Spatial Map */}
        <section className="grid-cell cell-map" aria-label="God's Eye View 3D/2D Spatial Picture">
          <GodsEyeViewer />
        </section>

        {/* Right Sidebar: Evidence & Approval Queues */}
        <aside className="grid-cell cell-sidebar" aria-label="Operator Inspection and Approval">
          <ApprovalView />
          <EvidenceDrawer />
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

