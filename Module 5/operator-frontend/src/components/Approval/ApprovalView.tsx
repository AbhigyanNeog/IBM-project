import React, { useState } from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import {
  ShieldCheck,
  CheckCircle,
  XCircle,
  Eye,
  Loader2,
  AlertCircle,
  Wifi,
  WifiOff,
  Clock,
  Navigation,
  Crosshair,
  MapPinOff,
  Lock,
  X,
} from 'lucide-react';
import { OperationalRecommendation, OperationalAlert, EntityRecord } from '../../types/operational_state';

function formatRemainingTime(validUntilIso: string): { text: string; isExpired: boolean; rawMinutes: number } {
  if (!validUntilIso) return { text: 'No expiration set', isExpired: false, rawMinutes: 9999 };
  const validUntil = new Date(validUntilIso);
  if (isNaN(validUntil.getTime())) return { text: 'Invalid date', isExpired: false, rawMinutes: 9999 };

  const diffMs = validUntil.getTime() - Date.now();
  if (diffMs <= 0) {
    const elapsedMins = Math.abs(Math.floor(diffMs / 60000));
    return {
      text: elapsedMins === 0 ? 'Expired just now' : `Expired ${elapsedMins}m ago`,
      isExpired: true,
      rawMinutes: Math.floor(diffMs / 60000),
    };
  }

  const minutes = Math.floor(diffMs / 60000);
  const hours = Math.floor(minutes / 60);
  const days = Math.floor(hours / 24);

  if (days > 0) {
    return { text: `Expires in ${days}d ${hours % 24}h`, isExpired: false, rawMinutes: minutes };
  } else if (hours > 0) {
    return { text: `Expires in ${hours}h ${minutes % 60}m`, isExpired: false, rawMinutes: minutes };
  } else if (minutes > 0) {
    return { text: `Expires in ${minutes}m`, isExpired: false, rawMinutes: minutes };
  } else {
    const seconds = Math.floor(diffMs / 1000);
    return { text: `Expires in <1m (${seconds}s)`, isExpired: false, rawMinutes: 0 };
  }
}

function getSpatialClassification(
  rec: OperationalRecommendation,
  alerts: Record<string, OperationalAlert>,
  entities: Record<string, EntityRecord>
): {
  type: 'GEOGRAPHIC' | 'IMAGE_SPACE' | 'UNAVAILABLE';
  label: string;
  lat?: number;
  lon?: number;
  x?: number;
  y?: number;
} {
  const alertId = rec.alert_ids && rec.alert_ids.length > 0 ? rec.alert_ids[0] : undefined;
  const alert = alertId ? alerts[alertId] : undefined;
  const threatId = alertId ? `threat-${alertId}` : undefined;
  const entity = threatId ? entities[threatId] : undefined;

  const lat = alert?.spatial_estimate?.lat ?? entity?.coordinates?.lat;
  const lon = alert?.spatial_estimate?.lon ?? entity?.coordinates?.lon;
  const x = alert?.spatial_estimate?.x ?? entity?.coordinates?.x;
  const y = alert?.spatial_estimate?.y ?? entity?.coordinates?.y;

  const isTabletopNormalized =
    lat !== undefined && lon !== undefined && Math.abs(lat) <= 1.0 && Math.abs(lon) <= 1.0;
  const isGeographic =
    lat !== undefined && lon !== undefined && !isNaN(lat) && !isNaN(lon) && !isTabletopNormalized;

  if (isGeographic && lat !== undefined && lon !== undefined) {
    return {
      type: 'GEOGRAPHIC',
      label: `GPS: ${lat.toFixed(4)}° N, ${lon.toFixed(4)}° E`,
      lat,
      lon,
    };
  }

  if (x !== undefined && y !== undefined && !isNaN(x) && !isNaN(y)) {
    return {
      type: 'IMAGE_SPACE',
      label: `Image-space: (${x.toFixed(2)}, ${y.toFixed(2)})`,
      x,
      y,
    };
  }

  return {
    type: 'UNAVAILABLE',
    label: 'Location N/A',
  };
}

