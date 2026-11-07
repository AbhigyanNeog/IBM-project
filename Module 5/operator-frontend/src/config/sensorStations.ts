/**
 * Authoritative Sensor & Camera Station Georeferences (Module 1 Hardware).
 *
 * Provides physical deployment coordinates for Module 1 cameras and mobile streams
 * within the Southern Zone / Bangalore Research Trial operational perimeter.
 */

export interface SensorStation {
  stationId: string;
  sourceId: string;
  name: string;
  type: 'WORKSTATION_CAMERA' | 'MOBILE_PATROL' | 'AERIAL_UAV' | 'STATIC_GEOFENCE';
  description: string;
  coordinates: {
    lat: number;
    lon: number;
    alt: number;
  };
  coverageRadiusMeters: number;
  fovDegrees: number;
  headingDegrees: number;
  status: 'ACTIVE' | 'STANDBY' | 'OFFLINE';
}

export const SENSOR_STATIONS: Record<string, SensorStation> = {
  'laptop-webcam-01': {
    stationId: 'STA-LAPTOP-01',
    sourceId: 'laptop-webcam-01',
    name: 'Workstation 1 (C2 Command Console)',
    type: 'WORKSTATION_CAMERA',
    description: 'Fixed high-definition workstation camera monitoring tactical C2 intake.',
    coordinates: {
      lat: 12.934421,
      lon: 77.606042,
      alt: 25.0, // CHRIST University Central Operations Lab
    },
    coverageRadiusMeters: 15,
    fovDegrees: 78,
    headingDegrees: 45,
    status: 'ACTIVE',
  },
  'phone-cam-01': {
    stationId: 'STA-MOBILE-01',
    sourceId: 'phone-cam-01',
    name: 'Mobile Patrol Alpha (Smartphone 1)',
    type: 'MOBILE_PATROL',
    description: 'Handheld smartphone sensor streaming live 1080p reconnaissance from field perimeter.',
    coordinates: {
      lat: 12.972510,
      lon: 77.595020,
      alt: 18.0,
    },
    coverageRadiusMeters: 40,
    fovDegrees: 84,
    headingDegrees: 310,
    status: 'ACTIVE',
  },
  'phone-cam-02': {
    stationId: 'STA-MOBILE-02',
    sourceId: 'phone-cam-02',
    name: 'Mobile Patrol Beta (Smartphone 2)',
    type: 'MOBILE_PATROL',
    description: 'Secondary smartphone patrol monitoring restricted access corridor.',
    coordinates: {
      lat: 12.973050,
      lon: 77.594010,
      alt: 18.0,
    },
    coverageRadiusMeters: 40,
    fovDegrees: 84,
    headingDegrees: 125,
    status: 'ACTIVE',
  },
  'drone-cam-alpha': {
    stationId: 'STA-UAV-ALPHA',
    sourceId: 'drone-cam-alpha',
    name: 'Aerial Recon UAV Alpha (VisDrone)',
    type: 'AERIAL_UAV',
    description: 'High-altitude autonomous aerial surveillance tracking perimeter transit.',
    coordinates: {
      lat: 12.974020,
      lon: 77.593010,
      alt: 55.0,
    },
    coverageRadiusMeters: 250,
    fovDegrees: 90,
    headingDegrees: 180,
    status: 'ACTIVE',
  },
  'drone-cam-beta': {
    stationId: 'STA-UAV-BETA',
    sourceId: 'drone-cam-beta',
    name: 'Aerial Recon UAV Beta (VisDrone)',
    type: 'AERIAL_UAV',
    description: 'Secondary aerial tracking drone providing cross-camera angle confirmation.',
    coordinates: {
      lat: 12.973540,
      lon: 77.592530,
      alt: 60.0,
    },
    coverageRadiusMeters: 250,
    fovDegrees: 90,
    headingDegrees: 90,
    status: 'ACTIVE',
  },
};

