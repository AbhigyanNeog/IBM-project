import React, { useMemo } from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import {
  AlertTriangle,
  Crosshair,
  MapPin,
  CheckCircle2,
  XCircle,
  Clock,
  Sparkles,
  ArrowRight,
  Tag,
  History,
} from 'lucide-react';

interface AlertsPanelProps {
  onOpenAnalysis?: (alertId: string) => void;
}

export const AlertsPanel: React.FC<AlertsPanelProps> = ({ onOpenAnalysis }) => {
  const {
    alerts,
    recommendations,
    decisionRecords,
    selectedAlertId,
    setSelectedAlertId,
    setSelectedEntityId,
  } = useOperationalState();

  const rawAlertList = Object.values(alerts);
  const recList = Object.values(recommendations);

  // Group and deduplicate alerts by primary target entity to prevent duplicate notification spam
  const deduplicatedAlerts = useMemo(() => {
    const entityMap = new Map<string, { latestAlert: typeof rawAlertList[0]; updateCount: number; history: typeof rawAlertList }>();

    // Sort descending by created_at
    const sorted = [...rawAlertList].sort((a, b) => {
      const timeA = new Date(a.created_at || 0).getTime();
      const timeB = new Date(b.created_at || 0).getTime();
      return timeB - timeA;
    });

    for (const alert of sorted) {
      const entityKey = alert.supporting_entity_ids?.[0] || `threat-${alert.alert_id}`;
      if (!entityMap.has(entityKey)) {
        entityMap.set(entityKey, {
          latestAlert: alert,
          updateCount: 1,
          history: [alert],
        });
      } else {
        const item = entityMap.get(entityKey)!;
        item.updateCount += 1;
        item.history.push(alert);
      }
    }

    return Array.from(entityMap.entries()).map(([entityKey, data]) => ({
      entityKey,
      alert: data.latestAlert,
      updateCount: data.updateCount,
      history: data.history,
    }));
  }, [rawAlertList]);

  const handleSelectAlert = (alertId: string) => {
    setSelectedAlertId(alertId);
    if (onOpenAnalysis) {
      onOpenAnalysis(alertId);
    }
  };

  return (
    <div className="alerts-panel">
      <div className="panel-header">
        <div className="title-with-icon">
          <AlertTriangle size={16} className="text-rose" />
          <h3>Domain Threat Alerts (Module 3 Fusion)</h3>
        </div>
        <div className="header-meta-group">
          <span className="count-pill">{deduplicatedAlerts.length} Entities</span>
          {rawAlertList.length > deduplicatedAlerts.length && (
            <span className="count-pill-subtle font-mono text-xs">
              {rawAlertList.length} total assessments
            </span>
          )}
        </div>
      </div>

      <div className="alerts-content">
        {deduplicatedAlerts.length === 0 ? (
          <div className="empty-alerts-state">
            <p>No active domain threat alerts received.</p>
            <span className="subtext">
              Multi-source corroborated risk alerts from Module 3 (Bayesian Prior & Geofence Engine) will display here.
            </span>
          </div>
        ) : (
          <div className="alerts-list">
            {deduplicatedAlerts.map(({ entityKey, alert, updateCount }) => {
              const isSelected = alert.alert_id === selectedAlertId;
              const hasSpatial = alert.spatial_estimate?.lat != null && alert.spatial_estimate?.lon != null;
              const hasImageSpace = !hasSpatial && alert.spatial_estimate?.x != null && alert.spatial_estimate?.y != null;
              const associatedEntityId = `threat-${alert.alert_id}`;

              // Determine associated Module 4 Recommendation & Human Operator Review Decision
              const matchedRec = recList.find(
                (r) =>
                  r.alert_ids?.includes(alert.alert_id) ||
                  (alert.supporting_entity_ids && r.alert_ids?.some((id) => alert.supporting_entity_ids.includes(id)))
              );

              const decisionRecord = matchedRec ? decisionRecords[matchedRec.recommendation_id] : null;

              // Notification Status Categorization:
              // 1. Human Decision Made (Approved / Rejected)
              // 2. Awaiting Human Review
              // 3. Updated Assessment (>1 event for this entity)
              // 4. New Alert (First detection/fusion)
              let statusBadgeType: 'approved' | 'rejected' | 'awaiting' | 'updated' | 'new' = 'new';
              let statusLabel = 'NEW DOMAIN ALERT';

              if (decisionRecord?.decision === 'APPROVED' || matchedRec?.status?.toLowerCase() === 'approved') {
                statusBadgeType = 'approved';
                statusLabel = 'HUMAN DECISION: APPROVED';
              } else if (decisionRecord?.decision === 'REJECTED' || matchedRec?.status?.toLowerCase() === 'rejected') {
                statusBadgeType = 'rejected';
                statusLabel = 'HUMAN DECISION: REJECTED';
              } else if (matchedRec) {
                statusBadgeType = 'awaiting';
                statusLabel = 'AWAITING OPERATOR REVIEW';
              } else if (updateCount > 1 || (alert.supporting_entity_ids && alert.supporting_entity_ids.length > 1)) {
                statusBadgeType = 'updated';
                statusLabel = `UPDATED ASSESSMENT (${updateCount}x)`;
              }

              // Extract detected object class/type
              const objectType =
                (alert.attributes?.object_type as string) ||
                (alert.attributes?.class_name as string) ||
                (alert.explanation?.toLowerCase().includes('person')
                  ? 'PERSON'
                  : alert.explanation?.toLowerCase().includes('vehicle')
                  ? 'VEHICLE'
                  : alert.explanation?.toLowerCase().includes('drone')
                  ? 'DRONE'
                  : 'TARGET');

              // Format timestamp
              const formattedTime = alert.created_at
                ? new Date(alert.created_at).toLocaleTimeString(undefined, {
                    hour: '2-digit',
                    minute: '2-digit',
                    second: '2-digit',
                    hour12: false,
                  })
                : 'LIVE';

              return (
                <div
                  key={alert.alert_id}
                  className={`alert-card ${isSelected ? 'alert-card-selected' : ''}`}
                  onClick={() => handleSelectAlert(alert.alert_id)}
                  title="Click to inspect complete 5-stage AI Detection & Decision Trace"
                >
                  {/* Top Bar: Lifecycle Status & Risk Level */}
                  <div className="alert-card-header">
                    <div className="alert-badge-group">
                      <span className={`alert-lifecycle-badge badge-${statusBadgeType}`}>
                        {statusBadgeType === 'approved' && <CheckCircle2 size={11} />}
                        {statusBadgeType === 'rejected' && <XCircle size={11} />}
                        {statusBadgeType === 'awaiting' && <Clock size={11} />}
                        {statusBadgeType === 'updated' && <History size={11} />}
                        {statusBadgeType === 'new' && <Sparkles size={11} />}
                        <span>{statusLabel}</span>
                      </span>

                      <span className={`risk-level-tag risk-${alert.risk_level.toLowerCase()}`}>
                        {alert.risk_level} RISK
                      </span>
                    </div>

                    <span className="confidence-tag">{(alert.confidence * 100).toFixed(0)}% Conf</span>
                  </div>

                  <div className="alert-body">
                    {/* Primary Target Info: Entity ID & Object Type */}
                    <div className="alert-entity-summary-row font-mono">
                      <div className="entity-target-pill">
                        <Tag size={11} className="text-cyan" />
                        <span className="text-muted">Entity:</span>
                        <strong className="text-cyan">{entityKey}</strong>
                      </div>
                      <div className="object-type-badge font-mono">
                        <span className="text-muted">Type:</span>
                        <strong className="text-amber">{objectType.toUpperCase()}</strong>
                      </div>
                      <div className="timestamp-pill text-muted text-xs">
                        <Clock size={10} />
                        <span>{formattedTime}</span>
                      </div>
                    </div>

                    {/* Short Explanation of Why Flagged */}
                    <p className="alert-explanation">{alert.explanation}</p>

                    {/* Georeferenced Location (GPS) */}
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

                    {/* Optical Image-Space Detections (Clearly labeled non-GPS) */}
                    {hasImageSpace && (
                      <div
                        className="alert-location-box"
                        style={{
                          borderColor: 'rgba(56, 189, 248, 0.4)',
                          background: 'rgba(56, 189, 248, 0.08)',
                        }}
                      >
                        <Crosshair size={13} style={{ color: '#38bdf8' }} />
                        <span className="location-text" style={{ color: '#93c5fd' }}>
                          Camera Frame Observation:{' '}
                          <strong className="font-mono" style={{ color: '#bae6fd' }}>
                            [x: {alert.spatial_estimate?.x?.toFixed(2)}, y: {alert.spatial_estimate?.y?.toFixed(2)}]
                          </strong>{' '}
                          (Normalized Image Space — Non-GPS)
                        </span>
                      </div>
                    )}

                    {/* Supporting Multi-Camera Events */}
                    {alert.supporting_entity_ids && alert.supporting_entity_ids.length > 0 && (
                      <div className="alert-meta-grid">
                        <div className="meta-row">
                          <span className="meta-label">Corroborated Events:</span>
                          <span className="meta-value font-mono">
                            {alert.supporting_entity_ids.length} observations ({alert.supporting_entity_ids[0].substring(0, 14)}...)
                          </span>
                        </div>
                      </div>
                    )}
                  </div>

                  {/* Card Action Controls */}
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
                        <span>Globe View</span>
                      </button>
                    )}
                    <button
                      className="btn-alert-inspect active"
                      onClick={(e) => {
                        e.stopPropagation();
                        handleSelectAlert(alert.alert_id);
                      }}
                      title="Inspect full 5-stage trace: Detection → Evidence → Risk → Decision"
                    >
                      <span>Inspect Analysis Trace</span>
                      <ArrowRight size={13} />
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
