import React, { useState } from 'react';
import { useOperationalState } from '../../context/OperationalStateContext';
import { FreshnessBadge } from '../Common/FreshnessBadge';
import { FreshnessLevel } from '../../types/operational_state';
import { Globe, Box, Radio, Search, X, Cpu, ShieldAlert, Layers } from 'lucide-react';

export const SynchronizedList: React.FC = () => {
  const { entities, selectedEntityId, setSelectedEntityId, streamVersion } = useOperationalState();
  const [viewScope, setViewScope] = useState<'global' | 'module2' | 'module3'>('global');
  const [selectedModuleFilter, setSelectedModuleFilter] = useState<string>('ALL');
  const [searchQuery, setSearchQuery] = useState<string>('');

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

  const filteredEntities = allEntities.filter((e) => {
    const mod = getSourceModule(e);

    // 1. Scope filter
    if (viewScope === 'module2' && mod !== 'Module 2') return false;
    if (viewScope === 'module3' && mod !== 'Module 3') return false;

    // 2. Sub-module filter in global scope
    if (viewScope === 'global' && selectedModuleFilter !== 'ALL') {
      if (selectedModuleFilter !== mod) return false;
    }

    // 3. Search query filter
    if (searchQuery.trim()) {
      const q = searchQuery.toLowerCase();
      const matchId = e.entity_id.toLowerCase().includes(q);
      const matchType = e.entity_type.toLowerCase().includes(q);
      const matchZone = String(e.attributes?.zone || '').toLowerCase().includes(q);
      const matchSource = String(e.source_id || e.attributes?.source_id || '').toLowerCase().includes(q);
      if (!matchId && !matchType && !matchZone && !matchSource) return false;
    }
    return true;
  });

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
        {/* Scope View Switcher: Global Registry / Module 2 AI Detections / Module 3 Fused Threats */}
        <div className="registry-scope-pills" role="tablist" aria-label="Entity Scope Views">
          <button
            className={`scope-pill ${viewScope === 'global' ? 'active' : ''}`}
            onClick={() => setViewScope('global')}
            title="Unified Operational Picture (All Entities)"
          >
            <Layers size={12} />
            <span>Global Registry</span>
            <span className="scope-count">{allEntities.length}</span>
          </button>

          <button
            className={`scope-pill scope-m2 ${viewScope === 'module2' ? 'active' : ''}`}
            onClick={() => setViewScope('module2')}
            title="Module 2 Isolated Detections & Tracking Kinematics"
          >
            <Cpu size={12} className="text-cyan" />
            <span>Module 2 Unit AI</span>
            <span className="scope-count">{module2Count}</span>
          </button>

          <button
            className={`scope-pill scope-m3 ${viewScope === 'module3' ? 'active' : ''}`}
            onClick={() => setViewScope('module3')}
            title="Module 3 Corroborated Domain Fusion Threats"
          >
            <ShieldAlert size={12} className="text-rose" />
            <span>Module 3 Fused Threats</span>
            <span className="scope-count">{module3Count}</span>
          </button>
        </div>

        {/* Search Input Box */}
        <div className="registry-search-box">
          <Search size={12} className="search-icon text-muted" />
          <input
            type="text"
            placeholder={
              viewScope === 'module2'
                ? 'Filter Module 2 track ID, class, camera...'
                : viewScope === 'module3'
                ? 'Filter threat ID, zone, class...'
                : 'Search entity ID, type, zone...'
            }
            value={searchQuery}
            onChange={(e) => setSearchQuery(e.target.value)}
            className="registry-search-input"
          />
          {searchQuery && (
            <button
              onClick={() => setSearchQuery('')}
              className="btn-clear-search"
              aria-label="Clear search"
            >
              <X size={11} />
            </button>
          )}
        </div>

        {/* Sub-filters when in Global mode */}
        {viewScope === 'global' && (
          <div className="module-filter-tabs">
            <button
              className={`filter-tab ${selectedModuleFilter === 'ALL' ? 'active' : ''}`}
              onClick={() => setSelectedModuleFilter('ALL')}
            >
              All
            </button>
            <button
              className={`filter-tab mod-1 ${selectedModuleFilter === 'Module 1' ? 'active' : ''}`}
              onClick={() => setSelectedModuleFilter('Module 1')}
            >
              M1 ({module1Count})
            </button>
            <button
              className={`filter-tab mod-2 ${selectedModuleFilter === 'Module 2' ? 'active' : ''}`}
              onClick={() => setSelectedModuleFilter('Module 2')}
            >
              M2 ({module2Count})
            </button>
            <button
              className={`filter-tab mod-3 ${selectedModuleFilter === 'Module 3' ? 'active' : ''}`}
              onClick={() => setSelectedModuleFilter('Module 3')}
            >
              M3 ({module3Count})
            </button>
          </div>
        )}

        <span className="version-tag font-mono">Stream: v{streamVersion}</span>
      </div>

      <div className="table-responsive">
        <table className="operational-table">
          <thead>
            {viewScope === 'module2' ? (
              <tr>
                <th>Track ID</th>
                <th>Detected Class</th>
                <th>Camera Source</th>
                <th>Confidence</th>
                <th>Optical Coordinates</th>
                <th>Kinematics (v / dir)</th>
                <th>Status</th>
                <th>Action</th>
              </tr>
            ) : viewScope === 'module3' ? (
              <tr>
                <th>Threat ID</th>
                <th>Target Class</th>
                <th>Risk Level</th>
                <th>Geospatial Zone / GPS</th>
                <th>Confidence</th>
                <th>Freshness</th>
                <th>Last Observed</th>
                <th>Action</th>
              </tr>
            ) : (
              <tr>
                <th>Entity ID</th>
                <th>Type</th>
                <th>Source Module</th>
                <th>Spatial Availability</th>
                <th>Status</th>
                <th>Last Observed</th>
                <th>Action</th>
              </tr>
            )}
          </thead>
          <tbody>
            {filteredEntities.length === 0 ? (
              <tr>
                <td colSpan={8} className="empty-state-cell">
                  {viewScope === 'module2'
                    ? 'No Module 2 Unit AI detections found matching current filter.'
                    : viewScope === 'module3'
                    ? 'No Module 3 fused threat entities found matching current filter.'
                    : `No entities found matching filter: ${selectedModuleFilter}`}
                </td>
              </tr>
            ) : (
              filteredEntities.map((entity) => {
                const isSelected = entity.entity_id === selectedEntityId;
                const sourceMod = getSourceModule(entity);
                const hasGps = entity.coordinates?.lat !== undefined && entity.coordinates?.lon !== undefined;
                const attrs = entity.attributes || {};
                const cameraSource = String(entity.source_id || attrs.source_id || 'laptop-webcam-01');
                const riskLevel = String(attrs.risk_level || 'HIGH').toUpperCase();
                const velocity = Number(attrs.velocity ?? 0);
                const direction = Number(attrs.direction ?? 0);

                if (viewScope === 'module2') {
                  return (
                    <tr
                      key={entity.entity_id}
                      className={`row-module2 ${isSelected ? 'row-selected' : ''}`}
                      onClick={() => setSelectedEntityId(entity.entity_id)}
                    >
                      <td className="font-mono text-cyan font-bold" title={entity.entity_id}>
                        #{entity.entity_id.split('-').pop()}
                      </td>
                      <td>
                        <span className="class-chip">{entity.entity_type}</span>
                      </td>
                      <td className="font-mono text-xs">{cameraSource}</td>
                      <td className="font-mono text-xs font-bold text-emerald">
                        {(entity.confidence * 100).toFixed(0)}%
                      </td>
                      <td>{renderSpatialAvailability(entity.coordinates)}</td>
                      <td className="font-mono text-xs text-amber">
                        {velocity > 0.005 ? `${velocity.toFixed(3)}v (${direction.toFixed(0)}°)` : 'Stationary'}
                      </td>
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
                }

                if (viewScope === 'module3') {
                  return (
                    <tr
                      key={entity.entity_id}
                      className={`row-module3 ${isSelected ? 'row-selected' : ''}`}
                      onClick={() => setSelectedEntityId(entity.entity_id)}
                    >
                      <td className="font-mono text-truncate" title={entity.entity_id}>
                        <span className="id-prefix text-rose">threat-</span>
                        {entity.entity_id.replace('threat-', '').substring(0, 16)}...
                      </td>
                      <td>
                        <span className="class-chip">{entity.entity_type.toUpperCase()}</span>
                      </td>
                      <td>
                        <span className={`risk-level-tag risk-${riskLevel.toLowerCase()}`}>
                          {riskLevel}
                        </span>
                      </td>
                      <td>{renderSpatialAvailability(entity.coordinates)}</td>
                      <td className="font-mono text-xs font-bold text-cyan">
                        {(entity.confidence * 100).toFixed(0)}%
                      </td>
                      <td>
                        <FreshnessBadge
                          level={getFreshnessLevel(entity.status)}
                          lastObservedAt={entity.last_observed_at}
                        />
                      </td>
                      <td className="font-mono text-muted text-xs">
                        {formatTimestamp(entity.last_observed_at)}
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
                }

                // Global Scope Row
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
