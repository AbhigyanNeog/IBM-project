import React from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { FileCode, Hash, X, ShieldAlert, Layers, AlertTriangle, ShieldCheck } from 'lucide-react';

export const EvidenceDrawer: React.FC = () => {
  const {
    selectedEntityId,
    setSelectedEntityId,
    selectedAlertId,
    setSelectedAlertId,
    selectedRecommendationId,
    setSelectedRecommendationId,
    entities,
    alerts,
    recommendations,
  } = useOperationalState();

  const selectedEntity = selectedEntityId ? entities[selectedEntityId] : null;
  const selectedAlert = selectedAlertId ? alerts[selectedAlertId] : null;
  const selectedRec = selectedRecommendationId ? recommendations[selectedRecommendationId] : null;

  const hasSelection = selectedEntity || selectedAlert || selectedRec;

  if (!hasSelection) {
    return (
      <div className="evidence-drawer-empty">
        <div className="empty-content">
          <FileCode size={24} className="icon-subtle" />
          <h4>Evidence & Lineage Inspection</h4>
          <p>
            Select any entity in the registry, domain alert, or recommendation proposal to inspect
            cryptographic hashes, parent frames, and verified cross-module provenance.
          </p>
        </div>
      </div>
    );
  }

  // --- 1. Entity Evidence Rendering ---
  if (selectedEntity) {
    const attrs = selectedEntity.attributes || {};
    const sourceModule = (attrs.source_module as string) || (selectedEntity.entity_id.startsWith('threat-') ? 'Module 3' : 'Module 1');
    const originalEventId = (attrs.event_id as string) || selectedEntity.entity_id;
    const parentFrameId = (attrs.parent_frame_id as string) || (attrs.frame_ref as string) || (attrs.derived_from_alert as string);

    return (
      <div className="evidence-drawer">
        <div className="drawer-header">
          <div className="header-info">
            <span className="drawer-category">ENTITY LINEAGE RECORD</span>
            <h4 className="font-mono text-truncate" title={selectedEntity.entity_id}>
              {selectedEntity.entity_id}
            </h4>
          </div>
          <button onClick={() => setSelectedEntityId(null)} className="btn-close" aria-label="Close evidence drawer">
            <X size={16} />
          </button>
        </div>

        <div className="drawer-body">
          {/* Provenance Overview */}
          <div className="evidence-section">
            <h5>
              <Layers size={13} />
              <span>Entity Provenance</span>
            </h5>
            <div className="provenance-grid">
              <div className="grid-item">
                <span className="item-label">Source Module:</span>
                <span className="item-value font-semibold text-cyan">{sourceModule}</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Entity Type:</span>
                <span className="item-value">{selectedEntity.entity_type}</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Status:</span>
                <span className="item-value">{selectedEntity.status}</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Confidence:</span>
                <span className="item-value">{(selectedEntity.confidence * 100).toFixed(1)}%</span>
              </div>
              <div className="grid-item full-width">
                <span className="item-label">Original Event ID:</span>
                <span className="item-value font-mono text-truncate" title={originalEventId}>
                  {originalEventId}
                </span>
              </div>
              {parentFrameId && (
                <div className="grid-item full-width">
                  <span className="item-label">Parent Frame / Alert:</span>
                  <span className="item-value font-mono text-truncate" title={parentFrameId}>
                    {parentFrameId}
                  </span>
                </div>
              )}
              <div className="grid-item full-width">
                <span className="item-label">Observed At:</span>
                <span className="item-value font-mono text-truncate">
                  {selectedEntity.last_observed_at || 'Not recorded'}
                </span>
              </div>
            </div>
          </div>

          {/* Cryptographic Evidence Hashes */}
          <div className="evidence-section">
            <h5>
              <Hash size={13} />
              <span>Cryptographic Evidence Hashes</span>
            </h5>
            {selectedEntity.evidence_hashes && selectedEntity.evidence_hashes.length > 0 ? (
              <ul className="hash-list">
                {selectedEntity.evidence_hashes.map((hash, idx) => (
                  <li key={idx} className="hash-item font-mono text-truncate" title={hash}>
                    <Hash size={12} className="hash-icon" />
                    <span>{hash}</span>
                  </li>
                ))}
              </ul>
            ) : (
              <div className="empty-hashes">
                <ShieldAlert size={14} />
                <span>No cryptographic hashes attached to this record.</span>
              </div>
            )}
          </div>

          {/* Raw Attributes JSON */}
          <div className="evidence-section">
            <h5>
              <FileCode size={13} />
              <span>Full Raw Attributes Payload</span>
            </h5>
            <pre className="json-viewer font-mono">
              {JSON.stringify(attrs, null, 2)}
            </pre>
          </div>
        </div>
      </div>
    );
  }

  // --- 2. Alert Evidence Rendering ---
  if (selectedAlert) {
    const attrs = selectedAlert.attributes || {};
    return (
      <div className="evidence-drawer">
        <div className="drawer-header alert-header">
          <div className="header-info">
            <span className="drawer-category text-rose">DOMAIN ALERT LINEAGE RECORD</span>
            <h4 className="font-mono text-truncate" title={selectedAlert.alert_id}>
              {selectedAlert.alert_id}
            </h4>
          </div>
          <button onClick={() => setSelectedAlertId(null)} className="btn-close" aria-label="Close evidence drawer">
            <X size={16} />
          </button>
        </div>

        <div className="drawer-body">
          <div className="evidence-section">
            <h5>
              <AlertTriangle size={13} className="text-rose" />
              <span>Fusion Alert Provenance</span>
            </h5>
            <div className="provenance-grid">
              <div className="grid-item">
                <span className="item-label">Source Module:</span>
                <span className="item-value font-semibold text-rose">Module 3 (Domain Fusion)</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Risk Level:</span>
                <span className="item-value text-rose font-semibold">{selectedAlert.risk_level}</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Confidence:</span>
                <span className="item-value">{(selectedAlert.confidence * 100).toFixed(1)}%</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Zone:</span>
                <span className="item-value">{String(attrs.zone || 'OSM Sector')}</span>
              </div>
              <div className="grid-item full-width">
                <span className="item-label">Explanation:</span>
                <span className="item-value">{selectedAlert.explanation}</span>
              </div>
              <div className="grid-item full-width">
                <span className="item-label">Created At:</span>
                <span className="item-value font-mono">{selectedAlert.created_at}</span>
              </div>
              <div className="grid-item full-width">
                <span className="item-label">Valid Until:</span>
                <span className="item-value font-mono">{selectedAlert.valid_until}</span>
              </div>
            </div>
          </div>

          <div className="evidence-section">
            <h5>
              <Hash size={13} />
              <span>Corroboration Evidence & Hashes</span>
            </h5>
            <div className="hash-item font-mono" title={selectedAlert.evidence_hash}>
              <Hash size={12} className="hash-icon" />
              <span>{selectedAlert.evidence_hash || 'None'}</span>
            </div>
            {selectedAlert.supporting_entity_ids && (
              <div className="supporting-events-list">
                <span className="item-label">Supporting Input Events ({selectedAlert.supporting_entity_ids.length}):</span>
                {selectedAlert.supporting_entity_ids.map((id, idx) => (
                  <div key={idx} className="sub-event font-mono text-truncate" title={id}>
                    • {id}
                  </div>
                ))}
              </div>
            )}
          </div>

          <div className="evidence-section">
            <h5>
              <FileCode size={13} />
              <span>Spatial Estimate & Payload</span>
            </h5>
            <pre className="json-viewer font-mono">
              {JSON.stringify({ spatial_estimate: selectedAlert.spatial_estimate, attributes: attrs }, null, 2)}
            </pre>
          </div>
        </div>
      </div>
    );
  }

  // --- 3. Recommendation Evidence Rendering ---
  if (selectedRec) {
    const attrs = selectedRec.attributes || {};
    return (
      <div className="evidence-drawer">
        <div className="drawer-header rec-header">
          <div className="header-info">
            <span className="drawer-category text-amber">OPERATOR PROPOSAL LINEAGE RECORD</span>
            <h4 className="font-mono text-truncate" title={selectedRec.recommendation_id}>
              {selectedRec.recommendation_id}
            </h4>
          </div>
          <button onClick={() => setSelectedRecommendationId(null)} className="btn-close" aria-label="Close evidence drawer">
            <X size={16} />
          </button>
        </div>

        <div className="drawer-body">
          <div className="evidence-section">
            <h5>
              <ShieldCheck size={13} className="text-amber" />
              <span>Proposal Provenance</span>
            </h5>
            <div className="provenance-grid">
              <div className="grid-item">
                <span className="item-label">Source Module:</span>
                <span className="item-value font-semibold text-amber">Module 4 (Central Approval AI)</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Proposed Task:</span>
                <span className="item-value font-semibold text-cyan">{selectedRec.proposed_task}</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Status:</span>
                <span className="item-value text-amber">{selectedRec.status}</span>
              </div>
              <div className="grid-item">
                <span className="item-label">Gate Status:</span>
                <span className="item-value text-rose font-semibold">{String(attrs.gate_status || 'LOCKED (Stage 2)')}</span>
              </div>
              <div className="grid-item full-width">
                <span className="item-label">Rationale:</span>
                <span className="item-value">{selectedRec.rationale}</span>
              </div>
              <div className="grid-item full-width">
                <span className="item-label">Related Alerts:</span>
                <span className="item-value font-mono text-cyan">
                  {selectedRec.alert_ids?.join(', ') || 'None'}
                </span>
              </div>
              <div className="grid-item full-width">
                <span className="item-label">Policy Version:</span>
                <span className="item-value font-mono">{selectedRec.policy_version}</span>
              </div>
            </div>
          </div>

          <div className="evidence-section">
            <h5>
              <Hash size={13} />
              <span>Immutable Ledger Evidence Hash</span>
            </h5>
            <div className="hash-item font-mono" title={selectedRec.evidence_hash}>
              <Hash size={12} className="hash-icon" />
              <span>{selectedRec.evidence_hash}</span>
            </div>
          </div>

          <div className="evidence-section">
            <h5>
              <FileCode size={13} />
              <span>Raw Recommendation Payload</span>
            </h5>
            <pre className="json-viewer font-mono">
              {JSON.stringify(selectedRec, null, 2)}
            </pre>
          </div>
        </div>
      </div>
    );
  }

  return null;
};
