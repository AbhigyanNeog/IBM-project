import React from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { History, GitCommit } from 'lucide-react';

export const OperationalTimeline: React.FC = () => {
  const { deltaLog, streamVersion } = useOperationalState();

  return (
    <div className="operational-timeline-panel">
      <div className="panel-header">
        <div className="title-with-icon">
          <History size={16} />
          <h3>Committed State Timeline</h3>
        </div>
        <span className="version-tag">Latest v{streamVersion}</span>
      </div>

      <div className="timeline-container">
        {deltaLog.length === 0 ? (
          <div className="empty-timeline">
            <GitCommit size={24} className="empty-icon" />
            <p>No state mutations committed in current session.</p>
            <span className="subtext">Ordered deltas will record here as updates commit to the projection.</span>
          </div>
        ) : (
          <div className="timeline-items">
            {deltaLog.map((delta) => (
              <div key={delta.delta_id} className="timeline-entry">
                <div className="entry-marker">
                  <div className="marker-dot" />
                  <div className="marker-line" />
                </div>
                <div className="entry-content">
                  <div className="entry-header">
                    <span className="delta-operation">{delta.operation}</span>
                    <span className="delta-target">{delta.entity_type}:{delta.entity_id.substring(0, 8)}</span>
                    <span className="delta-version font-mono">v{delta.from_version} → v{delta.to_version}</span>
                  </div>
                  <div className="entry-meta">
                    <span className="timestamp font-mono">{delta.timestamp}</span>
                    <span className="hash font-mono" title={delta.payload_hash}>
                      {delta.payload_hash.substring(0, 16)}...
                    </span>
                  </div>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
};

