import React from 'react';
import {
  X,
  Compass,
  MapPin,
  ExternalLink,
  Navigation,
  Globe,
  CheckCircle2,
  Layers,
} from 'lucide-react';
import { GOOGLE_MAPS_API_KEY } from '../../config/mapProfiles';

interface StreetViewModalProps {
  isOpen: boolean;
  onClose: () => void;
  target: {
    label: string;
    entityId: string;
    lat: number;
    lon: number;
    alt?: number;
    zone?: string;
  } | null;
  onReturnToGlobe?: () => void;
}

export const StreetViewModal: React.FC<StreetViewModalProps> = ({
  isOpen,
  onClose,
  target,
  onReturnToGlobe,
}) => {
  const heading = 0;
  const pitch = 0;

  if (!isOpen || !target) return null;

  const hasApiKey = Boolean(GOOGLE_MAPS_API_KEY);
  const { lat, lon, alt = 20, label, entityId, zone = 'OSM Bangalore Sector' } = target;

  // Google Maps Street View Embed URL (when key is available)
  const streetViewEmbedUrl = hasApiKey
    ? `https://www.google.com/maps/embed/v1/streetview?key=${GOOGLE_MAPS_API_KEY}&location=${lat},${lon}&heading=${heading}&pitch=${pitch}&fov=90`
    : null;

  // Direct web link for Google Maps Street View
  const directMapsUrl = `https://www.google.com/maps/@?api=1&map_action=pano&viewpoint=${lat},${lon}&heading=${heading}&pitch=${pitch}`;

  // Nearby arterial landmarks and transit corridors (Bangalore Central / Southern Zone reference)
  const nearbyLandmarks = [
    { name: 'HAL Old Airport Road / Defense Aeroway', distance: '~350m North', type: 'RESTRICTED_TRANSIT' },
    { name: 'Cubbon Park Defense Perimeter & MG Road', distance: '~600m West', type: 'PRIMARY_CORRIDOR' },
    { name: 'Kasturba Road Junction', distance: '~750m South', type: 'ROAD_INTERSECTION' },
    { name: 'CHRIST (Deemed to be University) C2 Center', distance: '4.2 km South', type: 'COMMAND_LAB' },
  ];

  const handleReturn = () => {
    onClose();
    if (onReturnToGlobe) {
      onReturnToGlobe();
    }
  };

  return (
    <div className="streetview-modal-backdrop" onClick={onClose} role="dialog" aria-modal="true">
      <div className="streetview-modal-container" onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="streetview-modal-header">
          <div className="title-group">
            <Compass size={18} className="text-cyan" />
            <div>
              <h3>Street-Level Tactical Exploration</h3>
              <span className="sub-title font-mono text-xs">
                {label} ({entityId}) — [{lat.toFixed(6)}° N, {lon.toFixed(6)}° E]
              </span>
            </div>
          </div>

          <div className="header-actions">
            <button
              onClick={handleReturn}
              className="btn-return-globe"
              title="Return to 3D Tactical Globe"
            >
              <Globe size={14} />
              <span>Return to 3D Globe</span>
            </button>
            <button onClick={onClose} className="btn-modal-close" aria-label="Close">
              <X size={18} />
            </button>
          </div>
        </div>

        {/* Content Area */}
        <div className="streetview-modal-body">
          {/* Main Panorama / Street View Area */}
          <div className="streetview-viewport">
            {streetViewEmbedUrl ? (
              <iframe
                title="Google Street View Panorama"
                src={streetViewEmbedUrl}
                className="streetview-iframe"
                loading="lazy"
                allowFullScreen
              />
            ) : (
              <div className="streetview-tactical-fallback">
                {/* High-Resolution OpenStreetMap Tactical Street Network */}
                <iframe
                  title="OpenStreetMap Street Network View"
                  src={`https://www.openstreetmap.org/export/embed.html?bbox=${lon - 0.005}%2C${lat - 0.003}%2C${lon + 0.005}%2C${lat + 0.003}&layer=mapnik&marker=${lat}%2C${lon}`}
                  className="streetview-iframe"
                  loading="lazy"
                />
                <div className="streetview-overlay-notice">
                  <div className="notice-badge">
                    <CheckCircle2 size={14} className="text-emerald" />
                    <span>OpenStreetMap High-Resolution Street Network Active</span>
                  </div>
                  <p className="notice-text">
                    Displaying authoritative road geometries, building footprints, and sector boundaries from OpenStreetMap Southern Zone.
                    {!hasApiKey && (
                      <span className="block text-muted text-xs mt-1">
                        To enable Google 360° Street View panoramas, configure <code>VITE_GOOGLE_MAPS_API_KEY</code> with the Maps JavaScript API.
                      </span>
                    )}
                  </p>
                </div>
              </div>
            )}

            {/* Quick Viewport Compass Overlay */}
            <div className="streetview-compass-badge font-mono text-xs">
              <span>HDG: {heading}°</span> | <span>PITCH: {pitch}°</span> | <span>ALT: {alt}m</span>
            </div>
          </div>

          {/* Side Inspection Rail: Landmark & Coordinate Intel */}
          <div className="streetview-intel-rail">
            <div className="intel-block">
              <h5 className="rail-heading">
                <MapPin size={13} className="text-rose" />
                <span>Geographic Target Data</span>
              </h5>
              <div className="intel-kpi-grid font-mono text-xs">
                <div className="kpi-cell">
                  <span className="kpi-label">Latitude:</span>
                  <span className="kpi-value text-cyan">{lat.toFixed(6)}° N</span>
                </div>
                <div className="kpi-cell">
                  <span className="kpi-label">Longitude:</span>
                  <span className="kpi-value text-cyan">{lon.toFixed(6)}° E</span>
                </div>
                <div className="kpi-cell">
                  <span className="kpi-label">Elevation:</span>
                  <span className="kpi-value">{alt.toFixed(1)}m ASL</span>
                </div>
                <div className="kpi-cell">
                  <span className="kpi-label">Sector Zone:</span>
                  <span className="kpi-value text-amber">{zone}</span>
                </div>
              </div>
            </div>

            <div className="intel-block">
              <h5 className="rail-heading">
                <Navigation size={13} className="text-cyan" />
                <span>Surrounding Roads & Landmarks</span>
              </h5>
              <ul className="landmarks-list text-xs">
                {nearbyLandmarks.map((lm, idx) => (
                  <li key={idx} className="landmark-item">
                    <span className="landmark-name">{lm.name}</span>
                    <span className="landmark-dist font-mono text-cyan">{lm.distance}</span>
                  </li>
                ))}
              </ul>
            </div>

            <div className="intel-block">
              <h5 className="rail-heading">
                <Layers size={13} className="text-emerald" />
                <span>External Mapping Actions</span>
              </h5>
              <div className="external-links-group">
                <a
                  href={directMapsUrl}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-external-map"
                >
                  <ExternalLink size={13} />
                  <span>Open in Google Maps / Street View</span>
                </a>
                <a
                  href={`https://www.openstreetmap.org/?mlat=${lat}&mlon=${lon}#map=18/${lat}/${lon}`}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="btn-external-map"
                >
                  <ExternalLink size={13} />
                  <span>Inspect on OpenStreetMap</span>
                </a>
              </div>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
