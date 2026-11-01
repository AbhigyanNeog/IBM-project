import React, { useState } from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { FreshnessBadge } from '../Common/FreshnessBadge';
import { FreshnessLevel } from '../../types/operational_state';
import { Globe, Box, Radio, Filter, MapPin } from 'lucide-react';

export const SynchronizedList: React.FC = () => {
  const { entities, selectedEntityId, setSelectedEntityId, streamVersion } = useOperationalState();
  const [selectedModuleFilter, setSelectedModuleFilter] = useState<string>('ALL');

  const allEntities = Object.values(entities);

  // Group by source module
  const module1Count = allEntities.filter(
    (e) => (e.attributes?.source_module as string) === 'Module 1' || e.entity_id.startsWith('sensor-') || e.entity_id.startsWith('frame-')
  ).length;
  const module2Count = allEntities.filter(
    (e) => (e.attributes?.source_module as string) === 'Module 2' || e.entity_id.startsWith('track-')
  ).length;
  const module3Count = allEntities.filter(
    (e) => (e.attributes?.source_module as string) === 'Module 3' || e.entity_id.startsWith('threat-')
  ).length;

  const filteredEntities = allEntities.filter((e) => {
    if (selectedModuleFilter === 'ALL') return true;
    const mod = (e.attributes?.source_module as string) || '';
    if (selectedModuleFilter === 'Module 1') {
      return mod === 'Module 1' || e.entity_id.startsWith('sensor-') || e.entity_id.startsWith('frame-');
    }
    if (selectedModuleFilter === 'Module 2') {
      return mod === 'Module 2' || e.entity_id.startsWith('track-');
    }
    if (selectedModuleFilter === 'Module 3') {
      return mod === 'Module 3' || e.entity_id.startsWith('threat-');
    }
    return true;
  });

  const getSourceModule = (entity: typeof allEntities[0]): string => {
    if (entity.attributes?.source_module) {
      return String(entity.attributes.source_module);
    }
    if (entity.entity_id.startsWith('sensor-') || entity.entity_id.startsWith('frame-')) {
      return 'Module 1';
    }
    if (entity.entity_id.startsWith('track-')) {
      return 'Module 2';
    }
    if (entity.entity_id.startsWith('threat-')) {
      return 'Module 3';
    }
    return 'Unknown';
  };

  const renderSpatialAvailability = (coords?: { lat?: number; lon?: number; x?: number; y?: number }) => {
    if (!coords) {
      return (
        <span className="spatial-tag tag-logical" title="Logical sensor or ingestion frame - No GPS Fix">
          <Radio size={11} />
          <span>Logical (No Fix)</span>
        </span>
      );
    }
    if (typeof coords.lat === 'number' && typeof coords.lon === 'number' && !isNaN(coords.lat) && !isNaN(coords.lon)) {
      return (
        <span className="spatial-tag tag-geographic" title={`Verified GPS WGS-84 Coordinates: ${coords.lat.toFixed(6)}, ${coords.lon.toFixed(6)}`}>
          <Globe size={11} />
          <span>GPS: {coords.lat.toFixed(4)}°, {coords.lon.toFixed(4)}°</span>
        </span>
      );
    }
    if (coords.x !== undefined && coords.y !== undefined) {
      return (
        <span className="spatial-tag tag-image" title={`Normalized image coordinates [0,1]: (${coords.x.toFixed(2)}, ${coords.y.toFixed(2)})`}>
          <Box size={11} />
          <span>Image: ({coords.x.toFixed(2)}, {coords.y.toFixed(2)})</span>
        </span>
      );
    }
    return <span className="spatial-tag tag-logical">Uncalibrated</span>;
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

  const formatTimestamp = (isoString?: string) => {
    if (!isoString) return '—';
    try {
      const d = new Date(isoString);
      return d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }) +
        '.' + String(d.getMilliseconds()).padStart(3, '0');
    } catch {
      return isoString;
    }
  };

  return (
    <div className="synchronized-list-panel">
      <div className="panel-header">
        <div className="header-left-title">
          <h3>Synchronized Entity Registry</h3>
          <span className="count-badge">{filteredEntities.length} of {allEntities.length}</span>
        </div>

        {/* Source Module Filter Tabs */}
        <div className="module-filter-tabs">
          <button
            className={`filter-tab ${selectedModuleFilter === 'ALL' ? 'active' : ''}`}
            onClick={() => setSelectedModuleFilter('ALL')}
          >
            All ({allEntities.length})
          </button>
          <button
            className={`filter-tab mod-1 ${selectedModuleFilter === 'Module 1' ? 'active' : ''}`}
            onClick={() => setSelectedModuleFilter('Module 1')}
            title="Module 1: Trusted Ingestion"
          >
            Module 1 ({module1Count})
          </button>
          <button
            className={`filter-tab mod-2 ${selectedModuleFilter === 'Module 2' ? 'active' : ''}`}
            onClick={() => setSelectedModuleFilter('Module 2')}
            title="Module 2: Unit AI Vision"
          >
            Module 2 ({module2Count})
          </button>
          <button
            className={`filter-tab mod-3 ${selectedModuleFilter === 'Module 3' ? 'active' : ''}`}
            onClick={() => setSelectedModuleFilter('Module 3')}
            title="Module 3: Domain Fusion"
          >
            Module 3 ({module3Count})
          </button>
        </div>

        <span className="version-tag font-mono">Stream: v{streamVersion}</span>
      </div>

      <div className="table-responsive">
        <table className="operational-table">
          <thead>
            <tr>
              <th>Entity ID</th>
              <th>Type</th>
              <th>Source Module</th>
              <th>Spatial Availability</th>
              <th>Status</th>
              <th>Last Observed</th>
              <th>Action</th>
            </tr>
          </thead>
          <tbody>
            {filteredEntities.length === 0 ? (
              <tr>
                <td colSpan={7} className="empty-state-cell">
                  No entities found matching filter: <strong>{selectedModuleFilter}</strong>
                </td>
              </tr>
            ) : (
              filteredEntities.map((entity) => {
                const isSelected = entity.entity_id === selectedEntityId;
                const sourceMod = getSourceModule(entity);
                const hasGps = entity.coordinates?.lat !== undefined && entity.coordinates?.lon !== undefined;

                return (
                  <tr
                    key={entity.entity_id}
                    className={`${isSelected ? 'row-selected' : ''} ${hasGps ? 'row-geographic' : ''}`}
                    onClick={() => setSelectedEntityId(entity.entity_id)}
                  >
                    <td className="font-mono text-truncate" title={entity.entity_id}>
                      <span className="id-prefix">{entity.entity_id.split('-')[0]}-</span>
                      {entity.entity_id.substring(entity.entity_id.indexOf('-') + 1, 26)}
                      {entity.entity_id.length > 26 ? '...' : ''}
                    </td>
                    <td>
                      <span className={`entity-type-badge type-${entity.entity_type}`}>
                        {entity.entity_type}
                      </span>
                    </td>
                    <td>
                      <span className={`module-badge badge-${sourceMod.toLowerCase().replace(' ', '')}`}>
                        {sourceMod}
                      </span>
                    </td>
                    <td>{renderSpatialAvailability(entity.coordinates)}</td>
                    <td>
                      <FreshnessBadge
                        level={getFreshnessLevel(entity.status)}
                        lastObservedAt={entity.last_observed_at}
                      />
                    </td>
                    <td className="font-mono text-muted text-xs" title={entity.last_observed_at}>
                      {formatTimestamp(entity.last_observed_at)}
                    </td>
                    <td>
                      <div className="action-buttons">
                        <button
                          className={`btn-select ${isSelected ? 'active' : ''}`}
                          onClick={(e) => {
                            e.stopPropagation();
                            setSelectedEntityId(isSelected ? null : entity.entity_id);
                          }}
                        >
                          {isSelected ? 'Deselect' : 'Inspect'}
                        </button>
                      </div>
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
