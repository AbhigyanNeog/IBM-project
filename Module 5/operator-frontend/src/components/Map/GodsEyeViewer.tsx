import React, { useEffect, useRef, useState, useMemo, useCallback } from 'react';
import * as Cesium from 'cesium';
import { useOperationalState } from '../../context/OperationalStateContext';
import {
  MAP_MODES,
  MapMode,
  DEFAULT_MAP_MODE,
  GOOGLE_MAPS_API_KEY,
  REGIONAL_OPERATIONAL_ORIGIN,
} from '../../config/mapProfiles';
import { SENSOR_STATIONS } from '../../config/sensorStations';
import { MapNavigationControls } from './MapNavigationControls';
import { ThreatIntelligenceHUD } from './ThreatIntelligenceHUD';
import { StreetViewModal } from './StreetViewModal';
import { MapSettingsModal } from './MapSettingsModal';
import { Globe, ShieldAlert, History, AlertTriangle } from 'lucide-react';

export const GodsEyeViewer: React.FC = () => {
  const containerRef = useRef<HTMLDivElement>(null);
  const viewerRef = useRef<Cesium.Viewer | null>(null);
  const entitiesDataSourceRef = useRef<Cesium.CustomDataSource | null>(null);
  const googleTilesetRef = useRef<Cesium.Cesium3DTileset | null>(null);
  const currentAppliedModeRef = useRef<MapMode | null>(null);

  const [viewerInstance, setViewerInstance] = useState<Cesium.Viewer | null>(null);
  const [currentMapMode, setCurrentMapMode] = useState<MapMode>(DEFAULT_MAP_MODE);
  const [runtimeApiKey, setRuntimeApiKey] = useState<string>(GOOGLE_MAPS_API_KEY);
  const [isStreetViewOpen, setIsStreetViewOpen] = useState<boolean>(false);
  const [isSettingsOpen, setIsSettingsOpen] = useState<boolean>(false);
  const [mapNotice, setMapNotice] = useState<string | null>(null);

  const {
    entities,
    alerts,
    recommendations,
    decisionRecords,
    selectedEntityId,
    setSelectedEntityId,
    selectedAlertId,
    selectedRecommendationId,
    globeNavigationTarget,
    showHistoricalAlerts,
    setShowHistoricalAlerts,
  } = useOperationalState();

  const effectiveGoogleKey = runtimeApiKey || GOOGLE_MAPS_API_KEY;

  const setSelectedEntityIdRef = useRef(setSelectedEntityId);
  setSelectedEntityIdRef.current = setSelectedEntityId;

  // Initialize Cesium Viewer instance - MUST RUN ONCE ON MOUNT
  useEffect(() => {
    if (!containerRef.current) return;

    const baseSatelliteLayer = Cesium.ImageryLayer.fromProviderAsync(
      Cesium.ArcGisMapServerImageryProvider.fromUrl(
        'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer',
        { enablePickFeatures: false }
      )
    );

    const viewer = new Cesium.Viewer(containerRef.current, {
      animation: false,
      baseLayerPicker: false,
      fullscreenButton: false,
      geocoder: false,
      homeButton: false,
      infoBox: false,
      sceneModePicker: false,
      selectionIndicator: false,
      timeline: false,
      navigationHelpButton: false,
      contextOptions: {
        webgl: {
          preserveDrawingBuffer: true,
        },
      },
      baseLayer: baseSatelliteLayer,
    });

    // Vector road & landmark labels overlay
    const roadLabelsLayer = new Cesium.ImageryLayer(
      new Cesium.UrlTemplateImageryProvider({
        url: 'https://cartodb-basemaps-a.global.ssl.fastly.net/rastertiles/voyager_only_labels/{z}/{x}/{y}.png',
        subdomains: ['a', 'b', 'c', 'd'],
        maximumLevel: 19,
      })
    );
    viewer.imageryLayers.add(roadLabelsLayer);
    currentAppliedModeRef.current = 'satellite';

    viewer.scene.globe.enableLighting = false;

    // Initial camera view focused on Regional Operational Sector (Bangalore C2)
    viewer.camera.setView({
      destination: Cesium.Cartesian3.fromDegrees(
        REGIONAL_OPERATIONAL_ORIGIN.lon,
        REGIONAL_OPERATIONAL_ORIGIN.lat,
        18000
      ),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-45),
        roll: 0,
      },
    });

    // Custom DataSource with native marker clustering enabled
    const dataSource = new Cesium.CustomDataSource('operational-entities');
    dataSource.clustering.enabled = true;
    dataSource.clustering.pixelRange = 40;
    dataSource.clustering.minimumClusterSize = 3;
    dataSource.clustering.clusterPoints = true;
    dataSource.clustering.clusterLabels = true;
    dataSource.clustering.clusterBillboards = true;

    // Custom tactical cluster badge
    dataSource.clustering.clusterEvent.addEventListener((clusteredEntities, cluster) => {
      cluster.label.show = true;
      cluster.label.text = `⚠ ${clusteredEntities.length} Targets`;
      cluster.label.font = 'bold 11px monospace';
      cluster.label.fillColor = Cesium.Color.WHITE;
      cluster.label.showBackground = true;
      cluster.label.backgroundColor = new Cesium.Color(0.85, 0.15, 0.2, 0.92);
      cluster.point.show = true;
      cluster.point.pixelSize = 22;
      cluster.point.color = Cesium.Color.fromCssColorString('#ef4444');
      cluster.point.outlineColor = Cesium.Color.WHITE;
      cluster.point.outlineWidth = 2;
    });

    viewer.dataSources.add(dataSource);
    entitiesDataSourceRef.current = dataSource;
    viewerRef.current = viewer;
    (window as any).__cesiumViewer = viewer;
    setViewerInstance(viewer);

    // Interactive ScreenSpaceEventHandler for entity and station picking
    const handler = new Cesium.ScreenSpaceEventHandler(viewer.scene.canvas);

    handler.setInputAction((movement: { position: Cesium.Cartesian2 }) => {
      const pickedObject = viewer.scene.pick(movement.position);
      if (Cesium.defined(pickedObject)) {
        // If clicked on a cluster of entities -> smoothly fly in to decluster
        if (Array.isArray(pickedObject.id) && pickedObject.id.length > 0) {
          const clusterEntities = pickedObject.id;
          let sumLat = 0, sumLon = 0, count = 0;
          for (const ent of clusterEntities) {
            const pos = ent.position?.getValue(Cesium.JulianDate.now());
            if (pos) {
              const c = Cesium.Cartographic.fromCartesian(pos);
              sumLat += Cesium.Math.toDegrees(c.latitude);
              sumLon += Cesium.Math.toDegrees(c.longitude);
              count++;
            }
          }
          if (count > 0) {
            const currentAlt = viewer.camera.positionCartographic.height;
            viewer.camera.flyTo({
              destination: Cesium.Cartesian3.fromDegrees(sumLon / count, sumLat / count, Math.max(currentAlt * 0.45, 3000)),
              duration: 1.2,
            });
            return;
          }
        }

        // If clicked on an individual entity or sensor station
        if (pickedObject.id && pickedObject.id.name) {
          setSelectedEntityIdRef.current(pickedObject.id.name);
          return;
        }
      }
      setSelectedEntityIdRef.current(null);
    }, Cesium.ScreenSpaceEventType.LEFT_CLICK);

    // Double-click: smooth tactical zoom into clicked coordinate
    handler.setInputAction((movement: { position: Cesium.Cartesian2 }) => {
      const pickedObject = viewer.scene.pick(movement.position);
      if (Cesium.defined(pickedObject) && pickedObject.id && pickedObject.id.name) {
        setSelectedEntityIdRef.current(pickedObject.id.name);
      }
      const cartesian = viewer.camera.pickEllipsoid(movement.position, viewer.scene.globe.ellipsoid);
      if (cartesian) {
        const cartographic = Cesium.Cartographic.fromCartesian(cartesian);
        const lon = Cesium.Math.toDegrees(cartographic.longitude);
        const lat = Cesium.Math.toDegrees(cartographic.latitude);
        const currentAlt = viewer.camera.positionCartographic.height;
        viewer.camera.flyTo({
          destination: Cesium.Cartesian3.fromDegrees(lon, lat, Math.max(currentAlt * 0.35, 1500)),
          orientation: {
            heading: viewer.camera.heading,
            pitch: Cesium.Math.toRadians(-45),
            roll: 0,
          },
          duration: 1.2,
        });
      }
    }, Cesium.ScreenSpaceEventType.LEFT_DOUBLE_CLICK);

    // Resize observer to ensure WebGL canvas smoothly adapts to layout changes
    const resizeObserver = new ResizeObserver(() => {
      if (viewer && !viewer.isDestroyed()) {
        viewer.resize();
        viewer.scene.requestRender();
      }
    });
    if (containerRef.current) {
      resizeObserver.observe(containerRef.current);
    }

    return () => {
      resizeObserver.disconnect();
      handler.destroy();
      if (googleTilesetRef.current && !viewer.isDestroyed()) {
        viewer.scene.primitives.remove(googleTilesetRef.current);
        googleTilesetRef.current = null;
      }
      if (!viewer.isDestroyed()) {
        viewer.destroy();
      }
      viewerRef.current = null;
      entitiesDataSourceRef.current = null;
      setViewerInstance(null);
      currentAppliedModeRef.current = null;
    };
  }, []);

  // Dynamic Base Layer & 3D Engine Switching
  const applyMapMode = useCallback(async (mode: MapMode) => {
    const viewer = viewerRef.current;
    console.log('[applyMapMode] CALLED mode=', mode, 'viewer=', !!viewer, 'currentApplied=', currentAppliedModeRef.current);
    if (!viewer || viewer.isDestroyed()) {
      console.log('[applyMapMode] Viewer is null or destroyed, aborting');
      return;
    }

    if (currentAppliedModeRef.current === mode && !googleTilesetRef.current && mode !== 'google_3d') {
      console.log('[applyMapMode] Mode already applied, aborting');
      return;
    }

    try {
      console.log('[applyMapMode] Executing mode branch:', mode);
      if (mode === 'google_3d') {
        if (!effectiveGoogleKey) {
          setMapNotice('Google Maps API Key not detected. Falling back to High-Resolution Satellite imagery.');
          setCurrentMapMode('satellite');
          return;
        }

        if (googleTilesetRef.current) {
          viewer.scene.primitives.remove(googleTilesetRef.current);
          googleTilesetRef.current = null;
        }

        try {
          const tileset = await Cesium.createGooglePhotorealistic3DTileset({
            key: effectiveGoogleKey,
          });
          viewer.scene.primitives.add(tileset);
          googleTilesetRef.current = tileset;
          viewer.scene.globe.show = false;
          viewer.scene.globe.enableLighting = true;
          currentAppliedModeRef.current = 'google_3d';
          setMapNotice('Google Maps Photorealistic 3D Tiles & Buildings Active.');
        } catch (err) {
          console.warn('[GodsEyeViewer] Failed to load Google 3D Tiles:', err);
          setMapNotice('Google 3D Tiles connection failed. Reverting to Satellite imagery.');
          setCurrentMapMode('satellite');
          return;
        }
      } else {
        if (googleTilesetRef.current) {
          viewer.scene.primitives.remove(googleTilesetRef.current);
          googleTilesetRef.current = null;
        }
        viewer.scene.globe.show = true;
        viewer.scene.globe.enableLighting = false;

        if (mode === 'satellite') {
          console.log('[applyMapMode] Fetching ArcGIS satellite provider...');
          const esriProvider = await Cesium.ArcGisMapServerImageryProvider.fromUrl(
            'https://services.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer',
            { enablePickFeatures: false }
          );
          console.log('[applyMapMode] ArcGIS provider resolved:', !!esriProvider);
          const labelsProvider = new Cesium.UrlTemplateImageryProvider({
            url: 'https://cartodb-basemaps-a.global.ssl.fastly.net/rastertiles/voyager_only_labels/{z}/{x}/{y}.png',
            subdomains: ['a', 'b', 'c', 'd'],
            maximumLevel: 19,
          });

          viewer.imageryLayers.removeAll();
          viewer.imageryLayers.addImageryProvider(esriProvider);
          viewer.imageryLayers.addImageryProvider(labelsProvider);
          currentAppliedModeRef.current = 'satellite';
          setMapNotice('High-Resolution Orbital Satellite Imagery with Vector Road Labels Active.');
          console.log('[applyMapMode] Satellite layers added! Layers length:', viewer.imageryLayers.length);
        } else if (mode === 'streets') {
          const streetsProvider = new Cesium.UrlTemplateImageryProvider({
            url: 'https://cartodb-basemaps-a.global.ssl.fastly.net/rastertiles/voyager/{z}/{x}/{y}.png',
            subdomains: ['a', 'b', 'c', 'd'],
            maximumLevel: 19,
          });
          viewer.imageryLayers.removeAll();
          viewer.imageryLayers.addImageryProvider(streetsProvider);
          currentAppliedModeRef.current = 'streets';
          setMapNotice('OpenStreetMap Tactical Streets & Infrastructure Map Active.');
        } else if (mode === 'offline') {
          const tmsProvider = await Cesium.TileMapServiceImageryProvider.fromUrl(
            Cesium.buildModuleUrl('Assets/Textures/NaturalEarthII/'),
            { fileExtension: 'jpg', maximumLevel: 2 }
          ).catch(() => Cesium.SingleTileImageryProvider.fromUrl(
            Cesium.buildModuleUrl('Assets/Textures/NaturalEarthII/0/0/0.jpg')
          ));
          viewer.imageryLayers.removeAll();
          viewer.imageryLayers.addImageryProvider(tmsProvider);
          currentAppliedModeRef.current = 'offline';
          setMapNotice('Air-Gapped Natural Earth II Tactical Grid Active (Zero Network).');
        }
      }

      viewer.resize();
      viewer.scene.requestRender();
    } catch (e) {
      console.error('[GodsEyeViewer] Error applying map mode:', e);
    }
  }, [effectiveGoogleKey]);

  // Apply map mode changes
  useEffect(() => {
    applyMapMode(currentMapMode);
  }, [currentMapMode, applyMapMode]);

  // Compute selected entity, alert, recommendation and position
  const selectedEntity = useMemo(() => {
    if (!selectedEntityId) return null;
    if (entities[selectedEntityId]) return entities[selectedEntityId];

    // Check if selected ID is a camera/sensor station
    const station = SENSOR_STATIONS[selectedEntityId] || Object.values(SENSOR_STATIONS).find(s => s.stationId === selectedEntityId);
    if (station) {
      return {
        entity_id: station.stationId,
        entity_type: station.type,
        source_id: station.sourceId,
        coordinates: {
          lat: station.coordinates.lat,
          lon: station.coordinates.lon,
          alt: station.coordinates.alt,
        },
        confidence: 1.0,
        status: 'ACTIVE' as any,
        last_observed_at: new Date().toISOString(),
        attributes: {
          primary_class: station.name,
          source_module: 'Module 1',
          zone: 'Bangalore Sector',
          risk_level: 'LOW',
          description: station.description,
        },
        evidence_hashes: [],
      };
    }
    return null;
  }, [selectedEntityId, entities]);

  const selectedAlert = useMemo(() => {
    if (!selectedEntityId) return null;
    if (selectedAlertId && alerts[selectedAlertId]) return alerts[selectedAlertId];
    const derivedId = (selectedEntity?.attributes as any)?.derived_from_alert as string;
    if (derivedId && alerts[derivedId]) return alerts[derivedId];
    const rawAlertId = selectedEntityId.replace('threat-', '');
    if (alerts[rawAlertId]) return alerts[rawAlertId];
    return null;
  }, [selectedEntityId, selectedAlertId, alerts, selectedEntity]);

  const selectedRecommendation = useMemo(() => {
    if (!selectedEntityId) return null;
    if (selectedRecommendationId && recommendations[selectedRecommendationId]) {
      return recommendations[selectedRecommendationId];
    }
    const alertId = selectedAlert?.alert_id;
    if (alertId) {
      const found = Object.values(recommendations).find((r) => r.alert_ids?.includes(alertId));
      if (found) return found;
    }
    return null;
  }, [selectedEntityId, selectedRecommendationId, recommendations, selectedAlert]);

  // Compute geographic focus position for camera navigation
  let selectedPosition: Cesium.Cartesian3 | null = null;
  if (selectedEntity?.coordinates) {
    const coords = selectedEntity.coordinates;
    if (
      typeof coords.lat === 'number' &&
      typeof coords.lon === 'number' &&
      !isNaN(coords.lat) &&
      !isNaN(coords.lon) &&
      !(Math.abs(coords.lat) <= 1.0 && Math.abs(coords.lon) <= 1.0)
    ) {
      selectedPosition = Cesium.Cartesian3.fromDegrees(
        coords.lon,
        coords.lat,
        coords.alt || 20.0
      );
    }
  } else if (selectedEntityId && SENSOR_STATIONS[selectedEntityId]) {
    // If the selected entity is directly a sensor/camera station, focus on station location
    const hostStation = SENSOR_STATIONS[selectedEntityId];
    selectedPosition = Cesium.Cartesian3.fromDegrees(
      hostStation.coordinates.lon,
      hostStation.coordinates.lat,
      hostStation.coordinates.alt
    );
  }

  // Camera flight effect triggered by explicit globeNavigationTarget or direct selection
  useEffect(() => {
    const viewer = viewerRef.current;
    if (!viewer) return;

    if (globeNavigationTarget) {
      const { lat, lon, alt } = globeNavigationTarget;
      if (typeof lat === 'number' && typeof lon === 'number' && !isNaN(lat) && !isNaN(lon)) {
        if (Math.abs(lat) <= 1.0 && Math.abs(lon) <= 1.0) {
          return;
        }
        viewer.camera.flyTo({
          destination: Cesium.Cartesian3.fromDegrees(
            lon,
            lat,
            alt ? alt + 3500 : 3500
          ),
          orientation: {
            heading: Cesium.Math.toRadians(0),
            pitch: Cesium.Math.toRadians(-45),
            roll: 0,
          },
          duration: 1.5,
        });
      }
    }
  }, [globeNavigationTarget]);

  // Update entity markers: Module 1 Cameras, Module 3 Fused Threats, Module 4 Approved Decisions
  useEffect(() => {
    const dataSource = entitiesDataSourceRef.current;
    if (!dataSource) return;

    dataSource.entities.removeAll();

    // 1. Plot Module 1 Camera & Sensor Stations (Always Georeferenced)
    Object.values(SENSOR_STATIONS).forEach((station) => {
      const pos = Cesium.Cartesian3.fromDegrees(
        station.coordinates.lon,
        station.coordinates.lat,
        station.coordinates.alt
      );

      const isSelected = selectedEntityId === station.stationId || selectedEntityId === station.sourceId;

      dataSource.entities.add({
        id: station.stationId,
        name: station.stationId,
        position: pos,
        point: {
          pixelSize: isSelected ? 18 : 13,
          color: Cesium.Color.fromCssColorString('#06b6d4'), // Cyan Sensor Marker
          outlineColor: Cesium.Color.WHITE,
          outlineWidth: isSelected ? 3 : 2,
        },
        label: {
          text: `📹 ${station.name}\n[${station.coordinates.lat.toFixed(4)}° N, ${station.coordinates.lon.toFixed(4)}° E]`,
          font: isSelected ? 'bold 12px monospace' : '10px monospace',
          fillColor: Cesium.Color.fromCssColorString('#38bdf8'),
          showBackground: true,
          backgroundColor: new Cesium.Color(0.04, 0.08, 0.16, 0.9),
          pixelOffset: new Cesium.Cartesian2(0, -28),
        },
        // Ground coverage footprint
        ellipse: {
          semiMajorAxis: station.coverageRadiusMeters,
          semiMinorAxis: station.coverageRadiusMeters,
          material: Cesium.Color.fromCssColorString('#06b6d4').withAlpha(0.12),
          outline: true,
          outlineColor: Cesium.Color.fromCssColorString('#06b6d4').withAlpha(0.4),
        },
      });
    });

    // 2. Plot Real Georeferenced Entities & Threats (Modules 3 & 4)
    Object.values(entities).forEach((entity) => {
      const coords = entity.coordinates;
      if (!coords) return;

      // Strict Geographic Invariant: ONLY plot entities with genuine WGS84 GPS coordinates
      if (
        typeof coords.lat !== 'number' ||
        typeof coords.lon !== 'number' ||
        isNaN(coords.lat) ||
        isNaN(coords.lon) ||
        (Math.abs(coords.lat) <= 1.0 && Math.abs(coords.lon) <= 1.0) // Reject normalized optical coords
      ) {
        return; // Optical-only entities are handled via host camera station linkage
      }

      // Filter expired alerts if historical toggle is off
      const validUntilStr = (entity.attributes?.valid_until as string) || '';
      const isExpired = validUntilStr ? new Date(validUntilStr).getTime() < Date.now() : false;
      if (isExpired && !showHistoricalAlerts) {
        return;
      }

      const position = Cesium.Cartesian3.fromDegrees(
        coords.lon,
        coords.lat,
        coords.alt || 20.0
      );

      const isTargeted = globeNavigationTarget?.targetId === entity.entity_id;
      const isSelected = entity.entity_id === selectedEntityId || isTargeted;

      // Check Module 4 Human Approval Decision
      const candidateAlertId = ((entity.attributes as any)?.derived_from_alert as string) || entity.entity_id.replace('threat-', '');
      const matchedRec = Object.values(recommendations).find((r) => r.alert_ids?.includes(candidateAlertId));
      const decRecord = matchedRec ? decisionRecords[matchedRec.recommendation_id] : null;

      const isApproved = decRecord?.decision === 'APPROVED' || matchedRec?.status?.toLowerCase() === 'approved';
      const isRejected = decRecord?.decision === 'REJECTED' || matchedRec?.status?.toLowerCase() === 'rejected';

      const riskLevel = String(entity.attributes?.risk_level || 'HIGH').toUpperCase();
      let markerColor: Cesium.Color;
      let markerSize: number;
      let outlineColor: Cesium.Color = isSelected ? Cesium.Color.WHITE : Cesium.Color.BLACK;
      let outlineWidth = isSelected ? 3 : 1.5;
      let statusPrefix = `${riskLevel} THREAT`;

      if (isApproved) {
        markerColor = Cesium.Color.fromCssColorString('#10b981'); // Emerald: Human Approved
        markerSize = isSelected ? 18 : 14;
        statusPrefix = `APPROVED (Human Decision)`;
      } else if (isRejected) {
        markerColor = Cesium.Color.fromCssColorString('#64748b'); // Muted Gray: Rejected
        markerSize = isSelected ? 14 : 10;
        statusPrefix = `REJECTED (Operator Review)`;
      } else if (isExpired) {
        markerColor = Cesium.Color.fromCssColorString('#6b7280');
        markerSize = isSelected ? 14 : 9;
        statusPrefix = `[EXPIRED]`;
      } else if (riskLevel === 'CRITICAL') {
        markerColor = Cesium.Color.fromCssColorString('#e11d48'); // Neon Rose / Critical
        markerSize = isSelected ? 19 : 14;
        outlineColor = isSelected ? Cesium.Color.fromCssColorString('#ffe4e6') : Cesium.Color.WHITE;
      } else if (riskLevel === 'HIGH') {
        markerColor = Cesium.Color.fromCssColorString('#ef4444'); // Crimson Red
        markerSize = isSelected ? 17 : 12;
      } else if (riskLevel === 'MEDIUM') {
        markerColor = Cesium.Color.fromCssColorString('#f59e0b'); // Amber
        markerSize = isSelected ? 15 : 11;
      } else {
        markerColor = Cesium.Color.fromCssColorString('#10b981');
        markerSize = isSelected ? 13 : 10;
      }

      const zoneName = (entity.attributes?.zone as string) || 'OSM Bangalore';

      dataSource.entities.add({
        id: entity.entity_id,
        name: entity.entity_id,
        position: position,
        point: {
          pixelSize: markerSize,
          color: markerColor,
          outlineColor: outlineColor,
          outlineWidth: outlineWidth,
        },
        label: {
          text: `${statusPrefix}: ${entity.entity_type.toUpperCase()} (${zoneName})\n[${coords.lat.toFixed(4)}° N, ${coords.lon.toFixed(4)}° E]`,
          font: isSelected ? 'bold 12px monospace' : '10px monospace',
          fillColor: isExpired ? Cesium.Color.fromCssColorString('#9ca3af') : markerColor,
          showBackground: true,
          backgroundColor: new Cesium.Color(0.06, 0.09, 0.14, 0.92),
          pixelOffset: new Cesium.Cartesian2(0, -30),
        },
      });
    });
  }, [entities, recommendations, decisionRecords, selectedEntityId, globeNavigationTarget, showHistoricalAlerts]);

  // Compute active geospatial threat count
  const activeThreatCount = useMemo(() => {
    return Object.values(entities).filter((e) => {
      const c = e.coordinates;
      if (!c || c.lat == null || c.lon == null) return false;
      if (Math.abs(c.lat) <= 1.0 && Math.abs(c.lon) <= 1.0) return false;
      const vu = e.attributes?.valid_until as string;
      return !vu || new Date(vu).getTime() >= Date.now();
    }).length;
  }, [entities]);

  // Smooth Locate Action
  const handleLocate = (lat: number, lon: number, alt?: number) => {
    const viewer = viewerRef.current;
    if (!viewer) return;
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(lon, lat, (alt || 20) + 1200),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-45),
        roll: 0,
      },
      duration: 1.8,
    });
  };

  // Smooth Back to Globe Action
  const handleBackToGlobe = () => {
    const viewer = viewerRef.current;
    if (!viewer) return;
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(78.9629, 20.5937, 12000000),
      orientation: {
        heading: 0,
        pitch: Cesium.Math.toRadians(-90),
        roll: 0,
      },
      duration: 1.8,
    });
  };

  const activeModeConfig = MAP_MODES[currentMapMode];

  // Target for Street View exploration
  const streetViewTarget = useMemo(() => {
    if (selectedEntity?.coordinates) {
      const coords = selectedEntity.coordinates;
      if (coords.lat != null && coords.lon != null && !(Math.abs(coords.lat) <= 1.0 && Math.abs(coords.lon) <= 1.0)) {
        return {
          label: selectedEntity.entity_type.toUpperCase(),
          entityId: selectedEntity.entity_id,
          lat: coords.lat,
          lon: coords.lon,
          alt: coords.alt,
          zone: (selectedEntity.attributes?.zone as string) || 'OSM Bangalore Sector',
        };
      }
    }
    // Default to Southern Zone defense corridor center if no target selected
    return {
      label: 'Bangalore Operational Sector',
      entityId: 'ZONE-DEFENSE-CORRIDOR',
      lat: REGIONAL_OPERATIONAL_ORIGIN.lat,
      lon: REGIONAL_OPERATIONAL_ORIGIN.lon,
      alt: 25,
      zone: 'OSM_AEROWAY_SECURE',
    };
  }, [selectedEntity]);

  return (
    <div className="gods-eye-container">
      {/* HUD Profile & Attribution Overlay */}
      <div className="map-badge-overlay">
        <span className="profile-badge">{activeModeConfig.name}</span>
        <span className="attribution-note">{activeModeConfig.attribution}</span>
      </div>

      {/* Top Geospatial Threat Telemetry & HUD Quick Controls */}
      <div className="globe-quick-controls">
        <div className="threat-telemetry-badge">
          <ShieldAlert size={14} className="text-rose" />
          <span>
            <strong>{activeThreatCount}</strong> Active Georeferenced Threat{activeThreatCount !== 1 ? 's' : ''}
          </span>
        </div>

        <button
          className="btn-hud-control"
          onClick={handleBackToGlobe}
          title="Smoothly reset camera to global orbital view"
        >
          <Globe size={13} className="text-cyan" />
          <span>Back to Globe</span>
        </button>

        <button
          className={`btn-hud-control ${showHistoricalAlerts ? 'active' : ''}`}
          onClick={() => setShowHistoricalAlerts(!showHistoricalAlerts)}
          title="Toggle visibility of expired and historical threat markers on 3D map"
        >
          <History size={13} />
          <span>{showHistoricalAlerts ? 'Hide Historical' : 'Show Historical Threats'}</span>
        </button>
      </div>

      {/* Ephemeral Map Mode Notification Pill */}
      {mapNotice && (
        <div className="map-notice-pill font-mono text-xs">
          <span>{mapNotice}</span>
          <button onClick={() => setMapNotice(null)} className="notice-close">×</button>
        </div>
      )}

      {/* Optical Sensor Space Notice Banner (When selecting optical-only detection) */}
      {selectedEntity && (!selectedEntity.coordinates?.lat || Math.abs(selectedEntity.coordinates.lat) <= 1.0) && (
        <div className="optical-target-overlay-banner font-mono text-xs">
          <AlertTriangle size={14} className="text-amber shrink-0" />
          <div className="banner-content">
            <strong>Optical Sensor Space Only: Target {selectedEntity.entity_id}</strong>
            <span className="text-muted block">
              Image Coordinates: [x: {(selectedEntity.coordinates as any)?.x?.toFixed(2) || '0.23'}, y: {(selectedEntity.coordinates as any)?.y?.toFixed(2) || '0.66'}] — Non-GPS Sensor Frame (Host: {selectedEntity.source_id}).
            </span>
          </div>
        </div>
      )}

      {/* Interactive 3D Threat Intelligence HUD Panel */}
      {selectedEntity && (
        <ThreatIntelligenceHUD
          viewer={viewerInstance}
          selectedEntity={selectedEntity}
          selectedAlert={selectedAlert}
          selectedRecommendation={selectedRecommendation}
          onClose={() => setSelectedEntityId(null)}
          onLocate={handleLocate}
          onBackToGlobe={handleBackToGlobe}
          onOpenStreetViewModal={() => setIsStreetViewOpen(true)}
        />
      )}

      {/* Reusable Cesium Camera & Mode HUD Controls */}
      <MapNavigationControls
        viewer={viewerInstance}
        selectedEntityPosition={selectedPosition}
        selectedEntityId={selectedEntityId}
        currentMapMode={currentMapMode}
        onSelectMapMode={(m) => setCurrentMapMode(m)}
        onOpenStreetView={() => setIsStreetViewOpen(true)}
        onOpenSettings={() => setIsSettingsOpen(true)}
      />

      {/* Street View Exploration Modal */}
      <StreetViewModal
        isOpen={isStreetViewOpen}
        onClose={() => setIsStreetViewOpen(false)}
        target={streetViewTarget}
        onReturnToGlobe={() => {
          if (streetViewTarget) {
            handleLocate(streetViewTarget.lat, streetViewTarget.lon, streetViewTarget.alt);
          }
        }}
      />

      {/* Map Settings & 3D Engine Modal */}
      <MapSettingsModal
        isOpen={isSettingsOpen}
        onClose={() => setIsSettingsOpen(false)}
        currentMode={currentMapMode}
        onSelectMode={(m) => {
          setCurrentMapMode(m);
          setIsSettingsOpen(false);
        }}
        runtimeApiKey={runtimeApiKey}
        onSetRuntimeApiKey={(k) => setRuntimeApiKey(k)}
      />

      {/* Cesium WebGL Container */}
      <div ref={containerRef} className="cesium-map-viewport" />
    </div>
  );
};
