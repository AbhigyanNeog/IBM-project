import React, { useEffect, useRef } from 'react';
import * as Cesium from 'cesium';
import { useOperationalState } from '../../context/OperationalStateContext';
import { MAP_PROFILES } from '../../config/mapProfiles';

export const GodsEyeViewer: React.FC = () => {
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const entitiesDataSourceRef = useRef<Cesium.CustomDataSource | null>(null);

  const { entities, selectedEntityId, setSelectedEntityId, operationalMode } = useOperationalState();

  useEffect(() => {
    if (!containerRef.current) return;

    // Strict offline profile settings - avoid any external network requests
    const isOffline = operationalMode === 'offline';

    // In offline mode, disable Ion and external providers
    if (isOffline) {
      Cesium.Ion.defaultAccessToken = '';
    }

    const viewer = new Cesium.Viewer(containerRef.current, {
      animation: false,
      baseLayerPicker: false,
      fullscreenButton: false,
      geocoder: false,
      homeButton: false,
      infoBox: false,
      sceneModePicker: true,
      selectionIndicator: false,
      timeline: false,
      navigationHelpButton: false,
      // If offline, use empty or basic imagery provider without outbound network calls
      imageryProvider: isOffline ? false : undefined,
    });

    // Remove credits container clutter in prototype view
    const creditContainer = viewer.cesiumWidget.creditContainer as HTMLElement;
    if (creditContainer) {
      creditContainer.style.display = 'none';
    }

    const dataSource = new Cesium.CustomDataSource('operational-entities');
    viewer.dataSources.add(dataSource);
    entitiesDataSourceRef.current = dataSource;
    viewerRef.current = viewer;

    // Handle map selection
    const handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);
    handler.setInputAction((movement: { position: Cesium.Cartesian2 }) => {
      const pickedObject = viewer.scene.pick(movement.position);
      if (Cesium.defined(pickedObject) && pickedObject.id && pickedObject.id.name) {
        setSelectedEntityId(pickedObject.id.name);
      } else {
        setSelectedEntityId(null);
      }
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

    return () => {
      handler.destroy();
      if (!viewer.isDestroyed()) {
        viewer.destroy();
      }
      viewerRef.current = null;
      entitiesDataSourceRef.current = null;
    };
  }, [operationalMode, setSelectedEntityId]);

  // Update entity markers whenever authoritative entities state updates
  useEffect(() => {
    const dataSource = entitiesDataSourceRef.current;
    if (!dataSource) return;

    dataSource.entities.removeAll();

    Object.values(entities).forEach((entity) => {
      const coords = entity.coordinates;
      if (!coords) return;

      let position: Cesium.Cartesian3 | undefined;
      if (coords.lat !== undefined && coords.lon !== undefined) {
        position = Cesium.Cartesian3.fromDegrees(
          coords.lon,
          coords.lat,
          coords.alt || 0
        );
      } else if (coords.x !== undefined && coords.y !== undefined) {
        // Tabletop / local Cartesian grid fallback
        position = new Cesium.Cartesian3(coords.x, coords.y, coords.z || 0);
      }

      if (position) {
        const isSelected = entity.entity_id === selectedEntityId;
        dataSource.entities.add({
          id: entity.entity_id,
          name: entity.entity_id,
          position: position,
          point: {
            pixelSize: isSelected ? 14 : 10,
            color: entity.status === 'ACTIVE'
              ? Cesium.Color.fromCssColorString('#10b981')
              : entity.status === 'DEGRADED'
              ? Cesium.Color.fromCssColorString('#f59e0b')
              : Cesium.Color.fromCssColorString('#ef4444'),
            outlineColor: isSelected ? Cesium.Color.WHITE : Cesium.Color.BLACK,
            outlineWidth: isSelected ? 3 : 1,
          },
          label: {
            text: `${entity.entity_type}:${entity.entity_id.substring(0, 8)}`,
            font: '11px monospace',
            fillColor: Cesium.Color.WHITE,
            showBackground: true,
            backgroundColor: new Cesium.Color(0.1, 0.1, 0.1, 0.7),
            pixelOffset: new Cesium.Cartesian2(0, -18),
          },
        });
      }
    });
  }, [entities, selectedEntityId]);

  const profile = MAP_PROFILES[operationalMode];

  return (
    <div className="gods-eye-container">
      <div className="map-badge-overlay">
        <span className="profile-badge">{profile.baseLayerName}</span>
        <span className="attribution-note">{profile.attribution}</span>
      </div>
      <div ref={containerRef} className="cesium-map-viewport" />
    </div>
  );
};

