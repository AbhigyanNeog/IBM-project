import React from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { AlertTriangle, Crosshair, MapPin, Eye } from 'lucide-react';

export const AlertsPanel: React.FC = () => {
  const { alerts, selectedAlertId, setSelectedAlertId, setSelectedEntityId } = useOperationalState();
  const alertList = Object.values(alerts);

  return (
    <div className="alerts-panel">
      <div className="panel-header">
        <div className="title-with-icon">
          <AlertTriangle size={16} className="text-rose" />
          <h3>Domain Risk Alerts (Module 3 Fusion)</h3>
        </div>
        <span className="count-pill">{alertList.length} Active</span>
      </div>

      <div className="alerts-content">
        {alertList.length === 0 ? (
          <div className="empty-alerts-state">
            <p>No active domain alerts received.</p>
            <span className="subtext">
              Multi-source corroborated risk alerts from Module 3 (Domain Fusion) will display here.
            </span>
          </div>
        ) : (
          <div className="alerts-list">
            {alertList.map((alert) => {
              const isSelected = alert.alert_id === selectedAlertId;
              const hasSpatial = alert.spatial_estimate?.lat !== undefined && alert.spatial_estimate?.lon !== undefined;
              const associatedEntityId = `threat-${alert.alert_id}`;

              return (
                <div
                  key={alert.alert_id}
                  className={`alert-card ${isSelected ? 'alert-card-selected' : ''}`}
                  onClick={() => setSelectedAlertId(alert.alert_id)}
                >
                  <div className="alert-card-header">
                    <div className="alert-badge-group">
                      <span className={`risk-level-tag risk-${alert.risk_level.toLowerCase()}`}>
                        {alert.risk_level} RISK
                      </span>
                      <span className="alert-id-tag font-mono">{alert.alert_id}</span>
                    </div>
                    <span className="confidence-tag">{(alert.confidence * 100).toFixed(0)}% Conf</span>
                  </div>

                  <div className="alert-body">
                    <p className="alert-explanation">{alert.explanation}</p>

                    {/* Georeferenced Location */}
                    {hasSpatial && (
                      <div className="alert-location-box">
                        <MapPin size={13} className="text-rose" />
                        <span className="location-text">
                          {alert.spatial_estimate?.zone || 'OSM Zone'}:{' '}
                          <strong className="font-mono">
                            {alert.spatial_estimate?.lat?.toFixed(4)}° N, {alert.spatial_estimate?.lon?.toFixed(4)}° E
                          </strong>{' '}
                          (Alt: {alert.spatial_estimate?.alt || 20}m)
                        </span>
                      </div>
                    )}

                    {/* Supporting Entities & Sources */}
                    <div className="alert-meta-grid">
                      <div className="meta-row">
                        <span className="meta-label">Source Module:</span>
                        <span className="meta-value module-tag">Module 3 (Domain Fusion)</span>
                      </div>

                      {alert.supporting_entity_ids && alert.supporting_entity_ids.length > 0 && (
                        <div className="meta-row">
                          <span className="meta-label">Supporting Events:</span>
                          <span className="meta-value font-mono">
                            {alert.supporting_entity_ids.length} events ({alert.supporting_entity_ids[0].substring(0, 10)}...)
                          </span>
                        </div>
                      )}

                      {alert.evidence_hash && (
                        <div className="meta-row">
                          <span className="meta-label">Evidence Hash:</span>
                          <span className="meta-value font-mono text-truncate" title={alert.evidence_hash}>
                            {alert.evidence_hash.substring(0, 20)}...
                          </span>
                        </div>
                      )}
                    </div>
                  </div>

                  {/* Action buttons */}
                  <div className="alert-card-actions">
                    {hasSpatial && (
                      <button
                        className="btn-alert-flyto"
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedEntityId(associatedEntityId);
                        }}
                        title="Focus and fly camera to Bangalore threat on 3D globe"
                      >
                        <Crosshair size={13} />
                        <span>Fly to Threat (Globe)</span>
                      </button>
                    )}
                    <button
                      className={`btn-alert-inspect ${isSelected ? 'active' : ''}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        setSelectedAlertId(isSelected ? null : alert.alert_id);
                      }}
                    >
                      <Eye size={13} />
                      <span>{isSelected ? 'Deselect' : 'Inspect Evidence'}</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>
    </div>
  );
};
