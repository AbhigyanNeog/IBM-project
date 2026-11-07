import React, { useState } from 'react';
import {
  X,
  Settings,
  Key,
  CheckCircle2,
  ExternalLink,
  Layers,
  HelpCircle,
} from 'lucide-react';
import { MapMode, MAP_MODES, GOOGLE_MAPS_API_KEY } from '../../config/mapProfiles';

interface MapSettingsModalProps {
  isOpen: boolean;
  onClose: () => void;
  currentMode: MapMode;
  onSelectMode: (mode: MapMode) => void;
  runtimeApiKey: string;
  onSetRuntimeApiKey: (key: string) => void;
}

export const MapSettingsModal: React.FC<MapSettingsModalProps> = ({
  isOpen,
  onClose,
  currentMode,
  onSelectMode,
  runtimeApiKey,
  onSetRuntimeApiKey,
}) => {
  const [inputKey, setInputKey] = useState<string>(runtimeApiKey || GOOGLE_MAPS_API_KEY);
  const [savedSuccess, setSavedSuccess] = useState<boolean>(false);

  if (!isOpen) return null;

  const effectiveKey = inputKey.trim() || runtimeApiKey || GOOGLE_MAPS_API_KEY;
  const isKeyConfigured = Boolean(effectiveKey);

  const handleSaveKey = () => {
    onSetRuntimeApiKey(inputKey.trim());
    setSavedSuccess(true);
    setTimeout(() => setSavedSuccess(false), 3000);
  };

  return (
    <div className="streetview-modal-backdrop" onClick={onClose} role="dialog" aria-modal="true">
      <div className="map-settings-modal-container" onClick={(e) => e.stopPropagation()}>
        {/* Header */}
        <div className="streetview-modal-header">
          <div className="title-group">
            <Settings size={18} className="text-cyan" />
            <div>
              <h3>Geospatial Intelligence Map Settings</h3>
              <span className="sub-title font-mono text-xs">
                Map Engine Configuration, 3D Tiles & API Providers
              </span>
            </div>
          </div>
          <button onClick={onClose} className="btn-modal-close" aria-label="Close">
            <X size={18} />
          </button>
        </div>

        <div className="settings-modal-body">
          {/* Section 1: Active Map Mode Selection */}
          <div className="settings-section">
            <h4 className="section-title">
              <Layers size={14} className="text-cyan" />
              <span>Select Active Map Imagery & 3D Engine</span>
            </h4>
            <div className="map-mode-grid">
              {(Object.keys(MAP_MODES) as MapMode[]).map((modeKey) => {
                const mode = MAP_MODES[modeKey];
                const isSelected = currentMode === modeKey;
                const requiresKeyMissing = mode.requiresApiKey && !isKeyConfigured;

                return (
                  <div
                    key={modeKey}
                    className={`mode-card ${isSelected ? 'selected' : ''} ${requiresKeyMissing ? 'requires-key' : ''}`}
                    onClick={() => {
                      if (!requiresKeyMissing) {
                        onSelectMode(modeKey);
                      }
                    }}
                  >
                    <div className="mode-card-header">
                      <strong className="mode-title">{mode.name}</strong>
                      {isSelected && <span className="mode-active-pill">ACTIVE</span>}
                    </div>
                    <p className="mode-desc">{mode.description}</p>
                    <div className="mode-footer">
                      <span className="mode-attr font-mono">{mode.attribution.split('—')[0]}</span>
                      {mode.requiresApiKey && (
                        <span className={`key-pill ${isKeyConfigured ? 'configured' : 'missing'}`}>
                          {isKeyConfigured ? 'API Key Active' : 'API Key Required'}
                        </span>
                      )}
                    </div>
                  </div>
                );
              })}
            </div>
          </div>

          {/* Section 2: Google Maps Platform API Key Setup */}
          <div className="settings-section">
            <h4 className="section-title">
              <Key size={14} className="text-amber" />
              <span>Google Maps Platform API Key (Photorealistic 3D Tiles)</span>
            </h4>
            <div className="api-key-config-box">
              <div className="key-input-row">
                <input
                  type="password"
                  className="key-input font-mono"
                  placeholder="Enter Google Maps API Key (AIza...)"
                  value={inputKey}
                  onChange={(e) => setInputKey(e.target.value)}
                />
                <button onClick={handleSaveKey} className="btn-save-key">
                  Apply Key
                </button>
              </div>

              {savedSuccess && (
                <div className="save-feedback text-emerald text-xs mt-1">
                  <CheckCircle2 size={12} />
                  <span>API Key applied to current session!</span>
                </div>
              )}

              <div className="key-status-row font-mono text-xs mt-2">
                <span className="text-muted">Environment Key (`VITE_GOOGLE_MAPS_API_KEY`):</span>
                <span className={GOOGLE_MAPS_API_KEY ? 'text-emerald' : 'text-amber'}>
                  {GOOGLE_MAPS_API_KEY ? 'Configured in build' : 'Not set in environment'}
                </span>
              </div>
            </div>

            {/* Step-by-Step Setup Instructions */}
            <div className="setup-instructions-card">
              <div className="instructions-header">
                <HelpCircle size={13} className="text-cyan" />
                <strong className="text-xs">Setup Instructions for Google Photorealistic 3D Tiles:</strong>
              </div>
              <ol className="instructions-list text-xs">
                <li>
                  Go to the{' '}
                  <a
                    href="https://console.cloud.google.com/"
                    target="_blank"
                    rel="noopener noreferrer"
                    className="text-cyan underline"
                  >
                    Google Cloud Console <ExternalLink size={10} className="inline" />
                  </a>{' '}
                  and select or create a project with billing enabled.
                </li>
                <li>
                  Enable the <strong>Map Tiles API</strong> and <strong>Maps JavaScript API</strong>.
                </li>
                <li>
                  Create an API key in <strong>APIs & Services → Credentials</strong>.
                </li>
                <li>
                  Add to your <code>.env</code> file: <code>VITE_GOOGLE_MAPS_API_KEY=your_key_here</code> or paste it above.
                </li>
              </ol>
            </div>
          </div>
        </div>
      </div>
    </div>
  );
};
