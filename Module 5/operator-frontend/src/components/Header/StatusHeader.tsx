import React from 'react';
import { ShieldCheck, Wifi, WifiOff, RefreshCw, Radio, DownloadCloud } from 'lucide-react';
import { useOperationalState } from '../../context/OperationalStateContext';

export const StatusHeader: React.FC = () => {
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
          <Radio size={20} className="pulse-icon" />
          <h1>MODULE 5: SHARED OPERATIONAL PICTURE</h1>
        </div>
        <span className="subtitle">Air-Gapped God's Eye View & Operator Interface</span>
      </div>

      <div className="header-center">
        <div className="telemetry-pill">
          <span className="telemetry-label">STREAM VERSION:</span>
          <span className="telemetry-value font-mono">v{streamVersion}</span>
        </div>

        <div className="telemetry-pill">
          <span className="telemetry-label">SYNC STATE:</span>
          <span className={`sync-indicator sync-${syncStatus.toLowerCase()}`}>
            {syncStatus === 'SYNCHRONIZED' && <Wifi size={14} />}
            {syncStatus !== 'SYNCHRONIZED' && <WifiOff size={14} />}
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

