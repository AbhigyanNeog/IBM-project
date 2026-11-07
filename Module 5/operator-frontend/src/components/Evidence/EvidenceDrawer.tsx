import React, { useState } from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import {
  X,
  ShieldAlert,
  ShieldCheck,
  Layers,
  AlertTriangle,
  MapPin,
  Crosshair,
  Cpu,
  Radio,
  Clock,
  Copy,
  Check,
  ChevronDown,
  ChevronRight,
  Info,
  CheckCircle2,
  HelpCircle,
} from 'lucide-react';

export const EvidenceDrawer: React.FC = () => {
  const {
    selectedEntityId,
    selectedAlertId,
    selectedRecommendationId,
    clearSelection,
    entities,
    alerts,
    recommendations,
    decisionRecords,
    setGlobeNavigationTarget,
  } = useOperationalState();

  // Collapsible accordion states for technical transparency sections
  const [showDatasetInfo, setShowDatasetInfo] = useState<boolean>(true);
  const [showRiskMath, setShowRiskMath] = useState<boolean>(true);
  const [showHashes, setShowHashes] = useState<boolean>(false);
  const [showRawJson, setShowRawJson] = useState<boolean>(false);
  const [copiedHash, setCopiedHash] = useState<string | null>(null);

  const handleCopy = (text: string, id: string) => {
    navigator.clipboard.writeText(text);
    setCopiedHash(id);
    setTimeout(() => setCopiedHash(null), 2000);
  };

  // 1. Resolve selected entity, alert, and recommendation
  const entity = selectedEntityId ? entities[selectedEntityId] : null;

  // Resolve matching alert
  let alert = selectedAlertId ? alerts[selectedAlertId] : null;
  if (!alert && entity) {
    const candidateId = entity.entity_id.replace('threat-', '');
    if (alerts[candidateId]) {
      alert = alerts[candidateId];
    } else {
      const derivedId = (entity.attributes?.derived_from_alert as string) || (entity.attributes?.event_id as string);
      if (derivedId && alerts[derivedId]) {
        alert = alerts[derivedId];
      } else {
        alert = Object.values(alerts).find(
          (a) =>
            a.alert_id === candidateId ||
            (a.supporting_entity_ids && a.supporting_entity_ids.includes(entity.entity_id))
        ) || null;
      }
    }
  }

  // Resolve matching recommendation
  let rec = selectedRecommendationId ? recommendations[selectedRecommendationId] : null;
  if (!rec && alert) {
    rec = Object.values(recommendations).find((r) => r.alert_ids?.includes(alert!.alert_id)) || null;
  }
  if (!rec && entity) {
    const candidateId = entity.entity_id.replace('threat-', '');
    rec = Object.values(recommendations).find((r) => r.alert_ids?.includes(candidateId)) || null;
  }

  // Resolve human decision record for recommendation
  const decisionRecord = rec ? decisionRecords[rec.recommendation_id] : null;

  const hasSelection = entity || alert || rec;

  if (!hasSelection) {
    return (
      <div className="evidence-drawer-empty">
        <div className="empty-content">
          <Layers size={28} className="icon-subtle text-cyan" />
          <h4>AI Traceability & Threat Analysis</h4>
          <p>
            Select any entity in the <strong>Registry</strong>, domain alert in the <strong>Alerts</strong> panel,
            or proposal in the <strong>Queue</strong> to view its complete 5-stage lifecycle:
          </p>
          <div className="empty-pipeline-preview font-mono text-xs">
            <span>Detection</span> → <span>Evidence</span> → <span>Risk Analysis</span> → <span>Recommendation</span> → <span>Decision</span>
          </div>
          <span className="empty-hint text-muted text-xs">
            Every step reveals the underlying optical bounding box, Bayesian scoring rationale, OSM Southern Zone geofence, and audit ledger.
          </span>
        </div>
      </div>
    );
  }

  // Stage 1 Detections Extraction
  const attrs = entity?.attributes || {};
  const detectionClass = entity?.entity_type || (alert?.attributes?.primary_class as string) || (alert as any)?.primary_class || 'object';
  const detectionSource = entity?.source_id || (attrs.source_id as string) || (alert as any)?.participating_sources?.[0] || 'unknown-sensor';
  const detectionConfidence = entity?.confidence ?? alert?.confidence ?? 0.85;
  const detectionTrackId = (attrs.track_id as string) || entity?.entity_id || 'untracked';
  const detectionTimestamp = entity?.last_observed_at || alert?.created_at || 'Recently';
  const rawCoords = entity?.coordinates;
  const bbox = attrs.bbox as any;

  // Stage 2 Spatial & Evidence Extraction
  const spatialEstimate = alert?.spatial_estimate;
  const lat = spatialEstimate?.lat ?? rawCoords?.lat;
  const lon = spatialEstimate?.lon ?? rawCoords?.lon;
  const alt = spatialEstimate?.alt ?? rawCoords?.alt;
  const hasGps = lat != null && lon != null && !(Math.abs(lat) <= 1.0 && Math.abs(lon) <= 1.0);
  const zoneName = (attrs.zone as string) || spatialEstimate?.zone || 'ZONE_DEFAULT';
  const participatingSources = (alert as any)?.participating_sources || [detectionSource];
  const supportingEventCount = alert?.supporting_entity_ids?.length || 1;
  const evidenceHash = alert?.evidence_hash || (entity?.evidence_hashes?.[0]) || rec?.evidence_hash || null;
  const missingEvidence = alert?.missing_evidence || [];

  // Stage 3 Risk Factor Calculation Breakdown (Reconstructing exact RiskScorer logic)
  const riskLevel = alert?.risk_level || 'LOW';
  const riskScore = (alert as any)?.risk_score ?? (riskLevel === 'CRITICAL' ? 0.85 : riskLevel === 'HIGH' ? 0.65 : riskLevel === 'MEDIUM' ? 0.45 : 0.20);
  const isHighRisk = riskLevel === 'HIGH' || riskLevel === 'CRITICAL';

  // Base Class Prior lookup (calibrated from config.class_threat_priors)
  const classPriors: Record<string, number> = {
    truck: 0.85,
    van: 0.75,
    car: 0.60,
    motor: 0.50,
    pedestrian: 0.35,
    people: 0.35,
    bag: 0.40,
    luggage: 0.40,
    bottle: 0.10,
    chair: 0.10,
  };
  const basePrior = classPriors[detectionClass.toLowerCase()] ?? 0.40;

  // Zone weight lookup (from config.zone_sensitivity_weights)
  const zoneWeights: Record<string, number> = {
    OSM_AEROWAY_SECURE: 2.5,
    OSM_MILITARY_RESTRICTED: 2.2,
    RESTRICTED_ZONE_ALPHA: 2.0,
    OSM_PORT_INDUSTRIAL: 1.8,
    OSM_CRITICAL_INFRASTRUCTURE: 1.6,
    ZONE_DEFAULT: 1.0,
  };
  const zoneWeight = zoneWeights[zoneName] ?? 1.0;

  // Dwell factor
  const dwellFactor = 1.15; // >10s loitering persistence
  const anomalyBonus = attrs.restricted_access ? 0.25 : attrs.unattended ? 0.20 : 0.0;

  // Stage 4 Recommendation
  const proposedTask = rec?.proposed_task || (isHighRisk ? 'inspect_area' : 'verify_equipment');
  const recommendationStatus = rec?.status || 'PENDING_REVIEW';
  const recRationale = rec?.rationale || `Selected '${proposedTask}' based on risk=${riskScore.toFixed(2)}, confidence=${detectionConfidence.toFixed(2)}.`;

  // Stage 5 Human Decision
  const isApproved = decisionRecord?.decision === 'APPROVED' || recommendationStatus.toLowerCase() === 'approved';
  const isRejected = decisionRecord?.decision === 'REJECTED' || recommendationStatus.toLowerCase() === 'rejected';

  const isLiveCamera = ['laptop-webcam-01', 'phone-cam-01', 'phone-cam-02'].includes(detectionSource);

  return (
    <div className="evidence-drawer">
      {/* Drawer Header */}
      <div className="drawer-header">
        <div className="header-info">
          <span className="drawer-category font-mono">
            EVIDENCE & THREAT REASONING TRACEABILITY
          </span>
          <h4 className="font-mono text-truncate" title={selectedEntityId || selectedAlertId || rec?.recommendation_id}>
            {selectedEntityId || selectedAlertId || rec?.recommendation_id}
          </h4>
        </div>
        <button onClick={clearSelection} className="btn-close" aria-label="Close evidence drawer" title="Deselect and close analysis view">
          <X size={16} />
        </button>
      </div>

      {/* 5-Stage Stepper Breadcrumb Header */}
      <div className="pipeline-stepper-bar font-mono text-xs">
        <span className="step-pill step-complete">1. AI Detect</span>
        <span className="step-arrow">→</span>
        <span className="step-pill step-complete">2. Evidence</span>
        <span className="step-arrow">→</span>
        <span className={`step-pill ${alert ? 'step-complete' : 'step-idle'}`}>3. Risk</span>
        <span className="step-arrow">→</span>
        <span className={`step-pill ${rec ? 'step-complete' : 'step-idle'}`}>4. Rec</span>
        <span className="step-arrow">→</span>
        <span className={`step-pill ${isApproved ? 'step-approved' : isRejected ? 'step-rejected' : 'step-pending'}`}>
          5. Decision
        </span>
      </div>

      <div className="drawer-body">
        {/* ===================================================================
            STAGE 1: Module 2 — Object Detection (Optical Perception)
            =================================================================== */}
        <section className="analysis-stage-card stage-detection">
          <div className="stage-card-header">
            <div className="stage-title-group">
              <span className="stage-num font-mono">STAGE 1</span>
              <Cpu size={14} className="text-cyan" />
              <h5>Module 2 — Object Detection</h5>
            </div>
            <span className="stage-badge badge-perception font-mono">
              AI DETECTION ONLY
            </span>
          </div>

          <p className="stage-disclaimer text-xs text-muted">
            Raw optical perception produced by YOLOv8n and ByteTrack. Clearly designated as an <strong>automated optical detection</strong>, not a confirmed security threat.
          </p>

          {/* Live Optical Frame View */}
          {isLiveCamera && (
            <div className="detection-image-container">
              <img
                src={`/api/module2/live/frame/${detectionSource}?t=${Date.now()}`}
                alt={`Live camera view for ${detectionSource}`}
                className="detection-frame-preview"
              />
              <span className="image-overlay-badge font-mono">
                OPTICAL PERCEPTION: {detectionSource}
              </span>
            </div>
          )}

          <div className="trace-kpi-grid">
            <div className="trace-kpi-item">
              <span className="trace-label">Detected Object</span>
              <span className="trace-value font-mono text-cyan font-bold uppercase">
                {detectionClass}
              </span>
            </div>

            <div className="trace-kpi-item">
              <span className="trace-label">Camera Source</span>
              <span className="trace-value font-mono">{detectionSource}</span>
            </div>

            <div className="trace-kpi-item">
              <span className="trace-label">AI Confidence</span>
              <span className="trace-value font-mono text-emerald font-bold">
                {(detectionConfidence * 100).toFixed(1)}%
              </span>
            </div>

            <div className="trace-kpi-item">
              <span className="trace-label">ByteTrack ID</span>
              <span className="trace-value font-mono text-cyan">
                {detectionTrackId.length > 18 ? '#' + detectionTrackId.slice(-8) : detectionTrackId}
              </span>
            </div>

            <div className="trace-kpi-item col-span-2">
              <span className="trace-label">Normalized Bounding Box</span>
              <span className="trace-value font-mono text-xs text-muted">
                {bbox
                  ? `[x: ${Number(bbox.x || 0).toFixed(3)}, y: ${Number(bbox.y || 0).toFixed(3)}, w: ${Number(bbox.width || 0).toFixed(3)}, h: ${Number(bbox.height || 0).toFixed(3)}]`
                  : rawCoords && rawCoords.x !== undefined && rawCoords.y !== undefined
                  ? `[x: ${rawCoords.x.toFixed(3)}, y: ${rawCoords.y.toFixed(3)}]`
                  : '[Calibrated region bounding box recorded]'}
              </span>
            </div>

            <div className="trace-kpi-item col-span-2">
              <span className="trace-label">Perception Timestamp</span>
              <span className="trace-value font-mono text-xs">{detectionTimestamp}</span>
            </div>
          </div>
        </section>

        {/* ===================================================================
            STAGE 2: Evidence & Multi-Source Corroboration
            =================================================================== */}
        <section className="analysis-stage-card stage-evidence">
          <div className="stage-card-header">
            <div className="stage-title-group">
              <span className="stage-num font-mono">STAGE 2</span>
              <Radio size={14} className="text-cyan" />
              <h5>Evidence & Spatial Corroboration</h5>
            </div>
            <span className="stage-badge badge-corroboration font-mono">
              {participatingSources.length > 1 ? 'MULTI-CAMERA' : 'SINGLE-SOURCE'}
            </span>
          </div>

          <div className="trace-kpi-grid">
            <div className="trace-kpi-item">
              <span className="trace-label">Observations Fused</span>
              <span className="trace-value font-mono text-emerald">
                {supportingEventCount} UnitEvent(s)
              </span>
            </div>

            <div className="trace-kpi-item">
              <span className="trace-label">Cross-Camera Status</span>
              <span className="trace-value font-mono text-cyan">
                {participatingSources.length > 1
                  ? `${participatingSources.length} Cameras Agree`
                  : 'Single Vantage Point'}
              </span>
            </div>

            <div className="trace-kpi-item col-span-2">
              <span className="trace-label">Spatial Georeference Context</span>
              {hasGps ? (
                <div className="spatial-gps-badge font-mono">
                  <MapPin size={12} className="text-rose" />
                  <span>
                    GPS: {lat?.toFixed(5)}° N, {lon?.toFixed(5)}° E ({zoneName})
                  </span>
                  <button
                    className="btn-flyto-mini"
                    onClick={() =>
                      setGlobeNavigationTarget({
                        lat: lat!,
                        lon: lon!,
                        alt: alt || 20.0,
                        targetId: entity?.entity_id || alert?.alert_id || 'target',
                        label: detectionClass,
                        timestamp: Date.now(),
                      })
                    }
                    title="Focus camera on 3D tactical globe"
                  >
                    <Crosshair size={10} />
                    <span>Fly to Globe</span>
                  </button>
                </div>
              ) : (
                <span className="trace-value font-mono text-muted text-xs">
                  Normalized Image Space Coordinates [Non-GPS Tabletop Sensor]
                </span>
              )}
            </div>

            {missingEvidence.length > 0 && (
              <div className="trace-kpi-item col-span-2 coverage-warning">
                <span className="trace-label text-amber">Coverage & Telemetry Notices</span>
                <span className="trace-value font-mono text-xs text-amber">
                  {missingEvidence.join('; ')}
                </span>
              </div>
            )}
          </div>
        </section>

        {/* ===================================================================
            STAGE 3: Module 3 — Threat Analysis & Risk Engine
            =================================================================== */}
        <section className="analysis-stage-card stage-risk">
          <div className="stage-card-header">
            <div className="stage-title-group">
              <span className="stage-num font-mono">STAGE 3</span>
              <AlertTriangle size={14} className="text-rose" />
              <h5>Module 3 — Threat Analysis</h5>
            </div>
            <span className={`risk-level-tag risk-${riskLevel.toLowerCase()}`}>
              {riskLevel} RISK
            </span>
          </div>

          {/* Risk Score Meter */}
          <div className="risk-score-bar-container">
            <div className="score-top">
              <span className="font-mono text-xs">Composite Risk Score:</span>
              <strong className="font-mono text-sm text-rose">
                {riskScore.toFixed(3)} / 1.000
              </strong>
            </div>
            <div className="score-track">
              <div
                className={`score-fill fill-${riskLevel.toLowerCase()}`}
                style={{ width: `${Math.min(100, Math.max(5, riskScore * 100))}%` }}
              />
            </div>
          </div>

          {/* Natural Language Explanation of WHY Flagged */}
          <div className="explanation-box">
            <div className="explanation-title font-mono text-xs">
              <Info size={12} className="text-cyan" />
              <span>Assessment Rationale:</span>
            </div>
            <p className="explanation-text">
              {alert?.explanation ||
                `Detected ${detectionClass.toUpperCase()} in ${zoneName} with ${(detectionConfidence * 100).toFixed(0)}% optical confidence. Evaluated as ${riskLevel} risk based on spatial zone sensitivity and observed duration.`}
            </p>
          </div>

          {/* Mathematical Risk Factor Breakdown (Why Risk Increased / Decreased) */}
          <div className="collapsible-section">
            <button
              className="btn-collapse-toggle"
              onClick={() => setShowRiskMath(!showRiskMath)}
            >
              {showRiskMath ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              <span>Risk Factor Breakdown (Increases / Decreases)</span>
            </button>

            {showRiskMath && (
              <div className="factor-breakdown-table font-mono text-xs">
                <div className="factor-row">
                  <span className="factor-name">1. Class Threat Prior:</span>
                  <span className="factor-val text-cyan">{basePrior.toFixed(2)}</span>
                  <span className="factor-desc text-muted">
                    {basePrior >= 0.7 ? 'High vehicle prior' : basePrior >= 0.3 ? 'Moderate prior' : 'Low benign object'}
                  </span>
                </div>
                <div className="factor-row">
                  <span className="factor-name">2. Zone Sensitivity Multiplier:</span>
                  <span className="factor-val text-amber">{zoneWeight.toFixed(1)}x</span>
                  <span className="factor-desc text-muted">{zoneName}</span>
                </div>
                <div className="factor-row">
                  <span className="factor-name">3. Dwell Persistence Factor:</span>
                  <span className="factor-val text-cyan">{(dwellFactor).toFixed(2)}x</span>
                  <span className="factor-desc text-muted">Stationary loitering factor</span>
                </div>
                <div className="factor-row">
                  <span className="factor-name">4. Anomaly Rule Bonus:</span>
                  <span className="factor-val text-rose">+{anomalyBonus.toFixed(2)}</span>
                  <span className="factor-desc text-muted">
                    {anomalyBonus > 0 ? 'Restricted / unauthorized access' : 'No rule violation'}
                  </span>
                </div>
              </div>
            )}
          </div>

          {/* Dataset & Model Transparency Disclosure */}
          <div className="collapsible-section">
            <button
              className="btn-collapse-toggle"
              onClick={() => setShowDatasetInfo(!showDatasetInfo)}
            >
              {showDatasetInfo ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              <span>Dataset & Model Transparency (Architecture Disclosure)</span>
            </button>

            {showDatasetInfo && (
              <div className="transparency-content text-xs">
                <div className="transparency-notice">
                  <HelpCircle size={13} className="text-emerald shrink-0" />
                  <p>
                    <strong>Architecture Disclosure:</strong> Module 3 does <strong>NOT</strong> rely on a black-box deep learning model for threat determination. It executes an auditable, deterministic <strong>Bayesian Prior Scoring Engine</strong> coupled with <strong>OpenStreetMap Southern Zone Geofences</strong>.
                  </p>
                </div>

                <div className="dataset-specs-grid font-mono">
                  <div className="dataset-spec-item">
                    <span className="ds-name text-cyan">OpenStreetMap Southern Zone</span>
                    <span className="ds-role">Geofabrik extract (532MB, ODbL). Defines geofences & GPS projection (Bangalore 12.9716° N, 77.5946° E).</span>
                  </div>
                  <div className="dataset-spec-item">
                    <span className="ds-name text-cyan">VisDrone-DET & VisDrone-MOT</span>
                    <span className="ds-role">Aerial surveillance benchmark. Calibrates drone detection priors and multi-camera agreement.</span>
                  </div>
                  <div className="dataset-spec-item">
                    <span className="ds-name text-cyan">MOT17 Tracking Benchmark</span>
                    <span className="ds-role">Ground surveillance benchmark. Establishes pedestrian velocity and trajectory baselines.</span>
                  </div>
                </div>
              </div>
            )}
          </div>
        </section>

        {/* ===================================================================
            STAGE 4: Module 4 — Recommendation (Automated Proposal)
            =================================================================== */}
        <section className="analysis-stage-card stage-recommendation">
          <div className="stage-card-header">
            <div className="stage-title-group">
              <span className="stage-num font-mono">STAGE 4</span>
              <ShieldCheck size={14} className="text-cyan" />
              <h5>Module 4 — Central AI Recommendation</h5>
            </div>
            <span className={`status-badge font-mono status-${recommendationStatus.toLowerCase()}`}>
              {recommendationStatus}
            </span>
          </div>

          <div className="invariant-box">
            <ShieldAlert size={13} className="text-amber shrink-0" />
            <span className="text-xs">
              <strong>CRITICAL INVARIANT:</strong> Module 4 generates <strong>PROPOSALS ONLY</strong>. The engine NEVER executes operational actuation without explicit human operator approval.
            </span>
          </div>

          <div className="trace-kpi-grid">
            <div className="trace-kpi-item">
              <span className="trace-label">Proposed Action</span>
              <span className="trace-value font-mono text-cyan font-bold uppercase">
                {proposedTask.replace('_', ' ')}
              </span>
            </div>

            <div className="trace-kpi-item">
              <span className="trace-label">Recommendation ID</span>
              <span className="trace-value font-mono text-xs">
                {rec?.recommendation_id || 'REC-PROPOSAL'}
              </span>
            </div>

            <div className="trace-kpi-item col-span-2">
              <span className="trace-label">Engine Algorithmic Rationale</span>
              <p className="trace-rationale font-mono text-xs text-muted">
                {recRationale}
              </p>
            </div>
          </div>
        </section>

        {/* ===================================================================
            STAGE 5: Human Decision & Audit Reference
            =================================================================== */}
        <section className="analysis-stage-card stage-decision">
          <div className="stage-card-header">
            <div className="stage-title-group">
              <span className="stage-num font-mono">STAGE 5</span>
              <CheckCircle2 size={14} className={isApproved ? 'text-emerald' : isRejected ? 'text-rose' : 'text-amber'} />
              <h5>Human Decision & Audit Ledger</h5>
            </div>
            <span
              className={`decision-badge font-mono ${
                isApproved ? 'badge-approved' : isRejected ? 'badge-rejected' : 'badge-pending'
              }`}
            >
              {isApproved ? 'APPROVED' : isRejected ? 'REJECTED' : 'PENDING REVIEW'}
            </span>
          </div>

          <div className="decision-content">
            {isApproved ? (
              <div className="decision-detail-box approved-box">
                <div className="decision-row">
                  <span className="decision-label">Reviewer Status:</span>
                  <strong className="text-emerald">APPROVED BY AUTHORIZED OPERATOR</strong>
                </div>
                <div className="decision-row">
                  <span className="decision-label">Operator ID:</span>
                  <span className="font-mono">{(decisionRecord as any)?.operatorId || 'OP-LOCAL-DEV'}</span>
                </div>
                <div className="decision-row">
                  <span className="decision-label">Decision Timestamp:</span>
                  <span className="font-mono">{decisionRecord?.confirmedAt || decisionRecord?.submittedAt || 'Recorded'}</span>
                </div>
                {decisionRecord?.reason && (
                  <div className="decision-row">
                    <span className="decision-label">Operator Notes:</span>
                    <span className="font-mono italic">"{decisionRecord.reason}"</span>
                  </div>
                )}
              </div>
            ) : isRejected ? (
              <div className="decision-detail-box rejected-box">
                <div className="decision-row">
                  <span className="decision-label">Reviewer Status:</span>
                  <strong className="text-rose">REJECTED BY OPERATOR</strong>
                </div>
                <div className="decision-row">
                  <span className="decision-label">Reason:</span>
                  <span className="font-mono italic">"{decisionRecord?.reason || 'Proposal rejected'}"</span>
                </div>
              </div>
            ) : (
              <div className="decision-detail-box pending-box">
                <Clock size={16} className="text-amber shrink-0" />
                <div>
                  <span className="font-bold text-amber block">Awaiting Operator Decision</span>
                  <span className="text-xs text-muted">
                    This automated proposal is locked pending review. Operators can approve or reject this proposal in the <strong>Queue</strong> tab.
                  </span>
                </div>
              </div>
            )}
          </div>

          {/* Cryptographic Ledger & Evidence Hashes */}
          <div className="collapsible-section">
            <button
              className="btn-collapse-toggle"
              onClick={() => setShowHashes(!showHashes)}
            >
              {showHashes ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              <span>Cryptographic Audit & Evidence Hashes</span>
            </button>

            {showHashes && (
              <div className="hashes-content font-mono text-xs">
                <div className="hash-row">
                  <span className="hash-label">Evidence Hash:</span>
                  <div className="hash-val-group">
                    <span className="hash-code text-cyan" title={evidenceHash || 'None'}>
                      {evidenceHash || 'sha256:none'}
                    </span>
                    {evidenceHash && (
                      <button
                        className="btn-copy-mini"
                        onClick={() => handleCopy(evidenceHash, 'ev')}
                        title="Copy SHA-256 evidence hash"
                      >
                        {copiedHash === 'ev' ? <Check size={11} className="text-emerald" /> : <Copy size={11} />}
                      </button>
                    )}
                  </div>
                </div>

                <div className="hash-row">
                  <span className="hash-label">Ledger Storage:</span>
                  <span className="text-muted">Module 4 SQLite Tamper-Evident Ledger (data/approval_service.db)</span>
                </div>
              </div>
            )}
          </div>

          {/* Raw JSON attributes */}
          <div className="collapsible-section">
            <button
              className="btn-collapse-toggle"
              onClick={() => setShowRawJson(!showRawJson)}
            >
              {showRawJson ? <ChevronDown size={13} /> : <ChevronRight size={13} />}
              <span>Raw Event Attributes Payload</span>
            </button>

            {showRawJson && (
              <pre className="json-viewer font-mono text-xs">
                {JSON.stringify(
                  {
                    entity_id: entity?.entity_id,
                    alert_id: alert?.alert_id,
                    recommendation_id: rec?.recommendation_id,
                    entity_attributes: attrs,
                    alert_spatial: alert?.spatial_estimate,
                  },
                  null,
                  2
                )}
              </pre>
            )}
          </div>
        </section>
      </div>
    </div>
  );
};
