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
} from 'lucide-react';

interface MapNavigationControlsProps {
  viewer: Cesium.Viewer | null;
  selectedEntityPosition?: Cesium.Cartesian3 | null;
  selectedEntityId?: string | null;
}

export const MapNavigationControls: React.FC<MapNavigationControlsProps> = ({
  viewer,
  selectedEntityPosition,
  selectedEntityId,
}) => {
  const [currentMode, setCurrentMode] = useState<'3D' | '2D' | 'CV'>('3D');

  if (!viewer) return null;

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
      destination: Cesium.Cartesian3.fromDegrees(78.9629, 20.5937, 15000000), // Centered on Southern Asia / Global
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
      viewer.camera.flyTo({
        destination: Cesium.Cartesian3.add(
          selectedEntityPosition,
          new Cesium.Cartesian3(5000, 5000, 5000),
          new Cesium.Cartesian3()
        ),
        orientation: {
          heading: Cesium.Math.toRadians(0),
          pitch: Cesium.Math.toRadians(-45),
          roll: 0,
        },
        duration: 1.5,
      });
    }
  };

  // Quick Focus: Bangalore OSM Southern Zone Threat Area
  const handleFlyToBangalore = () => {
    viewer.camera.flyTo({
      destination: Cesium.Cartesian3.fromDegrees(77.596443, 12.973397, 12000),
      orientation: {
        heading: Cesium.Math.toRadians(0),
        pitch: Cesium.Math.toRadians(-45),
        roll: 0,
      },
      duration: 1.5,
    });
  };

  // Scene Mode Toggle: 3D Globe vs 2D Flat vs Columbus View
  const handleSwitchSceneMode = (mode: '3D' | '2D' | 'CV') => {
    setCurrentMode(mode);
    if (mode === '3D') {
      viewer.scene.morphTo3D(1.2);
    } else if (mode === '2D') {
      viewer.scene.morphTo2D(1.2);
    } else if (mode === 'CV') {
      viewer.scene.morphToColumbusView(1.2);
    }
  };

  return (
    <div className="map-hud-controls" role="toolbar" aria-label="Map Camera & Projection Controls">
      {/* Zoom Controls */}
      <div className="hud-button-group">
        <button
          onClick={handleZoomIn}
          className="hud-btn"
          title="Zoom In"
          aria-label="Zoom In"
        >
          <ZoomIn size={16} />
        </button>
        <button
          onClick={handleZoomOut}
          className="hud-btn"
          title="Zoom Out"
          aria-label="Zoom Out"
        >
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
          title="Focus Bangalore Threat Zone (Module 3 OSM Sector)"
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
            title={`Focus on Selected Entity (${selectedEntityId.substring(0, 8)})`}
            aria-label="Focus Selected Entity"
          >
            <Crosshair size={16} />
          </button>
        </div>
      )}

      {/* 3D Globe / 2D Map / Columbus View Modes */}
      <div className="hud-button-group mode-switch-group">
        <button
          onClick={() => handleSwitchSceneMode('3D')}
          className={`hud-btn-mode ${currentMode === '3D' ? 'active' : ''}`}
          title="Switch to 3D Globe"
          aria-label="3D Globe View"
        >
          <Globe size={14} />
          <span>3D</span>
        </button>
        <button
          onClick={() => handleSwitchSceneMode('2D')}
          className={`hud-btn-mode ${currentMode === '2D' ? 'active' : ''}`}
          title="Switch to 2D Flat Map (Natural Earth)"
          aria-label="2D Flat Map View"
        >
          <MapIcon size={14} />
          <span>2D</span>
        </button>
      </div>
    </div>
  );
};