export const ApprovalView: React.FC = () => {
  const {
    recommendations,
    selectedRecommendationId,
    submitDecision,
    decisionRecords,
    operatorProfile,
    sseConnected,
    alerts,
    entities,
    inspectRecommendation,
    lastInspectionResult,
    clearInspectionResult,
  } = useOperationalState();

  const [reasons, setReasons] = useState<Record<string, string>>({});
  const [validationErrors, setValidationErrors] = useState<Record<string, string>>({});

  const recList = Object.values(recommendations);

  const handleDecisionSubmit = async (recommendationId: string, decision: 'APPROVED' | 'REJECTED') => {
    const reasonText = (reasons[recommendationId] || '').trim();
    if (!reasonText) {
      setValidationErrors((prev) => ({
        ...prev,
        [recommendationId]: 'Operational justification/reason is required before submitting decision.',
      }));
      return;
    }

    setValidationErrors((prev) => ({ ...prev, [recommendationId]: '' }));

    const res = await submitDecision(recommendationId, decision, reasonText);
    if (!res.success && res.error) {
      setValidationErrors((prev) => ({ ...prev, [recommendationId]: res.error || 'Submission failed' }));
    }
  };

  return (
    <div className="approval-panel">
      <div className="panel-header">
        <div className="title-with-icon">
          <ShieldCheck size={16} />
          <h3>Human-in-the-Loop Operator Queue</h3>
        </div>
        <div
          className={`sse-status-indicator ${sseConnected ? 'connected' : 'disconnected'}`}
          title={
            sseConnected
              ? 'Connected to Module 6 Gateway live SSE bus stream'
              : 'Reconnecting to Gateway SSE stream...'
          }
        >
          {sseConnected ? <Wifi size={12} /> : <WifiOff size={12} />}
          <span>{sseConnected ? 'Gateway SSE Active' : 'Connecting SSE...'}</span>
        </div>
      </div>

      {/* Development Operator Profile Banner */}
      <div className="dev-profile-banner">
        <span>
          DEV OPERATOR: <strong>{operatorProfile.operatorId}</strong> ({operatorProfile.role})
        </span>
        <span className="font-mono text-xs opacity-75">Non-Production Local Credential</span>
      </div>

      {/* Dynamic Inspection Feedback Banner */}
      {lastInspectionResult && (
        <div
          className={`inspection-feedback-banner spatial-${lastInspectionResult.spatialType.toLowerCase()}`}
          role="status"
        >
          <div className="feedback-content">
            <span className="feedback-type-badge">{lastInspectionResult.spatialType}</span>
            <span className="feedback-message">{lastInspectionResult.message}</span>
          </div>
          <button
            className="btn-dismiss-feedback"
            onClick={clearInspectionResult}
            title="Dismiss inspection notification"
          >
            <X size={13} />
          </button>
        </div>
      )}

      <div className="approval-content">
        {recList.length === 0 ? (
          <div className="empty-approval-state">
            <p>No operational recommendations pending operator review.</p>
            <span className="subtext">
              Proposals generated by Module 4 (Central AI) will queue here for authorized human inspection.
            </span>
          </div>
        ) : (
          <div className="recommendations-list">
            {recList.map((rec) => {
              const isSelected = rec.recommendation_id === selectedRecommendationId;
              const decRecord = decisionRecords[rec.recommendation_id];

              const normStatus = (rec.status || '').toLowerCase().trim();
              const isApproved = normStatus === 'approved' || decRecord?.state === 'confirmed_approved';
              const isRejected = normStatus === 'rejected' || decRecord?.state === 'confirmed_rejected';

              const remaining = formatRemainingTime(rec.valid_until);
              const isExpired = remaining.isExpired || normStatus === 'expired';
              const isTerminal =
                isApproved ||
                isRejected ||
                isExpired ||
                normStatus === 'completed' ||
                normStatus === 'invalidated';

              const isSubmitting = decRecord?.state === 'submitting';
              const isAwaiting = decRecord?.state === 'awaiting_confirmation';
              const isActionInProgress = isSubmitting || isAwaiting;

              const spatialInfo = getSpatialClassification(rec, alerts, entities);

              return (
                <div
                  key={rec.recommendation_id}
                  className={`recommendation-card ${
                    isExpired ? 'rec-card-expired' : 'rec-card-fresh'
                  } ${isSelected ? 'recommendation-card-selected' : ''}`}
                  onClick={() => inspectRecommendation(rec.recommendation_id)}
                >
                  <div className="rec-card-header">
                    <div className="rec-title-group">
                      <span className="rec-task-badge">{rec.proposed_task}</span>
                      <span className="rec-id-tag font-mono">{rec.recommendation_id}</span>
                    </div>

                    {/* Status Badge */}
                    <div className="rec-header-badges">
                      {isApproved ? (
                        <span className="rec-status-tag status-tag-approved">
                          <CheckCircle size={11} /> Approved
                        </span>
                      ) : isRejected ? (
                        <span className="rec-status-tag status-tag-rejected">
                          <XCircle size={11} /> Rejected
                        </span>
                      ) : isSubmitting ? (
                        <span className="rec-status-tag status-tag-submitting">
                          <Loader2 size={11} className="spin" /> Submitting...
                        </span>
                      ) : isAwaiting ? (
                        <span className="rec-status-tag status-tag-awaiting">
                          <Loader2 size={11} className="spin" /> Awaiting Bus...
                        </span>
                      ) : isExpired ? (
                        <span className="rec-status-tag status-expired">
                          <Clock size={11} /> Expired
                        </span>
                      ) : (
                        <span className="rec-status-tag status-pending">
                          {rec.status || 'Pending Review'}
                        </span>
                      )}
                    </div>
                  </div>

                  <div className="rec-details">
                    <p className="rec-rationale">{rec.rationale}</p>

                    {/* Spatial and Temporal Validity Strip */}
                    <div className="rec-indicators-strip">
                      {/* Spatial Badge */}
                      <span
                        className={`rec-spatial-pill spatial-${spatialInfo.type.toLowerCase()}`}
                        title={
                          spatialInfo.type === 'GEOGRAPHIC'
                            ? 'WGS84 Geodetic GPS Coordinates available for 3D Globe camera flight'
                            : spatialInfo.type === 'IMAGE_SPACE'
                            ? 'Normalized table optical frame coordinate only — geographic coordinates unavailable'
                            : 'No spatial reference found'
                        }
                      >
                        {spatialInfo.type === 'GEOGRAPHIC' ? (
                          <Navigation size={10} />
                        ) : spatialInfo.type === 'IMAGE_SPACE' ? (
                          <Crosshair size={10} />
                        ) : (
                          <MapPinOff size={10} />
                        )}
                        <span>{spatialInfo.label}</span>
                      </span>

                      {/* Validity Countdown Pill */}
                      <span
                        className={`rec-validity-pill ${isExpired ? 'expired' : 'fresh'}`}
                        title={
                          rec.valid_until
                            ? `Valid until ${new Date(rec.valid_until).toLocaleString()}`
                            : 'No expiration timestamp'
                        }
                      >
                        <Clock size={10} />
                        <span>{remaining.text}</span>
                      </span>
                    </div>

                    <div className="rec-meta-box">
                      <div className="rec-meta-row">
                        <span className="meta-label">Related Alert:</span>
                        <span className="meta-value font-mono text-cyan">
                          {rec.alert_ids && rec.alert_ids.length > 0
                            ? rec.alert_ids.join(', ')
                            : 'None'}
                        </span>
                      </div>

                      <div className="rec-meta-row">
                        <span className="meta-label">Evidence Hash:</span>
                        <span className="meta-value font-mono text-truncate" title={rec.evidence_hash}>
                          {rec.evidence_hash ? `${rec.evidence_hash.substring(0, 24)}...` : 'None'}
                        </span>
                      </div>

                      <div className="rec-meta-row">
                        <span className="meta-label">Source Module:</span>
                        <span className="meta-value module-tag">Module 4 (Central Approval AI)</span>
                      </div>

                      {rec.valid_until && (
                        <div className="rec-meta-row">
                          <span className="meta-label">Valid Until:</span>
                          <span className="meta-value font-mono text-xs">
                            {new Date(rec.valid_until).toUTCString()}
                          </span>
                        </div>
                      )}
                    </div>

                    {/* Confirmed Status Box */}
                    {isTerminal && (isApproved || isRejected) && (
                      <div className={`decision-status-confirmed ${isApproved ? 'approved' : 'rejected'}`}>
                        {isApproved ? <CheckCircle size={14} /> : <XCircle size={14} />}
                        <span>
                          Decision <strong>{isApproved ? 'APPROVED' : 'REJECTED'}</strong> confirmed by
                          Module 4 Ledger
                          {decRecord?.confirmedAt &&
                            ` (${new Date(decRecord.confirmedAt).toLocaleTimeString()})`}
                        </span>
                      </div>
                    )}

                    {/* Submission Error Banner */}
                    {decRecord?.errorMessage && !isTerminal && (
                      <div className="decision-error-banner">
                        <AlertCircle size={14} />
                        <span>{decRecord.errorMessage}</span>
                      </div>
                    )}

                    {/* Mandatory Reason Input (Only for active, non-terminal recommendations) */}
                    {!isTerminal && (
                      <div className="approval-reason-box" onClick={(e) => e.stopPropagation()}>
                        <label className="approval-reason-label">
                          <span>Operational Justification (Mandatory):</span>
                          {validationErrors[rec.recommendation_id] && (
                            <span className="text-rose text-xs">
                              {validationErrors[rec.recommendation_id]}
                            </span>
                          )}
                        </label>
                        <textarea
                          className={`approval-reason-input ${
                            validationErrors[rec.recommendation_id] ? 'error' : ''
                          }`}
                          placeholder="Enter mandatory operational grounds before submitting decision..."
                          value={reasons[rec.recommendation_id] || ''}
                          onChange={(e) => {
                            setReasons((prev) => ({
                              ...prev,
                              [rec.recommendation_id]: e.target.value,
                            }));
                            if (validationErrors[rec.recommendation_id]) {
                              setValidationErrors((prev) => ({
                                ...prev,
                                [rec.recommendation_id]: '',
                              }));
                            }
                          }}
                          disabled={isActionInProgress}
                          rows={2}
                        />
                      </div>
                    )}
                  </div>

                  {/* Actions: Inspect Lineage + Active Decision Controls */}
                  <div className="rec-actions-container">
                    <button
                      className={`btn-inspect-rec ${isSelected ? 'active' : ''}`}
                      onClick={(e) => {
                        e.stopPropagation();
                        inspectRecommendation(rec.recommendation_id);
                      }}
                      title={
                        spatialInfo.type === 'GEOGRAPHIC'
                          ? 'Locate on 3D Cesium globe and inspect alert lineage'
                          : 'Inspect recommendation lineage and corroborated evidence'
                      }
                    >
                      {spatialInfo.type === 'GEOGRAPHIC' ? (
                        <Navigation size={13} className="text-emerald" />
                      ) : (
                        <Eye size={13} />
                      )}
                      <span>
                        {spatialInfo.type === 'GEOGRAPHIC'
                          ? 'Inspect & Locate on Globe'
                          : 'Inspect Lineage'}
                      </span>
                    </button>

                    {!isTerminal ? (
                      <div className="decision-action-buttons" onClick={(e) => e.stopPropagation()}>
                        <button
                          className="btn-approve-action"
                          disabled={isActionInProgress || isExpired}
                          onClick={() => handleDecisionSubmit(rec.recommendation_id, 'APPROVED')}
                          title={
                            isExpired
                              ? 'Recommendation has expired and cannot be approved'
                              : 'Submit human operator approval'
                          }
                        >
                          {isSubmitting ? (
                            <Loader2 size={13} className="spin" />
                          ) : (
                            <CheckCircle size={13} />
                          )}
                          <span>
                            {isSubmitting ? 'Submitting...' : isAwaiting ? 'Awaiting...' : 'Approve'}
                          </span>
                        </button>
                        <button
                          className="btn-reject-action"
                          disabled={isActionInProgress || isExpired}
                          onClick={() => handleDecisionSubmit(rec.recommendation_id, 'REJECTED')}
                          title={
                            isExpired
                              ? 'Recommendation has expired and cannot be rejected'
                              : 'Submit human operator rejection'
                          }
                        >
                          {isSubmitting ? (
                            <Loader2 size={13} className="spin" />
                          ) : (
                            <XCircle size={13} />
                          )}
                          <span>
                            {isSubmitting ? 'Submitting...' : isAwaiting ? 'Awaiting...' : 'Reject'}
                          </span>
                        </button>
                      </div>
                    ) : (
                      <div className="locked-decision-buttons locked-gate-banner">
                        {isExpired && <Lock size={12} className="text-amber" />}
                        <span className="text-muted text-xs font-mono">
                          {isExpired
                            ? 'EXPIRED (Gate Locked — Non-Actionable)'
                            : isApproved
                            ? 'APPROVED'
                            : 'REJECTED'}
                        </span>
                      </div>
                    )}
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
