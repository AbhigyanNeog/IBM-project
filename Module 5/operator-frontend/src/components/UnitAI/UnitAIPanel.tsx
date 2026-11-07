import React, { useState, useEffect } from 'react';
import { Cpu, Radio, Zap, ShieldCheck, Activity } from 'lucide-react';
import { M2PipelineSummary } from '../../types/operational_state';

export const UnitAIPanel: React.FC = () => {
  const [summary, setSummary] = useState<M2PipelineSummary | null>(null);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    let mounted = true;

    const fetchTelemetry = async () => {
      try {
        const res = await fetch('/api/module2/live/pipeline');
        if (res.ok) {
          const data = await res.json();
          if (mounted) {
            setSummary(data);
            setError(null);
          }
        } else {
          if (mounted) setError(`HTTP ${res.status}`);
        }
      } catch (err: any) {
        if (mounted) setError(err.message || 'Offline');
      } finally {
        if (mounted) setLoading(false);
      }
    };

    fetchTelemetry();
    const interval = setInterval(fetchTelemetry, 2000);

    return () => {
      mounted = false;
      clearInterval(interval);
    };
  }, []);

  const formatTimestamp = (iso?: string | null): string => {
    if (!iso) return '—';
    try {
      const d = new Date(iso);
      return (
        d.toLocaleTimeString([], { hour12: false, hour: '2-digit', minute: '2-digit', second: '2-digit' }) +
        ' UTC'
      );
    } catch {
      return iso;
    }
  };

  const input = summary?.input;
  const proc = summary?.processing;
  const out = summary?.output;

  // Camera sources
  const sourcesMap = input?.sources || {};
  const sourceKeys = Object.keys(sourcesMap);
  const activeSourcesCount = sourceKeys.filter(
    (k) => sourcesMap[k].status === 'connected_and_processing' || sourcesMap[k].total_frames > 0
  ).length;

  const isInputConnected = (input?.total_frames_received ?? 0) > 0 || activeSourcesCount > 0;
  const yoloStatus = proc?.yolo_status || (summary ? 'Active' : 'Idle');
  const isNatsConnected = out?.nats_connected ?? false;

  if (loading && !summary) {
    return (
      <div className="m2-compact-loading">
        <Activity size={16} className="animate-spin text-cyan" />
        <span>Loading Module 2 Telemetry...</span>
      </div>
    );
  }

  return (
    <div className="m2-compact-panel">
      {/* Header */}
      <div className="m2-compact-header">
        <div className="m2-compact-title">
          <Cpu size={14} className="text-cyan" />
          <h4>MODULE 2 — UNIT AI</h4>
        </div>
        <div className="m2-compact-badges">
          <span className={`m2-status-dot ${summary ? 'status-online' : 'status-offline'}`} />
          <span className="m2-compact-status font-mono">
            {summary ? 'LIVE' : 'OFFLINE'}
          </span>
          {summary?.uptime_seconds ? (
            <span className="m2-compact-uptime font-mono">
              up: {Math.floor(summary.uptime_seconds / 60)}m
            </span>
          ) : null}
        </div>
      </div>

      {error && (
        <div className="m2-compact-error font-mono">
          <span>Telemetry Error: {error}</span>
        </div>
      )}

      <div className="m2-compact-body">
        {/* ===================================================================
            SECTION 1: Input from Module 1
            =================================================================== */}
        <section className="m2-compact-section">
          <div className="m2-section-heading">
            <Radio size={13} className="text-cyan" />
            <span>1. Input from Module 1</span>
          </div>

          <div className="m2-kpi-grid">
            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Connected Sources</span>
              <span className="m2-kpi-value font-mono text-cyan">
                {sourceKeys.length > 0 ? `${sourceKeys.length} Configured` : '0 Sources'}
              </span>
              <span className="m2-kpi-sub font-mono">
                {activeSourcesCount} active / streaming
              </span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Total Frames Received</span>
              <span className="m2-kpi-value font-mono">
                {input?.total_frames_received ?? 0}
              </span>
              <span className="m2-kpi-sub">SourceFrame events</span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Current Input FPS</span>
              <span className="m2-kpi-value font-mono text-emerald">
                {input?.incoming_fps !== undefined ? `${input.incoming_fps.toFixed(1)} FPS` : '0.0 FPS'}
              </span>
              <span className="m2-kpi-sub">Ingestion rate</span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Source Status</span>
              <div className="m2-status-val">
                <span
                  className={`m2-dot ${
                    isInputConnected ? 'dot-green' : 'dot-gray'
                  }`}
                />
                <span className="m2-kpi-value font-mono">
                  {isInputConnected ? 'Connected' : 'Standby'}
                </span>
              </div>
              <span className="m2-kpi-sub font-mono">
                {input?.dropped_frames ? `${input.dropped_frames} dropped` : '0 drops'}
              </span>
            </div>
          </div>

          {/* Compact Camera Sources List */}
          {sourceKeys.length > 0 && (
            <div className="m2-source-chips">
              {sourceKeys.map((k) => {
                const s = sourcesMap[k];
                const active = s.total_frames > 0;
                return (
                  <div key={k} className={`m2-source-chip ${active ? 'chip-active' : 'chip-idle'}`}>
                    <span className={`chip-dot ${active ? 'dot-green' : 'dot-gray'}`} />
                    <span className="chip-name font-mono">{k}</span>
                    <span className="chip-frames font-mono">
                      {s.total_frames > 0 ? `${s.total_frames}f` : 'idle'}
                    </span>
                  </div>
                );
              })}
            </div>
          )}
        </section>

        {/* ===================================================================
            SECTION 2: Module 2 — AI Processing
            =================================================================== */}
        <section className="m2-compact-section">
          <div className="m2-section-heading">
            <Zap size={13} className="text-amber" />
            <span>2. Module 2 — AI Processing</span>
          </div>

          <div className="m2-kpi-grid">
            <div className="m2-kpi-card">
              <span className="m2-kpi-label">YOLOv8n Status</span>
              <div className="m2-status-val">
                <span
                  className={`m2-dot ${
                    yoloStatus.toLowerCase() === 'active'
                      ? 'dot-green'
                      : yoloStatus.toLowerCase() === 'error'
                      ? 'dot-red'
                      : 'dot-amber'
                  }`}
                />
                <span className="m2-kpi-value font-mono">{yoloStatus}</span>
              </div>
              <span className="m2-kpi-sub font-mono">
                {proc?.model_name || 'yolov8n.pt'} (cpu)
              </span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Frames Processed</span>
              <span className="m2-kpi-value font-mono text-emerald">
                {input?.total_frames_processed ?? 0}
              </span>
              <span className="m2-kpi-sub">Inference complete</span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Total Detections</span>
              <span className="m2-kpi-value font-mono text-cyan">
                {proc?.total_detections ?? 0}
              </span>
              <span className="m2-kpi-sub font-mono">
                gate: {proc?.confidence_threshold ?? 0.35}
              </span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Active ByteTrack IDs</span>
              <span className="m2-kpi-value font-mono text-emerald">
                {proc?.active_tracks_count ?? 0}
              </span>
              <span className="m2-kpi-sub font-mono">
                {proc?.unique_tracks_count ?? 0} total unique
              </span>
            </div>

            <div className="m2-kpi-card col-span-2">
              <span className="m2-kpi-label">Current Inference Latency</span>
              <div className="m2-latency-row">
                <span className="m2-kpi-value font-mono text-amber">
                  {proc?.current_latency_ms !== undefined ? `${proc.current_latency_ms.toFixed(1)} ms` : '0.0 ms'}
                </span>
                <span className="m2-kpi-sub font-mono">
                  avg: {proc?.avg_latency_ms !== undefined ? `${proc.avg_latency_ms.toFixed(1)}ms` : '0.0ms'} • p95: {proc?.p95_latency_ms !== undefined ? `${proc.p95_latency_ms.toFixed(1)}ms` : '0.0ms'}
                </span>
              </div>
            </div>
          </div>
        </section>

        {/* ===================================================================
            SECTION 3: Output to Module 3
            =================================================================== */}
        <section className="m2-compact-section">
          <div className="m2-section-heading">
            <ShieldCheck size={13} className="text-emerald" />
            <span>3. Output to Module 3</span>
          </div>

          <div className="m2-kpi-grid">
            <div className="m2-kpi-card">
              <span className="m2-kpi-label">UnitEvents Generated</span>
              <span className="m2-kpi-value font-mono">
                {out?.total_unit_events_generated ?? 0}
              </span>
              <span className="m2-kpi-sub font-mono">
                {out?.publication_rate_eps !== undefined ? `${out.publication_rate_eps.toFixed(1)} EPS` : '0.0 EPS'}
              </span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Successfully Published</span>
              <span className="m2-kpi-value font-mono text-emerald">
                {out?.total_unit_events_published ?? 0}
              </span>
              <span className="m2-kpi-sub font-mono">
                {out?.publish_failures ? `${out.publish_failures} failed` : '0 errors'}
              </span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">Last Event Timestamp</span>
              <span className="m2-kpi-value font-mono text-xs text-muted">
                {formatTimestamp(out?.last_published_iso)}
              </span>
              <span className="m2-kpi-sub font-mono">
                {out?.subject || 'hev.v1.unit.event'}
              </span>
            </div>

            <div className="m2-kpi-card">
              <span className="m2-kpi-label">NATS Connection</span>
              <div className="m2-status-val">
                <span
                  className={`m2-dot ${
                    isNatsConnected ? 'dot-green' : 'dot-red'
                  }`}
                />
                <span className="m2-kpi-value font-mono">
                  {isNatsConnected ? 'Connected' : 'Disconnected'}
                </span>
              </div>
              <span className="m2-kpi-sub font-mono">
                JetStream Bus
              </span>
            </div>
          </div>
        </section>
      </div>
    </div>
  );
};
