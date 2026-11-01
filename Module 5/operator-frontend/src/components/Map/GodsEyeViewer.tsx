import React, { useEffect, useRef, useState } from 'react';
import * as Cesium from 'cesium';
import { useOperationalState } from '../../context/OperationalStateContext';
import { MAP_PROFILES } from '../../config/mapProfiles';
import { MapNavigationControls } from './MapNavigationControls';

export const GodsEyeViewer: React.FC = () => {
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const entitiesDataSourceRef = useRef<Cesium.CustomDataSource | null>(null);
  const [viewerInstance, setViewerInstance] = useState<Cesium.Viewer | null>(null);

  const { entities, selectedEntityId, setSelectedEntityId, operationalMode } = useOperationalState();

  useEffect(() => {
    if (!containerRef.current) return;

    // Strict offline profile settings - avoid any external network requests
    const isOffline = operationalMode === 'offline';

    // In offline mode, disable Ion and external providers
    if (isOffline) {
      Cesium.Ion.defaultAccessToken = '';
    }

    // Build the offline Natural Earth II base layer from local assets
    const offlineBaseLayer = isOffline
      ? Cesium.ImageryLayer.fromProviderAsync(
          Cesium.TileMapServiceImageryProvider.fromUrl(
            Cesium.buildModuleUrl('Assets/Textures/NaturalEarthII')
          )
        )
      : undefined;

    const viewer = new Cesium.Viewer(containerRef.current, {
      animation: false,
      baseLayerPicker: false,
      fullscreenButton: false,
      geocoder: false,
      homeButton: false,
      infoBox: false,
      sceneModePicker: false, // Managed via custom HUD controls
      selectionIndicator: false,
      timeline: false,
      navigationHelpButton: false,
      baseLayer: offlineBaseLayer,
    });

    // Remove credits container clutter in prototype view
    const creditContainer = viewer.cesiumWidget.creditContainer as HTMLElement;
    if (creditContainer) {
      creditContainer.style.display = 'none';
    }

    // Configure camera constraints and initial position
    viewer.scene.globe.enableLighting = false;
    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(78.9629, 20.5937, 12000000), // Regional overview
      orientation: {
        heading: 0,
        pitch: Cesium.Math.toRadians(-90),
        roll: 0,
      },
    });

    const dataSource = new Cesium.CustomDataSource('operational-entities');
    viewer.dataSources.add(dataSource);
    entitiesDataSourceRef.current = dataSource;
    viewerRef.current = viewer;
    setViewerInstance(viewer);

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
      setViewerInstance(null);
    };
  }, [operationalMode, setSelectedEntityId]);

  // Compute coordinates for currently selected entity (strictly geographic only)
  const selectedEntity = selectedEntityId ? entities[selectedEntityId] : null;
  let selectedPosition: Cesium.Cartesian3 | null = null;
  if (selectedEntity?.coordinates) {
    const coords = selectedEntity.coordinates;
    if (
      typeof coords.lat === 'number' &&
      typeof coords.lon === 'number' &&
      !isNaN(coords.lat) &&
      !isNaN(coords.lon)
    ) {
      selectedPosition = Cesium.Cartesian3.fromDegrees(
        coords.lon,
        coords.lat,
        coords.alt || 20.0
      );
    }
  }

  // Smooth camera flight when entity is selected
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer || !selectedPosition || !selectedEntity?.coordinates) return;

    const coords = selectedEntity.coordinates;
    if (coords.lat !== undefined && coords.lon !== undefined) {
      viewer.camera.flyTo({
        destination: Cesium.Cartesian3.fromDegrees(
          coords.lon,
          coords.lat,
          8500
        ),
        orientation: {
          heading: Cesium.Math.toRadians(0),
          pitch: Cesium.Math.toRadians(-45),
          roll: 0,
        },
        duration: 1.5,
      });
    }
  }, [selectedEntityId]);

  // Update entity markers whenever authoritative entities state updates
  useEffect(() => {
    const dataSource = entitiesDataSourceRef.current;
    if (!dataSource) return;

    dataSource.entities.removeAll();

    Object.values(entities).forEach((entity) => {
      const coords = entity.coordinates;
      if (!coords) return;

      // Strict geographic invariant: ONLY plot entities with valid WGS84 GPS coordinates
      if (
        typeof coords.lat !== 'number' ||
        typeof coords.lon !== 'number' ||
        isNaN(coords.lat) ||
        isNaN(coords.lon)
      ) {
        return; // Exclude image-relative coordinates and non-geographic sources
      }

      const position = Cesium.Cartesian3.fromDegrees(
        coords.lon,
        coords.lat,
        coords.alt || 20.0
      );

      const isSelected = entity.entity_id === selectedEntityId;
      const isThreat = entity.entity_type === 'van' || entity.entity_id.startsWith('threat-');

      dataSource.entities.add({
        id: entity.entity_id,
        name: entity.entity_id,
        position: position,
        point: {
          pixelSize: isSelected ? 16 : isThreat ? 12 : 10,
          color: isThreat
            ? Cesium.Color.fromCssColorString('#ef4444')
            : entity.status === 'ACTIVE'
            ? Cesium.Color.fromCssColorString('#10b981')
            : Cesium.Color.fromCssColorString('#f59e0b'),
          outlineColor: isSelected ? Cesium.Color.WHITE : Cesium.Color.BLACK,
          outlineWidth: isSelected ? 3 : 1.5,
        },
        label: {
          text: isThreat
            ? `THREAT: ${entity.entity_type.toUpperCase()} (OSM Bangalore)\n[${coords.lat.toFixed(4)}° N, ${coords.lon.toFixed(4)}° E]`
            : `${entity.entity_type}:${entity.entity_id.substring(0, 8)}`,
          font: isThreat ? 'bold 12px monospace' : '11px monospace',
          fillColor: isThreat ? Cesium.Color.fromCssColorString('#fca5a5') : Cesium.Color.WHITE,
          showBackground: true,
          backgroundColor: new Cesium.Color(0.08, 0.1, 0.15, 0.85),
          pixelOffset: new Cesium.Cartesian2(0, -28),
        },
      });
    });
  }, [entities, selectedEntityId]);

  const profile = MAP_PROFILES[operationalMode];

  return (
    <div className="gods-eye-container">
      {/* HUD Profile Badge Overlay */}
      <div className="map-badge-overlay">
        <span className="profile-badge">{profile.baseLayerName}</span>
        <span className="attribution-note">{profile.attribution}</span>
      </div>

      {/* Reusable Cesium Camera & Mode HUD Controls */}
      <MapNavigationControls
        viewer={viewerInstance}
        selectedEntityPosition={selectedPosition}
        selectedEntityId={selectedEntityId}
      />

      {/* Cesium WebGL Container */}
      <div ref={containerRef} className="cesium-map-viewport" />
    </div>
  );
};
