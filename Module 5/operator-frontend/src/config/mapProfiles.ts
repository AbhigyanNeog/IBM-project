/**
 * Map Profile & Provider Configurations for God's Eye 3D Tactical Globe.
 *
 * Supports:
 * - Google Maps Platform Photorealistic 3D Tiles (3D buildings, photorealistic mesh, terrain)
 * - High-Resolution Satellite Imagery (ArcGIS World Imagery + CartoDB Labels)
 * - Vector Road & Streets Network (CartoDB Voyager / OpenStreetMap)
 * - Air-Gapped Offline Grid (Zero-network local Natural Earth II assets)
 */

export type MapMode = 'google_3d' | 'satellite' | 'streets' | 'offline';

export interface MapProfileConfig {
  id: MapMode;
  name: string;
  shortLabel: string;
  description: string;
  requiresApiKey: boolean;
  apiKeyName?: string;
  enableTerrain: boolean;
  enable3DBuildings: boolean;
  enableLighting: boolean;
  attribution: string;
}

export const MAP_MODES: Record<MapMode, MapProfileConfig> = {
  google_3d: {
    id: 'google_3d',
    name: 'Google Maps Photorealistic 3D Tiles',
    shortLabel: 'Google 3D',
    description: 'Photorealistic 3D buildings, accurate global terrain, and seamless satellite texture from Google Maps Platform.',
    requiresApiKey: true,
    apiKeyName: 'VITE_GOOGLE_MAPS_API_KEY',
    enableTerrain: true,
    enable3DBuildings: true,
    enableLighting: true,
    attribution: 'Google Maps Platform — Map Tiles API © Google',
  },
  satellite: {
    id: 'satellite',
    name: 'High-Resolution Satellite & Aerial',
    shortLabel: 'Satellite',
    description: 'Sub-meter orbital satellite imagery with georeferenced road, highway, and landmark overlays.',
    requiresApiKey: false,
    enableTerrain: false,
    enable3DBuildings: false,
    enableLighting: false,
    attribution: 'Esri, Maxar, Earthstar Geographics, CNES/Airbus DS, USDA, USGS, AeroGRID, IGN, and the GIS User Community',
  },
  streets: {
    id: 'streets',
    name: 'Tactical Streets & Infrastructure (OSM)',
    shortLabel: 'Streets',
    description: 'Detailed vector street network, building footprints, arterial routes, and military/transit perimeters.',
    requiresApiKey: false,
    enableTerrain: false,
    enable3DBuildings: false,
    enableLighting: false,
    attribution: '© OpenStreetMap contributors, © CARTO',
  },
  offline: {
    id: 'offline',
    name: 'Air-Gapped Natural Earth Tactical Grid',
    shortLabel: 'Offline Grid',
    description: 'Zero-network local baseline. Operates entirely without external API keys or internet connection.',
    requiresApiKey: false,
    enableTerrain: false,
    enable3DBuildings: false,
    enableLighting: false,
    attribution: 'Local Natural Earth II Offline Grid (Air-Gapped)',
  },
};

const metaEnv = (import.meta as any).env || {};

export const DEFAULT_MAP_MODE: MapMode =
  (metaEnv.VITE_DEFAULT_MAP_MODE as MapMode) ||
  (metaEnv.VITE_GOOGLE_MAPS_API_KEY ? 'google_3d' : 'satellite');

export const GOOGLE_MAPS_API_KEY: string =
  (metaEnv.VITE_GOOGLE_MAPS_API_KEY as string) || '';

export const CESIUM_ION_TOKEN: string =
  (metaEnv.VITE_CESIUM_ION_TOKEN as string) || '';

// Geographic Reference Origin (Bangalore Defense / Regional Operations Sector)
export const REGIONAL_OPERATIONAL_ORIGIN = {
  name: 'Bangalore Operational Sector',
  lat: Number(metaEnv.VITE_REF_LATITUDE || 12.9716),
  lon: Number(metaEnv.VITE_REF_LONGITUDE || 77.5946),
  alt: 920.0, // Bangalore elevation ~920m ASL
};
