import React from 'react';
import {
  ShieldCheck,
  Wifi,
  WifiOff,
  RefreshCw,
  Radio,
  DownloadCloud,
  Globe,
  Video,
  Columns,
} from 'lucide-react';
import { useOperationalState } from '../../context/OperationalStateContext';

interface StatusHeaderProps {
  activeView?: 'globe' | 'cameras' | 'split';
  setActiveView?: (view: 'globe' | 'cameras' | 'split') => void;
}

export const StatusHeader: React.FC<StatusHeaderProps> = ({
  activeView,
  setActiveView,
}) => {
  const {
    streamVersion,
    syncStatus,
    entities,
    alerts,
    recommendations,
    operationalMode,
    setOperationalMode,
    resyncSnapshot,
    triggerPoll,
    isPolling,
  } = useOperationalState();

  const entityCount = Object.keys(entities).length;
  const alertCount = Object.keys(alerts).length;
  const recCount = Object.keys(recommendations).length;

  return (
    <header className="status-header">
      <div className="header-left">
        <div className="logo-badge">
          <Radio size={18} className="pulse-icon text-cyan" />
          <h1>HEV COMMAND SYSTEM</h1>
        </div>
        <span className="subtitle">Air-Gapped God's Eye C2</span>
      </div>

      <div className="header-center">
        {/* View Mode Switching Controls (Integrated into Header) */}
        {setActiveView && (
          <div className="header-view-tabs" role="tablist" aria-label="Operational View Modes">
            <button
              className={`header-view-tab ${activeView === 'globe' ? 'active' : ''}`}
              onClick={() => setActiveView('globe')}
              title="Full 3D Tactical Globe (Cesium WGS-84)"
            >
              <Globe size={13} />
              <span>3D Globe</span>
            </button>
            <button
              className={`header-view-tab ${activeView === 'cameras' ? 'active' : ''}`}
              onClick={() => setActiveView('cameras')}
              title="Live Multi-Camera Feeds (Laptop Webcam & Phones)"
            >
              <Video size={13} />
              <span>Live Cameras</span>
            </button>
            <button
              className={`header-view-tab ${activeView === 'split' ? 'active' : ''}`}
              onClick={() => setActiveView('split')}
              title="Split Tactical View: 3D Globe + Live Cameras"
            >
              <Columns size={13} />
              <span>Split Command</span>
            </button>
          </div>
        )}

        <div className="telemetry-pill">
          <span className="telemetry-label">STREAM:</span>
          <span className="telemetry-value font-mono">v{streamVersion}</span>
        </div>

        <div className="telemetry-pill">
          <span className="telemetry-label">SYNC:</span>
          <span className={`sync-indicator sync-${syncStatus.toLowerCase()}`}>
            {syncStatus === 'SYNCHRONIZED' && <Wifi size={13} />}
            {syncStatus !== 'SYNCHRONIZED' && <WifiOff size={13} />}
            {syncStatus}
          </span>
        </div>

        <div className="counters-group">
          <span className="count-pill">Entities: <strong>{entityCount}</strong></span>
          <span className="count-pill">Alerts: <strong>{alertCount}</strong></span>
          <span className="count-pill">Recs: <strong>{recCount}</strong></span>
        </div>
      </div>

      <div className="header-right">
        {/* Profile Mode Toggle */}
        <div className="mode-toggle">
          <label htmlFor="operational-mode-select" className="visually-hidden">
            Operational Profile
          </label>
          <select
            id="operational-mode-select"
            value={operationalMode}
            onChange={(e) => setOperationalMode(e.target.value as 'offline' | 'cloud')}
            className={`mode-select mode-${operationalMode}`}
          >
            <option value="offline">OFFLINE (Air-Gap)</option>
            <option value="cloud">CLOUD (Opt-in)</option>
          </select>
        </div>

        <button
          onClick={triggerPoll}
          disabled={isPolling}
          className={`btn-poll ${isPolling ? 'polling' : ''}`}
          title="Collect and ingest records across Modules 1, 2, 3, and 4"
          aria-label="Collect from Upstream Modules"
        >
          <DownloadCloud size={14} className={isPolling ? 'animate-spin' : ''} />
          <span>{isPolling ? 'Collecting...' : 'Poll Upstream'}</span>
        </button>

        <button
          onClick={resyncSnapshot}
          className="btn-resync"
          title="Force Snapshot Resynchronization"
          aria-label="Force Snapshot Resynchronization"
        >
          <RefreshCw size={14} />
          <span>Resync</span>
        </button>

        <div className="auth-placeholder" title="Authentication contract pending with Student 4 & 6">
          <ShieldCheck size={14} />
          <span className="auth-text">Session: Local Viewer</span>
        </div>
      </div>
    </header>
  );
};

