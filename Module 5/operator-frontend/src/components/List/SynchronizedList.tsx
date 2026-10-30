import React from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { FreshnessBadge } from '../Common/FreshnessBadge';
import { FreshnessLevel } from '../../types/operational_state';

export const SynchronizedList: React.FC = () => {
  const { entities, selectedEntityId, setSelectedEntityId, streamVersion } = useOperationalState();
  const entityList = Object.values(entities);

  const formatCoords = (coords?: { lat?: number; lon?: number; x?: number; y?: number }) => {
    if (!coords) return 'No Spatial Fix';
    if (coords.lat !== undefined && coords.lon !== undefined) {
      return `${coords.lat.toFixed(4)}, ${coords.lon.toFixed(4)}`;
    }
    if (coords.x !== undefined && coords.y !== undefined) {
      return `X:${coords.x.toFixed(2)}, Y:${coords.y.toFixed(2)}`;
    }
    return 'Uncalibrated';
  };

  const getFreshnessLevel = (status: string): FreshnessLevel => {
    switch (status) {
      case 'ACTIVE':
        return 'FRESH';
      case 'DEGRADED':
        return 'DEGRADED';
      case 'STALE':
        return 'STALE';
      default:
        return 'UNKNOWN';
    }
  };

  return (
    <div className="synchronized-list-panel">
      <div className="panel-header">
        <h3>Synchronized Entity Registry</h3>
        <span className="version-tag">Version: v{streamVersion}</span>
      </div>

      <div className="table-responsive">
        <table className="operational-table">
          <thead>
            <tr>
              <th>ID</th>
              <th>Type</th>
              <th>Coordinates</th>
              <th>Confidence</th>
              <th>Freshness</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {entityList.length === 0 ? (
              <tr>
                <td colSpan={6} className="empty-state-cell">
                  No entities currently committed to operational state.
                  <br />
                  <span className="subtext">
                    Awaiting verified event streams from upstream modules (Modules 1–4).
                  </span>
                </td>
              </tr>
            ) : (
              entityList.map((entity) => {
                const isSelected = entity.entity_id === selectedEntityId;
                return (
                  <tr
                    key={entity.entity_id}
                    className={isSelected ? 'row-selected' : ''}
                    onClick={() => setSelectedEntityId(entity.entity_id)}
                  >
                    <td className="font-mono text-truncate" title={entity.entity_id}>
                      {entity.entity_id.substring(0, 8)}...
                    </td>
                    <td>{entity.entity_type}</td>
                    <td className="font-mono">{formatCoords(entity.coordinates)}</td>
                    <td>{(entity.confidence * 100).toFixed(0)}%</td>
                    <td>
                      <FreshnessBadge
                        level={getFreshnessLevel(entity.status)}
                        lastObservedAt={entity.last_observed_at}
                      />
                    </td>
                    <td>
                      <button
                        className={`btn-select ${isSelected ? 'active' : ''}`}
                        onClick={(e) => {
                          e.stopPropagation();
                          setSelectedEntityId(isSelected ? null : entity.entity_id);
                        }}
                      >
                        {isSelected ? 'Deselect' : 'Inspect'}
                      </button>
                    </td>
                  </tr>
                );
              })
            )}
          </tbody>
        </table>
      </div>
    </div>
  );
};

