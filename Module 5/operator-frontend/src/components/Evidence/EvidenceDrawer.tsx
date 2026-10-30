import React from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { FileCode, Hash, X, ShieldAlert } from 'lucide-react';

export const EvidenceDrawer: React.FC = () => {
  const { selectedEntityId, setSelectedEntityId, entities } = useOperationalState();
  const selectedEntity = selectedEntityId ? entities[selectedEntityId] : null;

  if (!selectedEntity) {
    return (
      <div className="evidence-drawer-empty">
        <div className="empty-content">
          <FileCode size={24} className="icon-subtle" />
          <h4>Evidence & Lineage Inspection</h4>
          <p>Select an entity or marker to inspect cryptographic hashes, parent frames, and provenance records.</p>
        </div>
      </div>
    );
  }

  return (
    <div className="evidence-drawer">
      <div className="drawer-header">
        <div className="header-info">
          <h4>Evidence Record</h4>
          <span className="entity-id-tag font-mono">{selectedEntity.entity_id}</span>
        </div>
        <button
          onClick={() => setSelectedEntityId(null)}
          className="btn-close"
          aria-label="Close evidence drawer"
        >
          <X size={16} />
        </button>
      </div>

      <div className="drawer-body">
        <div className="evidence-section">
          <h5>Entity Provenance</h5>
          <div className="provenance-grid">
            <div className="grid-item">
              <span className="item-label">Type:</span>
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
            <div className="grid-item">
              <span className="item-label">Observed At:</span>
              <span className="item-value font-mono">{selectedEntity.last_observed_at}</span>
            </div>
          </div>
        </div>

        <div className="evidence-section">
          <h5>Cryptographic Hashes</h5>
          {selectedEntity.evidence_hashes && selectedEntity.evidence_hashes.length > 0 ? (
            <ul className="hash-list">
              {selectedEntity.evidence_hashes.map((hash, idx) => (
                <li key={idx} className="hash-item font-mono">
                  <Hash size={12} />
                  <span>{hash}</span>
                </li>
              ))}
            </ul>
          ) : (
            <div className="empty-hashes">
              <ShieldAlert size={14} />
              <span>No evidence hashes attached to this entity record.</span>
            </div>
          )}
        </div>

        <div className="evidence-section">
          <h5>Raw Attributes Payload</h5>
          <pre className="json-viewer font-mono">
            {JSON.stringify(selectedEntity.attributes || {}, null, 2)}
          </pre>
        </div>
      </div>
    </div>
  );
};

