import React, { useState } from 'react';
import {
  ShieldAlert,
  AlertTriangle,
  Navigation,
  Globe,
  Camera,
  CheckCircle,
  XCircle,
  Lock,
  Loader2,
  X,
  Layers,
  Hash,
  MapPin,
  Eye,
  Video,
} from 'lucide-react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { EntityRecord, OperationalAlert, OperationalRecommendation } from '../../types/operational_state';
import { SENSOR_STATIONS } from '../../config/sensorStations';

interface ThreatIntelligenceHUDProps {
  viewer?: unknown;
  selectedEntity: EntityRecord | null;
  selectedAlert: OperationalAlert | null;
  selectedRecommendation: OperationalRecommendation | null;
  onClose: () => void;
  onLocate: (lat: number, lon: number, alt?: number) => void;
  onBackToGlobe: () => void;
  onOpenStreetViewModal?: (target: {
    label: string;
    entityId: string;
    lat: number;
    lon: number;
    alt?: number;
    zone?: string;
  }) => void;
}

export const ThreatIntelligenceHUD: React.FC<ThreatIntelligenceHUDProps> = ({
  selectedEntity,
  selectedAlert,
  selectedRecommendation,
  onClose,
  onLocate,
  onBackToGlobe,
  onOpenStreetViewModal,
}) => {
  const {
    operatorProfile,
    submitDecision,
    decisionRecords,
  } = useOperationalState();

  const [activeTab, setActiveTab] = useState<'overview' | 'lineage' | 'streetview'>('overview');
  const [justification, setJustification] = useState<string>('');
  const [validationError, setValidationError] = useState<string>('');
  const [isSubmitting, setIsSubmitting] = useState<boolean>(false);

  if (!selectedEntity) return null;

  // Check if selected entity is a camera/sensor station
  const isSensorStation = selectedEntity.entity_id.startsWith('STA-') || Object.keys(SENSOR_STATIONS).includes(selectedEntity.entity_id);
  const sensorStation = SENSOR_STATIONS[selectedEntity.entity_id] || Object.values(SENSOR_STATIONS).find(s => s.stationId === selectedEntity.entity_id);

  const coords = selectedEntity.coordinates;
  const hasGps = coords?.lat != null && coords?.lon != null && !(Math.abs(coords.lat) <= 1.0 && Math.abs(coords.lon) <= 1.0);
  const lat = coords?.lat ?? (sensorStation ? sensorStation.coordinates.lat : 0);
  const lon = coords?.lon ?? (sensorStation ? sensorStation.coordinates.lon : 0);
  const alt = coords?.alt ?? (sensorStation ? sensorStation.coordinates.alt : 20.0);

  const isImageSpaceOnly = !hasGps && coords?.x != null && coords?.y != null;

  const attrs = selectedEntity.attributes || {};
  const rawRisk = String(attrs.risk_level || selectedAlert?.risk_level || 'HIGH').toUpperCase();
  const riskScore = Number(attrs.risk_score ?? (rawRisk === 'CRITICAL' ? 0.94 : rawRisk === 'HIGH' ? 0.88 : 0.5));
  const confidence = selectedEntity.confidence || selectedAlert?.confidence || 0.9;
  const classification = String(
    sensorStation
      ? sensorStation.name
      : attrs.primary_class || selectedEntity.entity_type || 'THREAT'
  ).toUpperCase();
  const zone = String(attrs.zone || selectedAlert?.spatial_estimate?.zone || (sensorStation ? 'Bangalore Command Perimeter' : 'RESTRICTED_SECTOR'));
  const explanation = String(
    sensorStation
      ? sensorStation.description
      : attrs.explanation || selectedAlert?.explanation || 'Unauthorized high-risk activity detected'
  );

  const validUntilStr = String(attrs.valid_until || selectedAlert?.valid_until || selectedRecommendation?.valid_until || '');
  const isExpired = validUntilStr ? new Date(validUntilStr).getTime() < Date.now() : false;
  const decRecord = selectedRecommendation ? decisionRecords[selectedRecommendation.recommendation_id] : undefined;

  const normRecStatus = (selectedRecommendation?.status || '').toLowerCase().trim();
  const isApproved = normRecStatus === 'approved' || decRecord?.state === 'confirmed_approved';
  const isRejected = normRecStatus === 'rejected' || decRecord?.state === 'confirmed_rejected';
  const isTerminal = isApproved || isRejected || isExpired;

  const handleDecision = async (decision: 'APPROVED' | 'REJECTED') => {
    if (!selectedRecommendation) return;
    const reasonText = justification.trim();
    if (!reasonText) {
      setValidationError('Mandatory operational justification required before submitting decision.');
      return;
    }
    setValidationError('');
    setIsSubmitting(true);
    try {
      const res = await submitDecision(selectedRecommendation.recommendation_id, decision, reasonText);
      if (!res.success && res.error) {
        setValidationError(res.error);
      }
    } finally {
      setIsSubmitting(false);
    }
  };

  const handleLaunchStreetViewModal = () => {
    if (onOpenStreetViewModal && (hasGps || sensorStation)) {
      onOpenStreetViewModal({
        label: classification,
        entityId: selectedEntity.entity_id,
        lat,
        lon,
        alt,
        zone,
      });
    }
  };

  return (
    <div className="threat-intel-hud-panel" role="region" aria-label="3D Threat Intelligence HUD">
      {/* HUD Header */}
      <div className={`intel-hud-header ${isSensorStation ? 'severity-sensor' : `severity-${rawRisk.toLowerCase()}`}`}>
        <div className="intel-title-group">
          {isSensorStation ? (
            <Video size={18} className="severity-icon text-cyan" />
          ) : (
            <ShieldAlert size={18} className="severity-icon" />
          )}
          <div className="intel-title-text">
            <h4>{classification} {isSensorStation ? '(SENSOR STATION)' : '(THREAT DETECTED)'}</h4>
            <span className="font-mono text-xs intel-entity-id">{selectedEntity.entity_id}</span>
          </div>
        </div>
        <div className="intel-header-badges">
          {isSensorStation ? (
            <span className="intel-risk-pill" style={{ background: 'rgba(6, 182, 212, 0.2)', color: '#38bdf8', borderColor: '#06b6d4' }}>
              MODULE 1 SENSOR
            </span>
          ) : (
            <span className={`intel-risk-pill risk-${rawRisk.toLowerCase()}`}>
              {rawRisk} ({(riskScore * 100).toFixed(0)}%)
            </span>
          )}
          <button onClick={onClose} className="intel-btn-close" aria-label="Close HUD" title="Close HUD panel">
            <X size={15} />
          </button>
        </div>
      </div>

      {/* Quick Action Navigation Bar */}
      <div className="intel-quick-actions">
        {(hasGps || sensorStation) && (
          <button
            className="btn-intel-locate"
            onClick={() => onLocate(lat, lon, alt)}
            title="Smoothly fly 3D camera to target coordinates"
          >
            <Navigation size={12} />
            <span>Locate & Zoom ({(alt + 1200).toFixed(0)}m)</span>
          </button>
        )}
        <button
          className="btn-intel-globe"
          onClick={onBackToGlobe}
          title="Smoothly reset camera to global orbital overview"
        >
          <Globe size={12} />
          <span>Back to Globe Overview</span>
        </button>
        <div className="intel-tab-switchers">
          <button
            className={`btn-intel-tab ${activeTab === 'overview' ? 'active' : ''}`}
            onClick={() => setActiveTab('overview')}
          >
            Intelligence
          </button>
          <button
            className={`btn-intel-tab ${activeTab === 'lineage' ? 'active' : ''}`}
            onClick={() => setActiveTab('lineage')}
          >
            Lineage & Proofs
          </button>
          {(hasGps || sensorStation) && (
            <button
              className={`btn-intel-tab ${activeTab === 'streetview' ? 'active' : ''}`}
              onClick={() => setActiveTab('streetview')}
            >
              Street Imagery
            </button>
          )}
        </div>
      </div>

      {/* Main HUD Body */}
      <div className="intel-hud-body">
        {activeTab === 'overview' && (
          <div className="intel-tab-content">
            {/* Geodetic Location Section */}
            <div className="intel-section">
              <div className="intel-section-title">
                <MapPin size={13} className="text-cyan" />
                <span>Geospatial Target Coordinates (WGS84 EPSG:4326)</span>
              </div>
              {hasGps || sensorStation ? (
                <>
                  <div className="intel-coords-grid font-mono">
                    <div className="coord-item">
                      <span className="coord-label">Latitude:</span>
                      <span className="coord-value text-cyan">{lat.toFixed(6)}° N</span>
                    </div>
                    <div className="coord-item">
                      <span className="coord-label">Longitude:</span>
                      <span className="coord-value text-cyan">{lon.toFixed(6)}° E</span>
                    </div>
                    <div className="coord-item">
                      <span className="coord-label">Altitude:</span>
                      <span className="coord-value">{alt.toFixed(1)} m ASL</span>
                    </div>
                    <div className="coord-item">
                      <span className="coord-label">Sector Zone:</span>
                      <span className="coord-value text-amber">{zone}</span>
                    </div>
                    <div className="coord-item">
                      <span className="coord-label">Confidence:</span>
                      <span className="coord-value">{(confidence * 100).toFixed(1)}%</span>
                    </div>
                    <div className="coord-item">
                      <span className="coord-label">Validity:</span>
                      <span className={`coord-value ${isExpired ? 'text-muted' : 'text-emerald'}`}>
                        {isExpired ? 'EXPIRED' : 'ACTIVE'}
                      </span>
                    </div>
                  </div>
                  {/* Photogrammetric Calibration & Precision Meta */}
                  {attrs.geolocalization && (
                    <div className="mt-2 pt-2 border-t border-slate-700/60 font-mono text-xs flex flex-wrap gap-2 text-slate-300">
                      <span className="px-1.5 py-0.5 rounded bg-cyan-950/60 border border-cyan-800/50 text-cyan-400">
                        Method: {(attrs.geolocalization as any).method || 'IPM Ground Projection'}
                      </span>
                      <span className="px-1.5 py-0.5 rounded bg-emerald-950/60 border border-emerald-800/50 text-emerald-400">
                        Status: {String((attrs.geolocalization as any).calibration_status || 'calibrated').toUpperCase()}
                      </span>
                      {(attrs.geolocalization as any).uncertainty_radius_m && (
                        <span className="px-1.5 py-0.5 rounded bg-slate-800/80 border border-slate-600 text-slate-200">
                          Precision: ±{(attrs.geolocalization as any).uncertainty_radius_m}m
                        </span>
                      )}
                      {(attrs.geolocalization as any).ground_distance_m && (
                        <span className="px-1.5 py-0.5 rounded bg-slate-800/80 border border-slate-600 text-slate-200">
                          Range: {(attrs.geolocalization as any).ground_distance_m}m
                        </span>
                      )}
                    </div>
                  )}
                </>
              ) : isImageSpaceOnly ? (
                <div className="optical-space-notice-box font-mono">
                  <span className="text-amber font-semibold block text-xs">
                    📍 Optical Image Space Only (Non-GPS Sensor Frame)
                  </span>
                  <span className="text-muted text-xs block mt-1">
                    Coordinates: [x: {coords?.x?.toFixed(3)}, y: {coords?.y?.toFixed(3)}] (Normalized Camera Frame).
                  </span>
                  {attrs.geolocalization && (attrs.geolocalization as any).unavailable_reason && (
                    <span className="text-xs text-rose-400 block mt-1">
                      Localization Status: UNAVAILABLE ({String((attrs.geolocalization as any).unavailable_reason)})
                    </span>
                  )}
                  <span className="text-xs text-cyan block mt-1">
                    Geographic coordinates unavailable for raw optical frame. Sensor host: {selectedEntity.source_id}.
                  </span>
                </div>
              ) : (
                <div className="optical-space-notice-box font-mono">
                  <span className="text-muted text-xs">Location Unavailable (Unregistered Telemetry)</span>
                  {attrs.geolocalization && (attrs.geolocalization as any).unavailable_reason && (
                    <span className="text-xs text-rose-400 block mt-1">
                      Reason: {String((attrs.geolocalization as any).unavailable_reason)}
                    </span>
                  )}
                </div>
              )}
            </div>

            {/* Domain Fusion Assessment (Module 3) */}
            {!isSensorStation && (
              <div className="intel-section">
                <div className="intel-section-title">
                  <AlertTriangle size={13} className="text-rose" />
                  <span>Domain Fusion Assessment (Module 3)</span>
                </div>
                <p className="intel-explanation-text">{explanation}</p>
                {selectedAlert?.missing_evidence && selectedAlert.missing_evidence.length > 0 && (
                  <div className="intel-missing-evidence font-mono text-xs">
                    <span className="text-amber font-semibold">Missing Telemetry Evidence:</span>
                    <ul>
                      {selectedAlert.missing_evidence.map((ev, i) => (
                        <li key={i}>{ev}</li>
                      ))}
                    </ul>
                  </div>
                )}
              </div>
            )}

            {/* Module 4 Recommendation & Human Approval */}
            {!isSensorStation && (
              <div className="intel-section">
                <div className="intel-section-title">
                  <ShieldAlert size={13} className="text-cyan" />
                  <span>Module 4 Course of Action & Human Decision</span>
                </div>

                {selectedRecommendation ? (
                  <div className="intel-rec-card">
                    <div className="rec-header-row">
                      <span className="rec-task-tag">{selectedRecommendation.proposed_task}</span>
                      <span className="rec-id-tag font-mono">{selectedRecommendation.recommendation_id}</span>
                      <span className={`rec-status-pill ${isApproved ? 'approved' : isRejected ? 'rejected' : isExpired ? 'expired' : 'pending'}`}>
                        {isApproved ? 'Approved' : isRejected ? 'Rejected' : isExpired ? 'Expired' : 'Pending Review'}
                      </span>
                    </div>

                    <p className="rec-rationale-text">{selectedRecommendation.rationale}</p>

                    {/* Decision Controls if Active */}
                    {!isTerminal ? (
                      <div className="intel-decision-box">
                        <div className="decision-input-row">
                          <label className="text-xs text-muted">Operator Justification ({operatorProfile.operatorId}) (Mandatory):</label>
                          {validationError && <span className="text-rose text-xs">{validationError}</span>}
                        </div>
                        <textarea
                          className={`intel-reason-input ${validationError ? 'error' : ''}`}
                          placeholder="Enter operational justification before approving or rejecting..."
                          value={justification}
                          onChange={(e) => setJustification(e.target.value)}
                          rows={2}
                          disabled={isSubmitting}
                        />
                        <div className="intel-action-buttons">
                          <button
                            className="btn-intel-approve"
                            disabled={isSubmitting || isExpired}
                            onClick={() => handleDecision('APPROVED')}
                          >
                            {isSubmitting ? <Loader2 size={12} className="spin" /> : <CheckCircle size={12} />}
                            <span>Approve Proposal</span>
                          </button>
                          <button
                            className="btn-intel-reject"
                            disabled={isSubmitting || isExpired}
                            onClick={() => handleDecision('REJECTED')}
                          >
                            {isSubmitting ? <Loader2 size={12} className="spin" /> : <XCircle size={12} />}
                            <span>Reject Proposal</span>
                          </button>
                        </div>
                      </div>
                    ) : (
                      <div className="intel-decision-locked">
                        {isExpired ? (
                          <div className="locked-gate-badge">
                            <Lock size={12} className="text-amber" />
                            <span>EXPIRED (Gate Locked — Non-Actionable)</span>
                          </div>
                        ) : (
                          <div className={`confirmed-gate-badge ${isApproved ? 'approved' : 'rejected'}`}>
                            {isApproved ? <CheckCircle size={12} /> : <XCircle size={12} />}
                            <span>Decision {isApproved ? 'APPROVED' : 'REJECTED'} confirmed by Module 4 Ledger</span>
                          </div>
                        )}
                      </div>
                    )}
                  </div>
                ) : (
                  <div className="intel-empty-note">
                    <p>No associated recommendation proposal queued for this threat.</p>
                  </div>
                )}
              </div>
            )}
          </div>
        )}

        {activeTab === 'lineage' && (
          <div className="intel-tab-content">
            <div className="intel-section">
              <div className="intel-section-title">
                <Hash size={13} className="text-cyan" />
                <span>Cryptographic Lineage & Merkle Proofs</span>
              </div>
              <div className="lineage-item">
                <span className="lineage-label">Alert Evidence Hash:</span>
                <span className="lineage-hash font-mono text-cyan" title={selectedAlert?.evidence_hash || ''}>
                  {selectedAlert?.evidence_hash || 'None'}
                </span>
              </div>
              {selectedRecommendation && (
                <div className="lineage-item">
                  <span className="lineage-label">Proposal Digest:</span>
                  <span className="lineage-hash font-mono text-amber" title={selectedRecommendation.evidence_hash}>
                    {selectedRecommendation.evidence_hash}
                  </span>
                </div>
              )}
            </div>

            <div className="intel-section">
              <div className="intel-section-title">
                <Layers size={13} className="text-cyan" />
                <span>Multi-Source Provenance Graph</span>
              </div>
              <div className="provenance-trail">
                <div className="trail-step">
                  <span className="step-num">M1/M2</span>
                  <span className="step-desc">Sensors & YOLOv8n Unit AI: {selectedAlert?.supporting_entity_ids?.length || 1} observation(s)</span>
                </div>
                <div className="trail-arrow">↓</div>
                <div className="trail-step">
                  <span className="step-num">M3</span>
                  <span className="step-desc">Domain Fusion & Risk Engine (Alert: {selectedAlert?.alert_id || selectedEntity.entity_id})</span>
                </div>
                <div className="trail-arrow">↓</div>
                <div className="trail-step">
                  <span className="step-num">M4</span>
                  <span className="step-desc">Central Approval AI: Proposal {selectedRecommendation?.recommendation_id || 'N/A'}</span>
                </div>
                <div className="trail-arrow">↓</div>
                <div className="trail-step">
                  <span className="step-num">M5/M6</span>
                  <span className="step-desc">Human-in-the-Loop Gateway & 3D God's Eye Visualization</span>
                </div>
              </div>
            </div>
          </div>
        )}

        {activeTab === 'streetview' && (
          <div className="intel-tab-content">
            <div className="intel-section">
              <div className="intel-section-title">
                <Camera size={13} className="text-cyan" />
                <span>Ground-Level & Tactical Sector Imagery</span>
              </div>

              {hasGps || sensorStation ? (
                <div className="streetview-status-card">
                  <div className="status-badge-row">
                    <span className="status-indicator-online" />
                    <span className="font-semibold text-xs">
                      Geographic Sector: [{lat.toFixed(4)}° N, {lon.toFixed(4)}° E]
                    </span>
                  </div>

                  <p className="streetview-explanation text-xs">
                    Target is georeferenced in <strong>{zone}</strong>. Ground-level reconnaissance provides street network topology, nearby arterial routes, and sector landmarks.
                  </p>

                  <div className="streetview-actions-row mt-2">
                    <button
                      onClick={handleLaunchStreetViewModal}
                      className="btn-launch-streetview"
                      title="Launch full street-level exploration with 360° imagery"
                    >
                      <Eye size={13} />
                      <span>Launch Full Street-Level Reconnaissance</span>
                    </button>
                  </div>

                  <div className="streetview-fallback-notice mt-2">
                    <CheckCircle size={14} className="text-emerald" />
                    <span>
                      High-Resolution Tactical Street & Orbital Imagery Active for this sector.
                    </span>
                  </div>
                </div>
              ) : (
                <div className="optical-space-notice-box font-mono">
                  <span className="text-amber font-semibold block text-xs">
                    Street View Unavailable for Optical Space
                  </span>
                  <span className="text-muted text-xs block mt-1">
                    This entity has image-relative bounding box coordinates only. Street-level exploration requires WGS-84 GPS coordinates.
                  </span>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
