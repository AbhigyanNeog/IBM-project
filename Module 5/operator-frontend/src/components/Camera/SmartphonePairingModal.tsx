import React, { useState, useEffect } from 'react';
import {
  QrCode,
  X,
  Copy,
  Check,
  Smartphone,
  AlertCircle,
  ExternalLink,
  Edit2,
  CheckCircle2,
} from 'lucide-react';
import { QRCodeSVG } from './QRCodeSVG';

interface SmartphonePairingModalProps {
  sourceId: string;
  lanIp: string;
  onClose: () => void;
  onSourceChange?: (sourceId: string) => void;
  isActiveM1?: boolean;
  m2Status?: string;
  fps?: number;
  lastSequence?: number;
}

export const SmartphonePairingModal: React.FC<SmartphonePairingModalProps> = ({
  sourceId,
  lanIp: initialLanIp,
  onClose,
  onSourceChange,
  isActiveM1 = false,
  m2Status,
  fps = 0,
  lastSequence = 0,
}) => {
  const [currentLanIp, setCurrentLanIp] = useState<string>(initialLanIp);
  const [protocol, setProtocol] = useState<'http' | 'https'>('https');
  const [port, setPort] = useState<number>(8443);
  const [isEditingIp, setIsEditingIp] = useState(false);
  const [customIpInput, setCustomIpInput] = useState<string>(initialLanIp);
  const [customPortInput, setCustomPortInput] = useState<string>('8443');
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    setCurrentLanIp(initialLanIp);
    setCustomIpInput(initialLanIp);
  }, [initialLanIp]);

  const pairingUrl = `${protocol}://${currentLanIp}:${port}/camera?source_id=${sourceId}`;

  const handleCopyUrl = async () => {
    try {
      await navigator.clipboard.writeText(pairingUrl);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    } catch {
      const input = document.createElement('input');
      input.value = pairingUrl;
      document.body.appendChild(input);
      input.select();
      document.execCommand('copy');
      document.body.removeChild(input);
      setCopied(true);
      setTimeout(() => setCopied(false), 2500);
    }
  };

  const handleToggleProtocol = (newProto: 'http' | 'https') => {
    setProtocol(newProto);
    const newPort = newProto === 'https' ? 8443 : 8001;
    setPort(newPort);
    setCustomPortInput(String(newPort));
  };

  const handleSaveIp = () => {
    const trimmed = customIpInput.trim();
    if (trimmed) {
      setCurrentLanIp(trimmed);
    }
    const p = parseInt(customPortInput.trim(), 10);
    if (!isNaN(p) && p > 0 && p < 65536) {
      setPort(p);
    }
    setIsEditingIp(false);
  };

  // Determine connection status
  const isConnected = isActiveM1 || m2Status === 'connected_and_processing';
  const isDelayed = m2Status === 'connected_delayed';

  return (
    <div className="c2-modal-backdrop" onClick={onClose} role="dialog" aria-modal="true">
      <div
        className="c2-modal-card pairing-modal"
        onClick={(e) => e.stopPropagation()}
        aria-labelledby="pairing-modal-title"
      >
        {/* Modal Header */}
        <div className="c2-modal-header">
          <div className="c2-modal-title-group">
            <div className="modal-icon-badge">
              <QrCode size={18} className="text-cyan" />
            </div>
            <div>
              <h3 id="pairing-modal-title">Smartphone Camera Pairing</h3>
              <span className="modal-subtitle">Real-Time Mobile Video Ingestion (Module 1 & 2)</span>
            </div>
          </div>
          <button
            onClick={onClose}
            className="c2-btn-icon-close"
            aria-label="Close modal"
            title="Close (Esc)"
          >
            <X size={18} />
          </button>
        </div>

        {/* Source Selector Pills */}
        <div className="pairing-source-toggle">
          <span className="toggle-label">Target Channel:</span>
          <div className="source-pill-group">
            <button
              className={`source-pill ${sourceId === 'phone-cam-01' ? 'active' : ''}`}
              onClick={() => onSourceChange?.('phone-cam-01')}
            >
              <Smartphone size={13} />
              <span>Smartphone 1 (phone-cam-01)</span>
            </button>
            <button
              className={`source-pill ${sourceId === 'phone-cam-02' ? 'active' : ''}`}
              onClick={() => onSourceChange?.('phone-cam-02')}
            >
              <Smartphone size={13} />
              <span>Smartphone 2 (phone-cam-02)</span>
            </button>
          </div>
        </div>

        {/* Live Status Indicator Bar */}
        <div className={`pairing-status-banner status-${isConnected ? 'connected' : isDelayed ? 'delayed' : 'waiting'}`}>
          <div className="status-indicator-dot" />
          <div className="status-details">
            <span className="status-title">
              {isConnected
                ? 'Camera Active & Streaming'
                : isDelayed
                ? 'Camera Connected (Ingestion Delayed)'
                : 'Waiting for Mobile Camera Connection...'}
            </span>
            <span className="status-sub">
              {isConnected
                ? `Ingesting at ${fps.toFixed(1)} FPS • Frame Sequence #${lastSequence}`
                : 'Scan the QR code below on your Android or iOS smartphone'}
            </span>
          </div>
          {isConnected && <CheckCircle2 size={16} className="text-emerald" />}
        </div>

        {/* Modal Body / Scrollable Content */}
        <div className="c2-modal-body">
          {/* QR Code Container */}
          <div className="qr-display-section">
            <div className="qr-frame-box">
              <QRCodeSVG
                value={pairingUrl}
                size={190}
                className="pairing-qr-svg"
              />
              <div className="qr-badge font-mono">{sourceId}</div>
            </div>

            <div className="instructions-card">
              <h4>Quick Connection Instructions:</h4>
              <ol className="steps-list">
                <li>
                  Connect your smartphone to the <strong>same Wi-Fi network</strong> ({currentLanIp}).
                </li>
                <li>
                  Scan the QR code below on your phone to open the <strong>Secure HTTPS Camera Client</strong>.
                </li>
                <li>
                  <strong>First-time SSL Trust:</strong> When Chrome displays <em>'Your connection is not private'</em>, tap <strong>'Advanced'</strong> &rarr; <strong>'Proceed to {currentLanIp} (unsafe)'</strong>.
                </li>
                <li>
                  Tap <strong>'Allow'</strong> for Camera access, then tap <strong>'▶ START LIVE STREAMING'</strong> for continuous real-time video into Module 1 and Module 2!
                </li>
              </ol>
            </div>
          </div>

          {/* Connection URL Box with Copy Button & Protocol/Port Selector */}
          <div className="connection-url-section">
            <div className="section-label-row">
              <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
                <span className="section-label">Channel Mode:</span>
                <button
                  type="button"
                  onClick={() => handleToggleProtocol('https')}
                  style={{
                    background: protocol === 'https' ? 'rgba(16, 185, 129, 0.2)' : 'rgba(255,255,255,0.06)',
                    border: '1px solid ' + (protocol === 'https' ? '#10b981' : 'rgba(255,255,255,0.15)'),
                    color: protocol === 'https' ? '#10b981' : '#9ca3af',
                    borderRadius: 4,
                    padding: '2px 8px',
                    fontSize: 11,
                    fontFamily: 'monospace',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                  title="HTTPS Secure Stream for Continuous getUserMedia"
                >
                  🔒 HTTPS (Port {protocol === 'https' ? port : 8443})
                </button>
                <button
                  type="button"
                  onClick={() => handleToggleProtocol('http')}
                  style={{
                    background: protocol === 'http' ? 'rgba(6, 182, 212, 0.2)' : 'rgba(255,255,255,0.06)',
                    border: '1px solid ' + (protocol === 'http' ? '#06b6d4' : 'rgba(255,255,255,0.15)'),
                    color: protocol === 'http' ? '#06b6d4' : '#9ca3af',
                    borderRadius: 4,
                    padding: '2px 8px',
                    fontSize: 11,
                    fontFamily: 'monospace',
                    fontWeight: 600,
                    cursor: 'pointer',
                  }}
                  title="HTTP Stream (Snap & Ingest Frame fallback)"
                >
                  ⚡ HTTP (Port {protocol === 'http' ? port : 8001})
                </button>
              </div>

              <button
                type="button"
                className="btn-edit-ip"
                onClick={() => setIsEditingIp(!isEditingIp)}
                title="Change Host IP or Port if connecting across different network adapters"
              >
                <Edit2 size={11} />
                <span>{isEditingIp ? 'Cancel' : 'Edit IP/Port'}</span>
              </button>
            </div>

            {isEditingIp ? (
              <div className="ip-edit-row" style={{ display: 'flex', gap: 6, marginTop: 6 }}>
                <input
                  type="text"
                  value={customIpInput}
                  onChange={(e) => setCustomIpInput(e.target.value)}
                  placeholder="Host IP (e.g. 172.16.214.161)"
                  className="ip-input font-mono"
                  style={{ flex: 2 }}
                  autoFocus
                />
                <input
                  type="text"
                  value={customPortInput}
                  onChange={(e) => setCustomPortInput(e.target.value)}
                  placeholder="Port (8443 / 8001)"
                  className="ip-input font-mono"
                  style={{ flex: 1 }}
                />
                <button type="button" onClick={handleSaveIp} className="btn-ip-save">
                  Save
                </button>
              </div>
            ) : null}

            <div className="url-copy-container font-mono">
              <span className="url-text font-mono" title={pairingUrl}>
                {pairingUrl}
              </span>
              <button
                type="button"
                className={`btn-copy-url ${copied ? 'copied' : ''}`}
                onClick={handleCopyUrl}
                title="Copy URL to clipboard"
              >
                {copied ? <Check size={13} className="text-emerald" /> : <Copy size={13} />}
                <span>{copied ? 'Copied!' : 'Copy URL'}</span>
              </button>
            </div>
          </div>

          {/* Practical Note */}
          <div className="security-notice font-sans">
            <AlertCircle size={13} className="text-cyan" />
            <span>
              <strong>Secure Context Active:</strong> HTTPS with Subject Alternative Name (SAN) permits Android Chrome and iOS Safari to grant continuous camera streaming via <code>getUserMedia()</code>. Instant <em>'📸 SNAP & INGEST FRAME'</em> photo capture is also supported.
            </span>
          </div>
        </div>

        {/* Modal Footer */}
        <div className="c2-modal-footer">
          <div className="footer-left font-mono text-xs text-muted">
            Host: <strong className="text-cyan">{currentLanIp}</strong> | Source:{' '}
            <strong className="text-cyan">{sourceId}</strong>
          </div>
          <div className="footer-right">
            <a
              href={pairingUrl}
              target="_blank"
              rel="noreferrer"
              className="btn-test-link"
              title="Open stream client in local browser tab for test verification"
            >
              <ExternalLink size={13} />
              <span>Open Local Test Tab</span>
            </a>
            <button type="button" onClick={onClose} className="btn-modal-done">
              Done
            </button>
          </div>
        </div>
      </div>
    </div>
  );
};
