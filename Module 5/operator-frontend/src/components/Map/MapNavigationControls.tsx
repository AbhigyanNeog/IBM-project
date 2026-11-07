import React, { useState } from 'react';
import * as Cesium from 'cesium';
import {
  ZoomIn,
  ZoomOut,
  Compass,
  ArrowUp,
  Globe,
  Map as MapIcon,
  Crosshair,
  Maximize2,
  MapPin,
  Search,
  Eye,
  Settings,
  Layers,
} from 'lucide-react';
import { MapMode, MAP_MODES } from '../../config/mapProfiles';

interface MapNavigationControlsProps {
  viewer: Cesium.Viewer | null;
  selectedEntityPosition?: Cesium.Cartesian3 | null;
  selectedEntityId?: string | null;
  currentMapMode: MapMode;
  onSelectMapMode: (mode: MapMode) => void;
  onOpenStreetView: () => void;
  onOpenSettings: () => void;
}

export const MapNavigationControls: React.FC<MapNavigationControlsProps> = ({
  viewer,
  selectedEntityPosition,
  selectedEntityId,
  currentMapMode,
  onSelectMapMode: _onSelectMapMode,
  onOpenStreetView,
  onOpenSettings,
}) => {
  const [searchQuery, setSearchQuery] = useState<string>('');
  const [showSearchDropdown, setShowSearchDropdown] = useState<boolean>(false);
  const [currentProjection, setCurrentProjection] = useState<'3D' | '2D'>('3D');

  if (!viewer) return null;

  // Search Presets & Landmarks
  const searchPresets = [
    { label: 'Bangalore C2 Sector (Southern Zone)', lat: 12.9716, lon: 77.5946, alt: 4500 },
    { label: 'HAL Airport Defense Corridor', lat: 12.9738, lon: 77.5932, alt: 2200 },
    { label: 'CHRIST University C2 Command Lab', lat: 12.9344, lon: 77.6060, alt: 2200 },
    { label: 'Kempegowda International Airport', lat: 13.1986, lon: 77.7066, alt: 8000 },
  ];

  const handleLocationSearch = (lat: number, lon: number, alt: number = 3500) => {
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(lon, lat, alt),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-45),
        roll: 0,
      },
      duration: 1.8,
    });
    setShowSearchDropdown(false);
  };

  const handleCustomSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const query = searchQuery.trim();
    if (!query) return;

    // Check if coordinates format "lat, lon"
    const coordMatch = query.match(/^([-+]?\d*\.?\d+)[,\s]+([-+]?\d*\.?\d+)$/);
    if (coordMatch) {
      const lat = parseFloat(coordMatch[1]);
      const lon = parseFloat(coordMatch[2]);
      if (!isNaN(lat) && !isNaN(lon) && Math.abs(lat) <= 90 && Math.abs(lon) <= 180) {
        handleLocationSearch(lat, lon, 3500);
        return;
      }
    }

    // Match preset name
    const found = searchPresets.find((p) => p.label.toLowerCase().includes(query.toLowerCase()));
    if (found) {
      handleLocationSearch(found.lat, found.lon, found.alt);
    }
  };

  // Camera Zoom In
  const handleZoomIn = () => {
    const camera = viewer.camera;
    const currentHeight = camera.positionCartographic.height;
    camera.zoomIn(Math.max(currentHeight * 0.3, 500));
  };

  // Camera Zoom Out
  const handleZoomOut = () => {
    const camera = viewer.camera;
    const currentHeight = camera.positionCartographic.height;
    camera.zoomOut(Math.max(currentHeight * 0.4, 1000));
  };

  // Reset Camera to True North (Heading = 0)
  const handleResetNorth = () => {
    const camera = viewer.camera;
    camera.flyTo({
      destination: camera.position,
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: camera.pitch,
        roll: 0,
      },
      duration: 1.0,
    });
  };

  // Top-Down Nadir 90-degree View
  const handleTopDown = () => {
    const camera = viewer.camera;
    camera.flyTo({
      destination: camera.position,
      orientation: {
        heading: camera.heading,
        pitch: Cesium.Math.toRadians(-90),
        roll: 0,
      },
      duration: 1.0,
    });
  };

  // Reset to Global Overview
  const handleResetHome = () => {
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(78.9629, 20.5937, 12000000),
      orientation: {
        heading: 0,
        pitch: Cesium.Math.toRadians(-85),
        roll: 0,
      },
      duration: 1.5,
    });
  };

  // Fly to Currently Selected Entity
  const handleFlyToEntity = () => {
    if (selectedEntityPosition) {
      const carto = Cesium.Cartographic.fromCartesian(selectedEntityPosition);
      const lon = Cesium.Math.toDegrees(carto.longitude);
      const lat = Cesium.Math.toDegrees(carto.latitude);
      viewer.camera.flyTo({
        destination: Cesium.Cartesian3.fromDegrees(lon, lat, 2500),
        orientation: {
          heading: Cesium.Math.toRadians(0),
          pitch: Cesium.Math.toRadians(-45),
          roll: 0,
        },
        duration: 1.5,
      });
    }
  };

  // Focus: Bangalore Operational Threat Area
  const handleFlyToBangalore = () => {
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(77.5946, 12.9716, 7500),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-45),
        roll: 0,
      },
      duration: 1.5,
    });
  };

  // 3D vs 2D Toggle
  const handleSwitchProjection = (proj: '3D' | '2D') => {
    setCurrentProjection(proj);
    if (proj === '3D') {
      viewer.scene.morphTo3D(1.2);
    } else {
      viewer.scene.morphTo2D(1.2);
    }
  };

  return (
    <>
      {/* Floating Tactical Location Search Bar */}
      <div className="map-search-bar-container">
        <form onSubmit={handleCustomSearchSubmit} className="map-search-form">
          <Search size={14} className="search-icon text-cyan" />
          <input
            type="text"
            className="map-search-input font-mono"
            placeholder="Search location or lat, lon..."
            value={searchQuery}
            onChange={(e) => {
              setSearchQuery(e.target.value);
              setShowSearchDropdown(true);
            }}
            onFocus={() => setShowSearchDropdown(true)}
          />
        </form>

        {showSearchDropdown && (
          <div className="map-search-dropdown font-mono text-xs">
            <span className="dropdown-title">Tactical Sector Presets:</span>
            {searchPresets.map((preset, idx) => (
              <div
                key={idx}
                className="dropdown-item"
                onClick={() => handleLocationSearch(preset.lat, preset.lon, preset.alt)}
              >
                <MapPin size={12} className="text-rose" />
                <span>{preset.label}</span>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* Main Map Navigation HUD Rail */}
      <div className="map-hud-controls" role="toolbar" aria-label="Map Camera & Projection Controls">
        {/* Zoom Controls */}
        <div className="hud-button-group">
          <button onClick={handleZoomIn} className="hud-btn" title="Zoom In" aria-label="Zoom In">
            <ZoomIn size={16} />
          </button>
          <button onClick={handleZoomOut} className="hud-btn" title="Zoom Out" aria-label="Zoom Out">
            <ZoomOut size={16} />
          </button>
        </div>

        {/* Orientation & Tilt Controls */}
        <div className="hud-button-group">
          <button
            onClick={handleResetNorth}
            className="hud-btn"
            title="Reset to True North (0°)"
            aria-label="Reset North"
          >
            <Compass size={16} />
          </button>
          <button
            onClick={handleTopDown}
            className="hud-btn"
            title="Top-Down Nadir View (-90°)"
            aria-label="Top-Down View"
          >
            <ArrowUp size={16} />
          </button>
          <button
            onClick={handleResetHome}
            className="hud-btn"
            title="Global Overview View"
            aria-label="Global Overview"
          >
            <Maximize2 size={16} />
          </button>
          <button
            onClick={handleFlyToBangalore}
            className="hud-btn"
            title="Focus Bangalore Threat Sector (12.9716° N, 77.5946° E)"
            aria-label="Focus Bangalore Threat Zone"
          >
            <MapPin size={16} color="#ef4444" />
          </button>
        </div>

        {/* Fly-to Focus Target */}
        {selectedEntityId && (
          <div className="hud-button-group">
            <button
              onClick={handleFlyToEntity}
              className="hud-btn active-focus"
              title={`Focus on Selected Entity (${selectedEntityId.substring(0, 10)})`}
              aria-label="Focus Selected Entity"
            >
              <Crosshair size={16} />
            </button>
          </div>
        )}

        {/* Street-Level Exploration Button */}
        <div className="hud-button-group">
          <button
            onClick={onOpenStreetView}
            className="hud-btn hud-btn-street"
            title="Open Street-Level Reconnaissance & Street View"
            aria-label="Street View"
          >
            <Eye size={16} className="text-cyan" />
          </button>
        </div>

        {/* 3D Globe / 2D Map Toggle */}
        <div className="hud-button-group mode-switch-group">
          <button
            onClick={() => handleSwitchProjection('3D')}
            className={`hud-btn-mode ${currentProjection === '3D' ? 'active' : ''}`}
            title="Switch to 3D Globe"
          >
            <Globe size={14} />
            <span>3D</span>
          </button>
          <button
            onClick={() => handleSwitchProjection('2D')}
            className={`hud-btn-mode ${currentProjection === '2D' ? 'active' : ''}`}
            title="Switch to 2D Flat Map"
          >
            <MapIcon size={14} />
            <span>2D</span>
          </button>
        </div>

        {/* Map Provider Selector & Settings Button */}
        <div className="hud-button-group mode-switch-group">
          <button
            onClick={onOpenSettings}
            className="hud-btn-settings"
            title={`Active Map: ${MAP_MODES[currentMapMode].name}. Click to configure 3D tiles & API keys.`}
          >
            <Layers size={13} className="text-cyan" />
            <span className="font-mono text-xs">{MAP_MODES[currentMapMode].shortLabel}</span>
            <Settings size={12} className="text-muted" />
          </button>
        </div>
      </div>
    </>
  );
};
