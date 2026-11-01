/**
 * Map Profile Configurations for God's Eye View.
 *
 * Strict separation:
 * - OFFLINE (Air-Gapped): Zero outbound network requests. Uses local tiles / natural earth assets.
 * - CLOUD (Authorized internet): External satellite imagery / OSM only when explicitly enabled.
 */

export interface MapProfileConfig {
  mode: 'offline' | 'cloud';
  terrainEnabled: boolean;
  baseLayerName: string;
  enableExternalRequests: boolean;
  attribution: string;
}

export const MAP_PROFILES: Record<'offline' | 'cloud', MapProfileConfig> = {
  offline: {
    mode: 'offline',
    terrainEnabled: false,
    baseLayerName: 'Air-Gapped Natural Earth Grid',
    enableExternalRequests: false,
    attribution: 'Local Offline Baseline (Zero Network)',
  },
  cloud: {
    mode: 'cloud',
    terrainEnabled: true,
    baseLayerName: 'Cloud Satellite (Pending Authorization)',
    enableExternalRequests: true,
    attribution: 'Cloud Provider (Requires Authorization)',
  },
};

