import React, { useState, useEffect, useRef } from 'react';
import {
  Smartphone,
  Video,
  Play,
  Square,
  QrCode,
  Cpu,
  ExternalLink,
  Layers,
  Radio,
} from 'lucide-react';
import { SmartphonePairingModal } from './SmartphonePairingModal';

interface M1SourceInfo {
  source_id: string;
  is_active: boolean;
  fps: number;
  last_sequence: number;
  last_seen: string | null;
  has_frame: boolean;
  enabled: boolean;
}

interface M2SourceInfo {
  source_id: string;
  status: 'connected_and_processing' | 'connected_delayed' | 'disconnected' | 'no_frames_yet';
  fps: number;
  last_sequence: number;
  last_seen: string | null;
  active_tracks_count: number;
  total_detections: number;
  total_frames: number;
  avg_inference_ms: number;
  has_frame: boolean;
}

interface M2GlobalStatus {
  service_id: string;
  consumer_status: string;
  nats_connected: boolean;
  total_frames_processed: number;
  active_sources_count: number;
  total_unit_events_published: number;
}

type FeedMode = 'raw' | 'ai' | 'split';

export const LiveCameraGrid: React.FC = () => {
  const [m1Sources, setM1Sources] = useState<Record<string, M1SourceInfo>>({});
  const [m2Sources, setM2Sources] = useState<Record<string, M2SourceInfo>>({});
  const [m2Status, setM2Status] = useState<M2GlobalStatus | null>(null);
  const [lanIp, setLanIp] = useState<string>('127.0.0.1');
  const [pairModalSource, setPairModalSource] = useState<string | null>(null);

  // Per-camera feed view mode: 'raw' | 'ai' | 'split'
  const [feedModes, setFeedModes] = useState<Record<string, FeedMode>>({
    'laptop-webcam-01': 'split',
    'phone-cam-01': 'ai',
    'phone-cam-02': 'ai',
  });

  // Timestamp ticker to bust browser image caches on fresh frames
  const [feedTick, setFeedTick] = useState<number>(Date.now());

  // Laptop Webcam State
  const [isWebcamActive, setIsWebcamActive] = useState(false);
  const [webcamFps, setWebcamFps] = useState(0);
  const [webcamSent, setWebcamSent] = useState(0);
  const [webcamInferenceMs, setWebcamInferenceMs] = useState<number | null>(null);
  const [detectedObjectsCount, setDetectedObjectsCount] = useState(0);

  // Dedicated refs
  const hiddenVideoRef = useRef<HTMLVideoElement | null>(null);
  const mediaStreamRef = useRef<MediaStream | null>(null);
  const captureTimerRef = useRef<ReturnType<typeof setInterval> | null>(null);
  const webcamSeqRef = useRef<number>(Math.floor(Date.now() % 1000000));
  const isUploadingRef = useRef<boolean>(false);
  const recentTimestampsRef = useRef<number[]>([]);

  // Fetch LAN IP, Module 1 stats, and Module 2 live stats
  useEffect(() => {
    const fetchInfo = async () => {
      const host = window.location.hostname;
      if (host && host !== 'localhost' && host !== '127.0.0.1') {
        setLanIp(host);
      }
      try {
        const ipResp = await fetch('/api/module1/api/system/ip');
        if (ipResp.ok) {
          const data = await ipResp.json();
          if (data.local_ip && !data.local_ip.startsWith('172.18.') && !data.local_ip.startsWith('172.17.')) {
            setLanIp(data.local_ip);
          } else if (host && host !== 'localhost' && host !== '127.0.0.1') {
            setLanIp(host);
          } else if (data.local_ip) {
            setLanIp(data.local_ip);
          }
        }
      } catch {
        if (host && host !== 'localhost' && host !== '127.0.0.1') {
          setLanIp(host);
        }
      }
    };
    fetchInfo();

    const fetchAllTelemetry = async () => {
      try {
        // Module 1 stats
        const m1Resp = await fetch('/api/module1/api/sources/stats');
        if (m1Resp.ok) {
          const data = await m1Resp.json();
          setM1Sources(data);
        }

        // Module 2 per-camera source metrics
        const m2Resp = await fetch('/api/module2/live/sources');
        if (m2Resp.ok) {
          const data = await m2Resp.json();
          setM2Sources(data);
        }

        // Module 2 global consumer status
        const m2StatResp = await fetch('/api/module2/live/status');
        if (m2StatResp.ok) {
          const data = await m2StatResp.json();
          setM2Status(data);
        }

        // Update image cache-busting timestamp
        setFeedTick(Date.now());
      } catch {
        // Module 1 or 2 offline
      }
    };

    fetchAllTelemetry();
    const interval = setInterval(fetchAllTelemetry, 1200);
    return () => clearInterval(interval);
  }, []);

  const setCameraFeedMode = (sourceId: string, mode: FeedMode) => {
    setFeedModes((prev) => ({ ...prev, [sourceId]: mode }));
  };

  // Toggle Laptop Webcam
  const handleToggleWebcam = async () => {
    if (!isWebcamActive) {
      try {
        const stream = await navigator.mediaDevices.getUserMedia({
          video: { width: { ideal: 640 }, height: { ideal: 480 } },
          audio: false,
        });
        mediaStreamRef.current = stream;

        if (hiddenVideoRef.current) {
          hiddenVideoRef.current.srcObject = stream;
          try {
            await hiddenVideoRef.current.play();
          } catch {}
        }
        setIsWebcamActive(true);

        const canvas = document.createElement('canvas');
        const ctx = canvas.getContext('2d');

        captureTimerRef.current = setInterval(async () => {
          const vid = hiddenVideoRef.current;
          if (!vid || isUploadingRef.current || !vid.videoWidth) return;
          isUploadingRef.current = true;

          try {
            canvas.width = vid.videoWidth;
            canvas.height = vid.videoHeight;
            if (ctx) {
              ctx.drawImage(vid, 0, 0, canvas.width, canvas.height);
              const dataUrl = canvas.toDataURL('image/jpeg', 0.75);

              webcamSeqRef.current += 1;
              const seq = webcamSeqRef.current;
              const capturedAt = new Date().toISOString();

              // 1. Ingest frame into Module 1
              fetch('/api/module1/ingest/frame', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  source_id: 'laptop-webcam-01',
                  sequence: seq,
                  captured_at: capturedAt,
                  image_base64: dataUrl,
                  filename: `laptop_cam_${seq}.jpg`,
                }),
              }).catch(() => {});

              setWebcamSent((prev) => prev + 1);

              // FPS calculation
              const now = performance.now();
              recentTimestampsRef.current.push(now);
              recentTimestampsRef.current = recentTimestampsRef.current.filter((t) => now - t < 3000);
              setWebcamFps(Number((recentTimestampsRef.current.length / 3).toFixed(1)));

              // 2. Direct AI Detection & ByteTrack tracking via Module 2
              const detResp = await fetch('/api/module2/detect/frame', {
                method: 'POST',
                headers: { 'Content-Type': 'application/json' },
                body: JSON.stringify({
                  source_id: 'laptop-webcam-01',
                  image_base64: dataUrl,
                  conf_threshold: 0.35,
                }),
              });
              if (detResp.ok) {
                const detData = await detResp.json();
                setWebcamInferenceMs(detData.inference_latency_ms);
                setDetectedObjectsCount(detData.active_tracks_count || detData.objects_detected || 0);
              }
            }
          } catch {
            // Ignore capture error
          } finally {
            isUploadingRef.current = false;
          }
        }, 300); // ~3.3 FPS
      } catch (err) {
        alert('Could not access laptop webcam: ' + (err as Error).message);
      }
    } else {
      setIsWebcamActive(false);
      if (captureTimerRef.current) clearInterval(captureTimerRef.current);
      if (mediaStreamRef.current) {
        mediaStreamRef.current.getTracks().forEach((track) => track.stop());
        mediaStreamRef.current = null;
      }
      if (hiddenVideoRef.current) hiddenVideoRef.current.srcObject = null;
      setWebcamFps(0);
    }
  };

  // Helper for camera status styling
  const getCameraStatusBadge = (sourceId: string, isActiveM1: boolean) => {
    const m2Info = m2Sources[sourceId];
    if (m2Info?.status === 'connected_and_processing') {
      return <span className="cam-pill streaming">AI TRACKING</span>;
    } else if (isActiveM1) {
      return <span className="cam-pill streaming">STREAMING</span>;
    } else if (m1Sources[sourceId]?.has_frame) {
      return <span className="cam-pill delayed">CONNECTED</span>;
    } else if (m2Info?.status === 'connected_delayed') {
      return <span className="cam-pill delayed">DELAYED</span>;
    }
    return <span className="cam-pill standby">STANDBY</span>;
  };

  return (
    <div className="live-camera-grid-panel">
      {/* Persistent off-screen video element for continuous background acquisition */}
      <video
        ref={hiddenVideoRef}
        autoPlay
        playsInline
        muted
        style={{ position: 'fixed', top: -9999, left: -9999, width: 640, height: 480, opacity: 0, pointerEvents: 'none' }}
      />

      {/* C2 Acquisition & Tracking Header */}
      <div className="camera-grid-header">
        <div className="header-title-box">
          <Layers size={16} className="text-cyan pulse-icon" />
          <div>
            <h2 className="title-text">REAL-TIME MULTI-CAMERA RECONNAISSANCE</h2>
            <p className="subtitle-text">
              Unified Edge Acquisition (Module 1) → YOLOv8n + ByteTrack (Module 2) → C2 Picture
            </p>
          </div>
        </div>

        <div className="header-actions">
          <div className="lan-ip-chip font-mono">
            <Radio size={12} className="text-emerald" />
            <span>LAN: {lanIp}</span>
          </div>

          <a
            href={`http://${lanIp}:8001/console`}
            target="_blank"
            rel="noreferrer"
            className="btn-console-link"
          >
            <ExternalLink size={13} />
            <span>Dedicated C2 Console</span>
          </a>
        </div>
      </div>

      {/* Cross-Module Integration Status Bar */}
      <div className="modules-status-bar font-mono">
        <div className="module-status-chip">
          <span className="dot online"></span>
          <span className="chip-name">M1 Ingestion:</span>
          <span className="chip-val">SHA-256 Validated</span>
        </div>
        <div className="module-status-chip">
          <span className={`dot ${m2Status?.consumer_status === 'running' ? 'online' : 'standby'}`}></span>
          <span className="chip-name">M2 Unit AI:</span>
          <span className="chip-val">
            YOLOv8n {webcamInferenceMs ? `(${webcamInferenceMs}ms)` : 'Active'}
          </span>
        </div>
        <div className="module-status-chip">
          <span className={`dot ${m2Status?.nats_connected ? 'online' : 'standby'}`}></span>
          <span className="chip-name">M6 NATS Bus:</span>
          <span className="chip-val">
            {m2Status?.nats_connected ? 'hev.v1.unit.event' : 'Standalone'}
          </span>
        </div>
        <div className="module-status-chip">
          <span className="dot online"></span>
          <span className="chip-name">M2 Events:</span>
          <span className="chip-val">{m2Status?.total_unit_events_published ?? 0}</span>
        </div>
      </div>

      {/* Multi-Camera Feeds Container */}
      <div className="cameras-viewport-grid">
        {/* ===================================================================
            Tile 1: Laptop Built-in Webcam
           =================================================================== */}
        <div className={`cam-feed-card ${isWebcamActive ? 'active' : ''}`}>
          <div className="cam-card-top">
            <div className="cam-id-group">
              <Video size={14} className="text-cyan" />
              <span className="cam-label">Laptop Webcam</span>
              <span className="cam-id font-mono">laptop-webcam-01</span>
            </div>

            {/* View Mode Switcher: Raw | AI | Split */}
            <div className="cam-mode-switch">
              <button
                className={`cam-mode-btn ${feedModes['laptop-webcam-01'] === 'raw' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('laptop-webcam-01', 'raw')}
                title="Raw Camera Stream"
              >
                Raw
              </button>
              <button
                className={`cam-mode-btn ${feedModes['laptop-webcam-01'] === 'ai' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('laptop-webcam-01', 'ai')}
                title="AI YOLOv8n + ByteTrack Stream"
              >
                AI
              </button>
              <button
                className={`cam-mode-btn ${feedModes['laptop-webcam-01'] === 'split' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('laptop-webcam-01', 'split')}
                title="Side-by-Side Comparison"
              >
                Split
              </button>
            </div>

            {getCameraStatusBadge('laptop-webcam-01', isWebcamActive)}
          </div>

          <div className="cam-video-viewport">
            {feedModes['laptop-webcam-01'] === 'raw' && (
              <>
                {isWebcamActive ? (
                  <video
                    ref={(el) => {
                      if (el && mediaStreamRef.current && el.srcObject !== mediaStreamRef.current) {
                        el.srcObject = mediaStreamRef.current;
                        el.play().catch(() => {});
                      }
                    }}
                    autoPlay
                    playsInline
                    muted
                    style={{ display: 'block', width: '100%', height: '100%', objectFit: 'contain' }}
                  />
                ) : m1Sources['laptop-webcam-01']?.has_frame ? (
                  <img
                    src={`/api/module1/frame/latest/laptop-webcam-01?t=${feedTick}`}
                    alt="Laptop Webcam Raw"
                    className="live-feed-img"
                  />
                ) : (
                  <div className="cam-empty-state">
                    <Video size={32} className="text-muted" />
                    <p>Laptop webcam is idle. Click 'Start Camera' below.</p>
                  </div>
                )}
              </>
            )}

            {feedModes['laptop-webcam-01'] === 'ai' && (
              <>
                {isWebcamActive || m2Sources['laptop-webcam-01']?.has_frame || m1Sources['laptop-webcam-01']?.is_active ? (
                  <img
                    src={`/api/module2/live/frame/laptop-webcam-01?t=${feedTick}`}
                    alt="Laptop Webcam AI Tracked Feed"
                    className="live-feed-img"
                  />
                ) : (
                  <div className="cam-empty-state">
                    <Cpu size={32} className="text-cyan" />
                    <p>AI pipeline standby. Start webcam below to begin inference.</p>
                  </div>
                )}
              </>
            )}

            {feedModes['laptop-webcam-01'] === 'split' && (
              <div className="split-viewport">
                <div className="split-pane-half">
                  <span className="pane-label-badge">RAW</span>
                  {isWebcamActive ? (
                    <video
                      ref={(el) => {
                        if (el && mediaStreamRef.current && el.srcObject !== mediaStreamRef.current) {
                          el.srcObject = mediaStreamRef.current;
                          el.play().catch(() => {});
                        }
                      }}
                      autoPlay
                      playsInline
                      muted
                      style={{ display: 'block', width: '100%', height: '100%', objectFit: 'contain' }}
                    />
                  ) : m1Sources['laptop-webcam-01']?.has_frame ? (
                    <img
                      src={`/api/module1/frame/latest/laptop-webcam-01?t=${feedTick}`}
                      alt="Laptop Webcam Raw"
                      className="live-feed-img"
                    />
                  ) : (
                    <div className="cam-empty-state">
                      <Video size={20} className="text-muted" />
                    </div>
                  )}
                </div>
                <div className="split-pane-half">
                  <span className="pane-label-badge">AI OVERLAY</span>
                  {isWebcamActive || m2Sources['laptop-webcam-01']?.has_frame || m1Sources['laptop-webcam-01']?.is_active ? (
                    <img
                      src={`/api/module2/live/frame/laptop-webcam-01?t=${feedTick}`}
                      alt="Laptop Webcam AI"
                      className="live-feed-img"
                    />
                  ) : (
                    <div className="cam-empty-state">
                      <Cpu size={20} className="text-muted" />
                    </div>
                  )}
                </div>
              </div>
            )}

            {/* HUD Tags */}
            <div className="cam-hud-tags">
              <span className="tag font-mono">{webcamFps.toFixed(1)} FPS</span>
              {webcamInferenceMs && (
                <span className="tag font-mono text-emerald">
                  YOLOv8n: {webcamInferenceMs}ms ({detectedObjectsCount} tracks)
                </span>
              )}
            </div>
          </div>

          <div className="cam-card-bottom">
            <div className="cam-telemetry font-mono">
              <span>SENT: {webcamSent}</span>
              <span>
                TRACKS: {m2Sources['laptop-webcam-01']?.active_tracks_count ?? detectedObjectsCount}
              </span>
              <span>
                LATENCY: {m2Sources['laptop-webcam-01']?.avg_inference_ms ? `${m2Sources['laptop-webcam-01'].avg_inference_ms}ms` : (webcamInferenceMs ? `${webcamInferenceMs}ms` : '--')}
              </span>
            </div>
            <button
              onClick={handleToggleWebcam}
              className={`btn-cam-control ${isWebcamActive ? 'stop' : 'start'}`}
            >
              {isWebcamActive ? <Square size={13} /> : <Play size={13} />}
              <span>{isWebcamActive ? 'Stop Stream' : 'Start Camera'}</span>
            </button>
          </div>
        </div>

        {/* ===================================================================
            Tile 2: Primary Smartphone Camera (phone-cam-01)
           =================================================================== */}
        <div
          className={`cam-feed-card ${
            m1Sources['phone-cam-01']?.is_active || m1Sources['phone-cam-01']?.has_frame || m2Sources['phone-cam-01']?.status === 'connected_and_processing'
              ? 'active'
              : ''
          }`}
        >
          <div className="cam-card-top">
            <div className="cam-id-group">
              <Smartphone size={14} className="text-cyan" />
              <span className="cam-label">Smartphone 1</span>
              <span className="cam-id font-mono">phone-cam-01</span>
            </div>

            {/* View Mode Switcher: Raw | AI | Split */}
            <div className="cam-mode-switch">
              <button
                className={`cam-mode-btn ${feedModes['phone-cam-01'] === 'raw' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('phone-cam-01', 'raw')}
                title="Raw Phone Stream"
              >
                Raw
              </button>
              <button
                className={`cam-mode-btn ${feedModes['phone-cam-01'] === 'ai' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('phone-cam-01', 'ai')}
                title="AI YOLOv8n + ByteTrack Stream"
              >
                AI
              </button>
              <button
                className={`cam-mode-btn ${feedModes['phone-cam-01'] === 'split' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('phone-cam-01', 'split')}
                title="Side-by-Side Comparison"
              >
                Split
              </button>
            </div>

            {getCameraStatusBadge('phone-cam-01', m1Sources['phone-cam-01']?.is_active)}
          </div>

          <div className="cam-video-viewport">
            {feedModes['phone-cam-01'] === 'raw' && (
              <>
                {(m1Sources['phone-cam-01']?.has_frame || m1Sources['phone-cam-01']?.is_active) ? (
                  <img
                    src={`/api/module1/frame/latest/phone-cam-01?t=${feedTick}`}
                    alt="Phone 1 raw feed"
                    className="live-feed-img"
                  />
                ) : (
                  <div className="cam-empty-state">
                    <Smartphone size={32} className="text-muted" />
                    <p>Smartphone 1 is disconnected.</p>
                    <span className="empty-subtext">Click 'Pair Mobile' to connect.</span>
                  </div>
                )}
              </>
            )}

            {feedModes['phone-cam-01'] === 'ai' && (
              <>
                {m2Sources['phone-cam-01']?.has_frame || m1Sources['phone-cam-01']?.has_frame || m1Sources['phone-cam-01']?.is_active ? (
                  <img
                    src={`/api/module2/live/frame/phone-cam-01?t=${feedTick}`}
                    alt="Phone 1 AI tracked feed"
                    className="live-feed-img"
                  />
                ) : (
                  <div className="cam-empty-state">
                    <Cpu size={32} className="text-cyan" />
                    <p>Awaiting phone stream for AI processing.</p>
                  </div>
                )}
              </>
            )}

            {feedModes['phone-cam-01'] === 'split' && (
              <div className="split-viewport">
                <div className="split-pane-half">
                  <span className="pane-label-badge">RAW (M1)</span>
                  {m1Sources['phone-cam-01']?.has_frame ? (
                    <img
                      src={`/api/module1/frame/latest/phone-cam-01?t=${feedTick}`}
                      alt="Phone 1 raw"
                      className="live-feed-img"
                    />
                  ) : (
                    <div className="cam-empty-state"><Smartphone size={20} className="text-muted" /></div>
                  )}
                </div>
                <div className="split-pane-half">
                  <span className="pane-label-badge">AI TRACKED (M2)</span>
                  {m2Sources['phone-cam-01']?.has_frame || m1Sources['phone-cam-01']?.has_frame ? (
                    <img
                      src={`/api/module2/live/frame/phone-cam-01?t=${feedTick}`}
                      alt="Phone 1 AI"
                      className="live-feed-img"
                    />
                  ) : (
                    <div className="cam-empty-state"><Cpu size={20} className="text-muted" /></div>
                  )}
                </div>
              </div>
            )}

            {/* HUD Tags */}
            <div className="cam-hud-tags">
              <span className="tag font-mono">
                {m1Sources['phone-cam-01']?.fps || m2Sources['phone-cam-01']?.fps || 0} FPS
              </span>
              {m2Sources['phone-cam-01']?.avg_inference_ms ? (
                <span className="tag font-mono text-emerald">
                  AI: {m2Sources['phone-cam-01'].avg_inference_ms}ms ({m2Sources['phone-cam-01'].active_tracks_count} tracks)
                </span>
              ) : null}
            </div>
          </div>

          <div className="cam-card-bottom">
            <div className="cam-telemetry font-mono">
              <span>SEQ: #{m1Sources['phone-cam-01']?.last_sequence || 0}</span>
              <span>
                TRACKS: {m2Sources['phone-cam-01']?.active_tracks_count ?? 0}
              </span>
              <span>
                DETS: {m2Sources['phone-cam-01']?.total_detections ?? 0}
              </span>
            </div>

            <button
              onClick={() => setPairModalSource('phone-cam-01')}
              className="btn-pair-mobile"
            >
              <QrCode size={13} />
              <span>Pair Mobile</span>
            </button>
          </div>
        </div>

        {/* ===================================================================
            Tile 3: Secondary Smartphone Camera (phone-cam-02)
           =================================================================== */}
        <div
          className={`cam-feed-card ${
            m1Sources['phone-cam-02']?.is_active || m1Sources['phone-cam-02']?.has_frame || m2Sources['phone-cam-02']?.status === 'connected_and_processing'
              ? 'active'
              : ''
          }`}
        >
          <div className="cam-card-top">
            <div className="cam-id-group">
              <Smartphone size={14} className="text-cyan" />
              <span className="cam-label">Smartphone 2</span>
              <span className="cam-id font-mono">phone-cam-02</span>
            </div>

            {/* View Mode Switcher: Raw | AI | Split */}
            <div className="cam-mode-switch">
              <button
                className={`cam-mode-btn ${feedModes['phone-cam-02'] === 'raw' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('phone-cam-02', 'raw')}
                title="Raw Phone Stream"
              >
                Raw
              </button>
              <button
                className={`cam-mode-btn ${feedModes['phone-cam-02'] === 'ai' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('phone-cam-02', 'ai')}
                title="AI YOLOv8n + ByteTrack Stream"
              >
                AI
              </button>
              <button
                className={`cam-mode-btn ${feedModes['phone-cam-02'] === 'split' ? 'active' : ''}`}
                onClick={() => setCameraFeedMode('phone-cam-02', 'split')}
                title="Side-by-Side Comparison"
              >
                Split
              </button>
            </div>

            {getCameraStatusBadge('phone-cam-02', m1Sources['phone-cam-02']?.is_active)}
          </div>

          <div className="cam-video-viewport">
            {feedModes['phone-cam-02'] === 'raw' && (
              <>
                {(m1Sources['phone-cam-02']?.has_frame || m1Sources['phone-cam-02']?.is_active) ? (
                  <img
                    src={`/api/module1/frame/latest/phone-cam-02?t=${feedTick}`}
                    alt="Phone 2 raw feed"
                    className="live-feed-img"
                  />
                ) : (
                  <div className="cam-empty-state">
                    <Smartphone size={32} className="text-muted" />
                    <p>Smartphone 2 is disconnected.</p>
                    <span className="empty-subtext">Click 'Pair Mobile' to connect.</span>
                  </div>
                )}
              </>
            )}

            {feedModes['phone-cam-02'] === 'ai' && (
              <>
                {m2Sources['phone-cam-02']?.has_frame || m1Sources['phone-cam-02']?.has_frame || m1Sources['phone-cam-02']?.is_active ? (
                  <img
                    src={`/api/module2/live/frame/phone-cam-02?t=${feedTick}`}
                    alt="Phone 2 AI tracked feed"
                    className="live-feed-img"
                  />
                ) : (
                  <div className="cam-empty-state">
                    <Cpu size={32} className="text-cyan" />
                    <p>Awaiting phone stream for AI processing.</p>
                  </div>
                )}
              </>
            )}

            {feedModes['phone-cam-02'] === 'split' && (
              <div className="split-viewport">
                <div className="split-pane-half">
                  <span className="pane-label-badge">RAW (M1)</span>
                  {m1Sources['phone-cam-02']?.has_frame ? (
                    <img
                      src={`/api/module1/frame/latest/phone-cam-02?t=${feedTick}`}
                      alt="Phone 2 raw"
                      className="live-feed-img"
                    />
                  ) : (
                    <div className="cam-empty-state"><Smartphone size={20} className="text-muted" /></div>
                  )}
                </div>
                <div className="split-pane-half">
                  <span className="pane-label-badge">AI TRACKED (M2)</span>
                  {m2Sources['phone-cam-02']?.has_frame || m1Sources['phone-cam-02']?.has_frame ? (
                    <img
                      src={`/api/module2/live/frame/phone-cam-02?t=${feedTick}`}
                      alt="Phone 2 AI"
                      className="live-feed-img"
                    />
                  ) : (
                    <div className="cam-empty-state"><Cpu size={20} className="text-muted" /></div>
                  )}
                </div>
              </div>
            )}

            {/* HUD Tags */}
            <div className="cam-hud-tags">
              <span className="tag font-mono">
                {m1Sources['phone-cam-02']?.fps || m2Sources['phone-cam-02']?.fps || 0} FPS
              </span>
              {m2Sources['phone-cam-02']?.avg_inference_ms ? (
                <span className="tag font-mono text-emerald">
                  AI: {m2Sources['phone-cam-02'].avg_inference_ms}ms ({m2Sources['phone-cam-02'].active_tracks_count} tracks)
                </span>
              ) : null}
            </div>
          </div>

          <div className="cam-card-bottom">
            <div className="cam-telemetry font-mono">
              <span>SEQ: #{m1Sources['phone-cam-02']?.last_sequence || 0}</span>
              <span>
                TRACKS: {m2Sources['phone-cam-02']?.active_tracks_count ?? 0}
              </span>
              <span>
                DETS: {m2Sources['phone-cam-02']?.total_detections ?? 0}
              </span>
            </div>

            <button
              onClick={() => setPairModalSource('phone-cam-02')}
              className="btn-pair-mobile"
            >
              <QrCode size={13} />
              <span>Pair Mobile</span>
            </button>
          </div>
        </div>
      </div>

      {/* QR Code Mobile Pairing Modal */}
      {pairModalSource && (
        <SmartphonePairingModal
          sourceId={pairModalSource}
          lanIp={lanIp}
          onClose={() => setPairModalSource(null)}
          onSourceChange={(newSource) => setPairModalSource(newSource)}
          isActiveM1={m1Sources[pairModalSource]?.is_active}
          m2Status={m2Sources[pairModalSource]?.status}
          fps={m1Sources[pairModalSource]?.fps || m2Sources[pairModalSource]?.fps || 0}
          lastSequence={m1Sources[pairModalSource]?.last_sequence || 0}
        />
      )}
    </div>
  );
};
