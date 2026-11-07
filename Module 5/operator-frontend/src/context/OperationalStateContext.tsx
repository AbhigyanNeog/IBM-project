/**
 * Operational State Context for Module 5.
 *
 * Implements server-synchronized version tracking, ordered delta application,
 * gap detection with snapshot recovery, and WebSocket session management.
 */

import React, { createContext, useContext, useEffect, useRef, useState, useCallback } from 'react';
import {
  EntityRecord,
  OperationalAlert,
  OperationalRecommendation,
  StateDelta,
  StateSnapshot,
  SyncStatus,
  GlobeNavigationTarget,
  InspectionResult,
} from '../types/operational_state';

export type DecisionSubmissionState =
  | 'idle'
  | 'submitting'
  | 'awaiting_confirmation'
  | 'confirmed_approved'
  | 'confirmed_rejected'
  | 'failed';

export interface DecisionRecord {
  recommendationId: string;
  decisionId: string;
  decision: 'APPROVED' | 'REJECTED';
  state: DecisionSubmissionState;
  reason: string;
  submittedAt?: string;
  confirmedAt?: string;
  errorMessage?: string;
}

export interface OperatorProfile {
  operatorId: string;
  role: string;
  isDevelopmentProfile: boolean;
}

const DEV_DEFAULT_OPERATOR: OperatorProfile = {
  operatorId: 'OP-LOCAL-DEV',
  role: 'AUTHORIZED_OPERATOR',
  isDevelopmentProfile: true,
};

interface OperationalStateContextValue {
  streamVersion: number;
  syncStatus: SyncStatus;
  entities: Record<string, EntityRecord>;
  alerts: Record<string, OperationalAlert>;
  recommendations: Record<string, OperationalRecommendation>;
  deltaLog: StateDelta[];
  selectedEntityId: string | null;
  setSelectedEntityId: (id: string | null) => void;
  selectedAlertId: string | null;
  setSelectedAlertId: (id: string | null) => void;
  selectedRecommendationId: string | null;
  setSelectedRecommendationId: (id: string | null) => void;
  clearSelection: () => void;
  operationalMode: 'offline' | 'cloud';
  setOperationalMode: (mode: 'offline' | 'cloud') => void;
  resyncSnapshot: () => Promise<void>;
  triggerPoll: () => Promise<void>;
  isPolling: boolean;
  operatorProfile: OperatorProfile;
  setOperatorProfile: (profile: OperatorProfile) => void;
  decisionRecords: Record<string, DecisionRecord>;
  submitDecision: (
    recommendationId: string,
    decision: 'APPROVED' | 'REJECTED',
    reason: string
  ) => Promise<{ success: boolean; error?: string }>;
  sseConnected: boolean;
  globeNavigationTarget: GlobeNavigationTarget | null;
  setGlobeNavigationTarget: (target: GlobeNavigationTarget | null) => void;
  lastInspectionResult: InspectionResult | null;
  clearInspectionResult: () => void;
  inspectRecommendation: (recId: string) => InspectionResult;
  showHistoricalAlerts: boolean;
  setShowHistoricalAlerts: (show: boolean) => void;
}

const OperationalStateContext = createContext<OperationalStateContextValue | undefined>(undefined);

export const OperationalStateProvider: React.FC<{ children: React.ReactNode }> = ({ children }) => {
  const [streamVersion, setStreamVersion] = useState<number>(0);
  const [syncStatus, setSyncStatus] = useState<SyncStatus>('CONNECTING');
  const [entities, setEntities] = useState<Record<string, EntityRecord>>({});
  const [alerts, setAlerts] = useState<Record<string, OperationalAlert>>({});
  const [recommendations, setRecommendations] = useState<Record<string, OperationalRecommendation>>({});
  const [deltaLog, setDeltaLog] = useState<StateDelta[]>([]);
  const [selectedEntityId, setSelectedEntityIdState] = useState<string | null>(null);
  const [selectedAlertId, setSelectedAlertIdState] = useState<string | null>(null);
  const [selectedRecommendationId, setSelectedRecommendationIdState] = useState<string | null>(null);
  const [operationalMode, setOperationalMode] = useState<'offline' | 'cloud'>('offline');
  const [isPolling, setIsPolling] = useState<boolean>(false);

  // Phase 2D.2 Approval workflow state
  const [operatorProfile, setOperatorProfile] = useState<OperatorProfile>(DEV_DEFAULT_OPERATOR);
  const [decisionRecords, setDecisionRecords] = useState<Record<string, DecisionRecord>>({});
  const [sseConnected, setSseConnected] = useState<boolean>(false);

  // Phase 5 Globe navigation and inspection state
  const [globeNavigationTarget, setGlobeNavigationTarget] = useState<GlobeNavigationTarget | null>(null);
  const [lastInspectionResult, setLastInspectionResult] = useState<InspectionResult | null>(null);
  const [showHistoricalAlerts, setShowHistoricalAlerts] = useState<boolean>(false);

  const clearInspectionResult = useCallback(() => {
    setLastInspectionResult(null);
  }, []);

  const inspectRecommendation = useCallback(
    (recId: string): InspectionResult => {
      const rec = recommendations[recId];
      if (!rec) {
        const failure: InspectionResult = {
          recommendationId: recId,
          spatialType: 'UNAVAILABLE',
          message: `Recommendation '${recId}' not found in active cache.`,
        };
        setLastInspectionResult(failure);
        return failure;
      }

      // 1. Select the recommendation
      setSelectedRecommendationIdState(recId);

      // 2. Resolve associated alert
      const alertId = rec.alert_ids && rec.alert_ids.length > 0 ? rec.alert_ids[0] : undefined;
      const alert = alertId ? alerts[alertId] : undefined;
      if (alertId) {
        setSelectedAlertIdState(alertId);
      }

      // 3. Resolve associated entity
      let targetEntityId: string | undefined = undefined;
      if (alertId) {
        const candidateThreatId = `threat-${alertId}`;
        if (entities[candidateThreatId]) {
          targetEntityId = candidateThreatId;
        } else {
          const found = Object.values(entities).find(
            (e) =>
              e.entity_id === candidateThreatId ||
              (e.attributes && (e.attributes.derived_from_alert === alertId || e.attributes.event_id === alertId))
          );
          if (found) {
            targetEntityId = found.entity_id;
          } else if (alert?.supporting_entity_ids && alert.supporting_entity_ids.length > 0) {
            targetEntityId = alert.supporting_entity_ids[0];
          }
        }
      }

      if (targetEntityId) {
        setSelectedEntityIdState(targetEntityId);
      }

      // 4. Resolve spatial coordinates from alert or entity
      const targetEntity = targetEntityId ? entities[targetEntityId] : undefined;
      const spatialEst = alert?.spatial_estimate;
      const entityCoords = targetEntity?.coordinates;

      const lat = spatialEst?.lat ?? entityCoords?.lat;
      const lon = spatialEst?.lon ?? entityCoords?.lon;
      const alt = spatialEst?.alt ?? entityCoords?.alt;
      const x = spatialEst?.x ?? entityCoords?.x;
      const y = spatialEst?.y ?? entityCoords?.y;

      // Check if truly GEOGRAPHIC (valid WGS84, reject normalized [0, 1] tabletop frame coords)
      const isTabletopNormalized =
        lat !== undefined && lon !== undefined && Math.abs(lat) <= 1.0 && Math.abs(lon) <= 1.0;
      const isGeographic =
        lat !== undefined && lon !== undefined && !isNaN(lat) && !isNaN(lon) && !isTabletopNormalized;

      if (isGeographic && lat !== undefined && lon !== undefined) {
        const navTarget: GlobeNavigationTarget = {
          lat,
          lon,
          alt: alt ?? 20.0,
          targetId: targetEntityId || alertId || recId,
          label: rec.proposed_task || 'Bangalore Threat',
          timestamp: Date.now(),
        };
        setGlobeNavigationTarget(navTarget);
        const successResult: InspectionResult = {
          recommendationId: recId,
          alertId,
          entityId: targetEntityId,
          spatialType: 'GEOGRAPHIC',
          message: `Geographic target located [${lat.toFixed(4)}° N, ${lon.toFixed(4)}° E] — Navigating Cesium camera.`,
          target: navTarget,
        };
        setLastInspectionResult(successResult);
        return successResult;
      }

      // Check if IMAGE_SPACE
      if (x !== undefined && y !== undefined && !isNaN(x) && !isNaN(y)) {
        setGlobeNavigationTarget(null);
        const imgResult: InspectionResult = {
          recommendationId: recId,
          alertId,
          entityId: targetEntityId,
          spatialType: 'IMAGE_SPACE',
          message: `Image-space location only [x: ${x.toFixed(2)}, y: ${y.toFixed(2)}] — geographic location unavailable. Globe flight disabled.`,
        };
        setLastInspectionResult(imgResult);
        return imgResult;
      }

      // Location unavailable
      setGlobeNavigationTarget(null);
      const unavailResult: InspectionResult = {
        recommendationId: recId,
        alertId,
        entityId: targetEntityId,
        spatialType: 'UNAVAILABLE',
        message: 'Geographic location unavailable for this event. Globe flight disabled.',
      };
      setLastInspectionResult(unavailResult);
      return unavailResult;
    },
    [recommendations, alerts, entities]
  );

  const setSelectedRecommendationId = useCallback(
    (id: string | null) => {
      if (id) {
        inspectRecommendation(id);
      } else {
        setSelectedRecommendationIdState(null);
        setGlobeNavigationTarget(null);
      }
    },
    [inspectRecommendation]
  );

  const setSelectedAlertId = useCallback(
    (id: string | null) => {
      setSelectedAlertIdState(id);
      if (id) {
        const candidateThreatId = `threat-${id}`;
        if (entities[candidateThreatId]) {
          setSelectedEntityIdState(candidateThreatId);
          const entity = entities[candidateThreatId];
          if (
            entity.coordinates?.lat != null &&
            entity.coordinates?.lon != null &&
            !(Math.abs(entity.coordinates.lat) <= 1.0 && Math.abs(entity.coordinates.lon) <= 1.0)
          ) {
            setGlobeNavigationTarget({
              lat: entity.coordinates.lat,
              lon: entity.coordinates.lon,
              alt: entity.coordinates.alt || 20.0,
              targetId: candidateThreatId,
              label: entity.entity_type,
              timestamp: Date.now(),
            });
          }
        }
        const matchedRec = Object.values(recommendations).find((r) => r.alert_ids?.includes(id));
        if (matchedRec) {
          setSelectedRecommendationIdState(matchedRec.recommendation_id);
        }
      }
    },
    [entities, recommendations]
  );

  const setSelectedEntityId = useCallback(
    (id: string | null) => {
      setSelectedEntityIdState(id);
      if (id) {
        let matchedAlertId: string | undefined = undefined;
        if (id.startsWith('threat-')) {
          matchedAlertId = id.replace('threat-', '');
        } else {
          const ent = entities[id];
          matchedAlertId = (ent?.attributes?.derived_from_alert as string) || (ent?.attributes?.event_id as string);
        }
        if (matchedAlertId && alerts[matchedAlertId]) {
          setSelectedAlertIdState(matchedAlertId);
          const matchedRec = Object.values(recommendations).find((r) => r.alert_ids?.includes(matchedAlertId!));
          if (matchedRec) {
            setSelectedRecommendationIdState(matchedRec.recommendation_id);
          }
        }
        const ent = entities[id];
        if (
          ent?.coordinates?.lat != null &&
          ent?.coordinates?.lon != null &&
          !(Math.abs(ent.coordinates.lat) <= 1.0 && Math.abs(ent.coordinates.lon) <= 1.0)
        ) {
          setGlobeNavigationTarget({
            lat: ent.coordinates.lat,
            lon: ent.coordinates.lon,
            alt: ent.coordinates.alt || 20.0,
            targetId: id,
            label: ent.entity_type,
            timestamp: Date.now(),
          });
        }
      }
    },
    [entities, alerts, recommendations]
  );

  const clearSelection = useCallback(() => {
    setSelectedEntityIdState(null);
    setSelectedAlertIdState(null);
    setSelectedRecommendationIdState(null);
    setGlobeNavigationTarget(null);
    setLastInspectionResult(null);
  }, []);

  const wsRef = useRef<WebSocket | null>(null);
  const versionRef = useRef<number>(0);
  versionRef.current = streamVersion;

  // Snapshot recovery and multi-module state hydration
  const resyncSnapshot = useCallback(async () => {
    try {
      setSyncStatus('RESYNCING');
      const res = await fetch('/api/v1/state/snapshot');
      if (!res.ok) {
        throw new Error(`Snapshot request failed with status: ${res.status}`);
      }
      const snapshot: StateSnapshot = await res.json();
      setStreamVersion(snapshot.stream_version);
      versionRef.current = snapshot.stream_version;
      
      const loadedEntities = { ...(snapshot.entities || {}) };
      const loadedAlerts = { ...(snapshot.alerts || {}) };
      const loadedRecs = { ...(snapshot.recommendations || {}) };

      // Hydrate recommendations and alerts directly from Module 6 Gateway cache
      try {
        const [gwRecsRes, gwAlertsRes] = await Promise.allSettled([
          fetch('/api/gateway/recommendations'),
          fetch('/api/gateway/alerts'),
        ]);

        if (gwRecsRes.status === 'fulfilled' && gwRecsRes.value.ok) {
          const recData = await gwRecsRes.value.json();
          const recList: any[] = recData.recommendations || (Array.isArray(recData) ? recData : []);
          for (const item of recList) {
            const p = item.payload || item;
            if (p && p.recommendation_id) {
              loadedRecs[p.recommendation_id] = {
                recommendation_id: p.recommendation_id,
                alert_ids: p.supporting_alert_ids || p.alert_ids || [],
                proposed_task: p.proposed_task || p.action || p.task || 'Observe Area',
                rationale: p.rationale || p.explanation || p.reason || '',
                evidence_hash: p.evidence_hash || '',
                policy_version: p.policy_version || '1.0.0',
                status: p.status || 'Pending Review',
                valid_until: p.valid_until || '',
                created_at: p.created_at || new Date().toISOString(),
                attributes: p.attributes || p,
              };
            }
          }
        }

        if (gwAlertsRes.status === 'fulfilled' && gwAlertsRes.value.ok) {
          const alertData = await gwAlertsRes.value.json();
          const alertList: any[] = alertData.alerts || (Array.isArray(alertData) ? alertData : []);
          for (const item of alertList) {
            const p = item.payload || item;
            if (p && p.alert_id) {
              const rawRisk = typeof p.risk_level === 'object' ? p.risk_level.value : String(p.risk_level || 'LOW').replace('RiskLevel.', '');
              loadedAlerts[p.alert_id] = {
                alert_id: p.alert_id,
                risk_level: rawRisk,
                confidence: Number(p.confidence ?? 0.8),
                explanation: p.explanation || `${p.primary_class || 'Object'} detected`,
                supporting_entity_ids: p.supporting_entity_ids || p.supporting_event_ids || [],
                missing_evidence: p.missing_evidence || [],
                valid_until: p.valid_until || '',
                created_at: p.created_at || new Date().toISOString(),
                evidence_hash: p.evidence_hash || '',
                spatial_estimate: p.spatial_estimate || undefined,
                attributes: p.attributes || p,
              };
            }
          }
        }
      } catch (gwErr) {
        console.warn('Gateway hydration note:', gwErr);
      }

      // Ensure any geographic alerts have corresponding threat entities in loadedEntities
      for (const alert of Object.values(loadedAlerts)) {
        if (alert.spatial_estimate?.lat != null && alert.spatial_estimate?.lon != null) {
          const lat = alert.spatial_estimate.lat;
          const lon = alert.spatial_estimate.lon;
          if (!isNaN(lat) && !isNaN(lon) && !(Math.abs(lat) <= 1.0 && Math.abs(lon) <= 1.0)) {
            const threatId = `threat-${alert.alert_id}`;
            const isExp = alert.valid_until ? new Date(alert.valid_until).getTime() < Date.now() : false;
            loadedEntities[threatId] = {
              entity_id: threatId,
              entity_type: (alert.attributes?.primary_class as string) || (alert.explanation.toLowerCase().includes('truck') ? 'truck' : 'van'),
              source_id: 'Module 3 Domain Fusion',
              confidence: alert.confidence,
              status: isExp ? 'INACTIVE' : 'ACTIVE',
              last_observed_at: alert.created_at || new Date().toISOString(),
              coordinates: {
                lat: lat,
                lon: lon,
                alt: alert.spatial_estimate.alt || 20.0,
              },
              attributes: {
                source_module: 'Module 3',
                derived_from_alert: alert.alert_id,
                risk_level: alert.risk_level,
                risk_score: (alert.attributes?.risk_score as number) ?? (alert.risk_level === 'CRITICAL' ? 0.94 : alert.risk_level === 'HIGH' ? 0.88 : 0.5),
                zone: alert.spatial_estimate.zone || 'OSM Zone',
                geodetic_crs: alert.spatial_estimate.geodetic_crs || 'EPSG:4326',
                valid_until: alert.valid_until,
                explanation: alert.explanation,
                ...alert.attributes,
              },
              evidence_hashes: alert.evidence_hash ? [alert.evidence_hash] : [],
            };
          }
        }
      }

      setEntities(loadedEntities);
      setAlerts(loadedAlerts);
      setRecommendations(loadedRecs);
      setSyncStatus('SYNCHRONIZED');

      // Inform server via ACK that we have adopted the snapshot version
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'ACK', version: snapshot.stream_version }));
      }
    } catch (err) {
      console.warn('Snapshot resynchronization failed:', err);
      // Fallback: If snapshot endpoint failed, still try to fetch directly from Gateway
      try {
        const gwRecsRes = await fetch('/api/gateway/recommendations');
        if (gwRecsRes.ok) {
          const recData = await gwRecsRes.json();
          const recList: any[] = recData.recommendations || [];
          const recs: Record<string, OperationalRecommendation> = {};
          for (const item of recList) {
            const p = item.payload || item;
            if (p && p.recommendation_id) {
              recs[p.recommendation_id] = {
                recommendation_id: p.recommendation_id,
                alert_ids: p.supporting_alert_ids || p.alert_ids || [],
                proposed_task: p.proposed_task || p.action || p.task || 'Observe Area',
                rationale: p.rationale || p.explanation || p.reason || '',
                evidence_hash: p.evidence_hash || '',
                policy_version: p.policy_version || '1.0.0',
                status: p.status || 'Pending Review',
                valid_until: p.valid_until || '',
                created_at: p.created_at || new Date().toISOString(),
              };
            }
          }
          setRecommendations(recs);
          setSyncStatus('SYNCHRONIZED');
          return;
        }
      } catch {}
      setSyncStatus('DISCONNECTED');
    }
  }, []);

  // Upstream integration poll trigger
  const triggerPoll = useCallback(async () => {
    try {
      setIsPolling(true);
      const res = await fetch('/api/v1/integrations/poll', {
        method: 'POST',
      });
      if (res.ok) {
        await resyncSnapshot();
      }
    } catch (err) {
      console.warn('Upstream poll failed:', err);
    } finally {
      setIsPolling(false);
    }
  }, [resyncSnapshot]);

  // WebSocket lifecycle management
  useEffect(() => {
    let isMounted = true;
    let reconnectTimeout: ReturnType<typeof setTimeout>;

    const connectWebSocket = () => {
      if (!isMounted) return;
      setSyncStatus('CONNECTING');

      const protocol = window.location.protocol === 'https:' ? 'wss:' : 'ws:';
      const url = `${protocol}//${window.location.host}/ws/updates?client_version=${versionRef.current}`;
      const ws = new WebSocket(url);
      wsRef.current = ws;

      ws.onopen = () => {
        if (!isMounted) return;
        setSyncStatus('SYNCHRONIZED');
      };

      ws.onmessage = (event) => {
        if (!isMounted) return;
        try {
          const msg = JSON.parse(event.data);
          if (msg.type === 'SNAPSHOT_REQUIRED') {
            resyncSnapshot();
          } else if (msg.type === 'ORDERED_DELTA') {
            const delta: StateDelta = msg.delta;
            // Verify sequence integrity: delta.from_version must equal client's current version
            if (delta.from_version === versionRef.current) {
              applyDelta(delta);
              setStreamVersion(delta.to_version);
              versionRef.current = delta.to_version;
              // Acknowledge to server
              ws.send(JSON.stringify({ type: 'ACK', version: delta.to_version }));
            } else {
              // Version gap detected on client side! Force snapshot recovery
              console.warn(`Version gap detected: current ${versionRef.current}, delta requires ${delta.from_version}. Triggering snapshot recovery.`);
              resyncSnapshot();
            }
          }
        } catch (err) {
          console.error('Failed to parse incoming WebSocket message:', err);
        }
      };

      ws.onclose = () => {
        if (!isMounted) return;
        setSyncStatus('DISCONNECTED');
        reconnectTimeout = setTimeout(connectWebSocket, 3000);
      };

      ws.onerror = () => {
        ws.close();
      };
    };

    const applyDelta = (delta: StateDelta) => {
      setDeltaLog((prev) => [delta, ...prev.slice(0, 99)]);

      if (delta.entity_type === 'entity') {
        setEntities((prev) => {
          const next = { ...prev };
          if (delta.operation === 'UPSERT') {
            next[delta.entity_id] = delta.payload as unknown as EntityRecord;
          } else if (delta.operation === 'DELETE') {
            delete next[delta.entity_id];
          }
          return next;
        });
      } else if (delta.entity_type === 'alert') {
        setAlerts((prev) => {
          const next = { ...prev };
          if (delta.operation === 'UPSERT') {
            next[delta.entity_id] = delta.payload as unknown as OperationalAlert;
          } else if (delta.operation === 'DELETE') {
            delete next[delta.entity_id];
          }
          return next;
        });
      } else if (delta.entity_type === 'recommendation') {
        setRecommendations((prev) => {
          const next = { ...prev };
          if (delta.operation === 'UPSERT') {
            next[delta.entity_id] = delta.payload as unknown as OperationalRecommendation;
          } else if (delta.operation === 'DELETE') {
            delete next[delta.entity_id];
          }
          return next;
        });
      }
    };

    // Initial snapshot hydration followed by WS connection
    resyncSnapshot().then(() => {
      connectWebSocket();
    });

    return () => {
      isMounted = false;
      clearTimeout(reconnectTimeout);
      if (wsRef.current) {
        wsRef.current.close();
      }
    };
  }, [resyncSnapshot]);

  // Phase 2D.2: Server-Sent Events (SSE) integration for Module 6 Gateway live operational stream
  useEffect(() => {
    let isMounted = true;
    let sse: EventSource | null = null;
    let reconnectTimer: ReturnType<typeof setTimeout>;

    const connectSSE = () => {
      if (!isMounted) return;
      try {
        sse = new EventSource('/api/gateway/stream');

        sse.onopen = () => {
          if (!isMounted) return;
          setSseConnected(true);
        };

        const handleGatewayEnvelope = (dataStr: string, explicitType?: string) => {
          if (!isMounted) return;
          try {
            const envelope = JSON.parse(dataStr);
            if (!envelope) return;

            const msgType = envelope.message_type || explicitType;
            const payload = envelope.payload || envelope;

            if (msgType === 'DecisionStatus') {
              if (!payload || !payload.recommendation_id) return;
              const recId = String(payload.recommendation_id);
              const statusValue = String(payload.status || '');
              const isApproved = statusValue.toLowerCase() === 'approved';
              const isRejected = statusValue.toLowerCase() === 'rejected';

              if (!isApproved && !isRejected) return;
              const finalStatus = isApproved ? 'Approved' : 'Rejected';

              setRecommendations((prev) => {
                const existing = prev[recId];
                if (!existing) return prev;
                return {
                  ...prev,
                  [recId]: {
                    ...existing,
                    status: finalStatus,
                  },
                };
              });

              setDecisionRecords((prev) => {
                const prevRec = prev[recId];
                return {
                  ...prev,
                  [recId]: {
                    recommendationId: recId,
                    decisionId: payload.decision_id || prevRec?.decisionId || '',
                    decision: isApproved ? 'APPROVED' : 'REJECTED',
                    state: isApproved ? 'confirmed_approved' : 'confirmed_rejected',
                    reason: payload.reason || prevRec?.reason || '',
                    submittedAt: prevRec?.submittedAt,
                    confirmedAt: payload.committed_at || new Date().toISOString(),
                  },
                };
              });
            } else if (msgType === 'Recommendation') {
              if (payload && payload.recommendation_id) {
                setRecommendations((prev) => ({
                  ...prev,
                  [payload.recommendation_id]: {
                    recommendation_id: payload.recommendation_id,
                    alert_ids: payload.supporting_alert_ids || payload.alert_ids || [],
                    proposed_task: payload.proposed_task || payload.action || payload.task || 'Observe Area',
                    rationale: payload.rationale || payload.explanation || payload.reason || '',
                    evidence_hash: payload.evidence_hash || '',
                    policy_version: payload.policy_version || '1.0.0',
                    status: payload.status || 'Pending Review',
                    valid_until: payload.valid_until || '',
                    created_at: payload.created_at || new Date().toISOString(),
                    attributes: payload.attributes || payload,
                  },
                }));
              }
            } else if (msgType === 'DomainAlert') {
              if (payload && payload.alert_id) {
                const rawRisk = typeof payload.risk_level === 'object' ? payload.risk_level.value : String(payload.risk_level || 'LOW').replace('RiskLevel.', '');
                const alertObj: OperationalAlert = {
                  alert_id: payload.alert_id,
                  risk_level: rawRisk,
                  confidence: Number(payload.confidence ?? 0.8),
                  explanation: payload.explanation || `${payload.primary_class || 'Object'} detected`,
                  supporting_entity_ids: payload.supporting_entity_ids || payload.supporting_event_ids || [],
                  missing_evidence: payload.missing_evidence || [],
                  valid_until: payload.valid_until || '',
                  created_at: payload.created_at || new Date().toISOString(),
                  evidence_hash: payload.evidence_hash || '',
                  spatial_estimate: payload.spatial_estimate || undefined,
                  attributes: payload.attributes || payload,
                };

                setAlerts((prev) => ({
                  ...prev,
                  [payload.alert_id]: alertObj,
                }));

                // Immediately hydrate spatial threat entity into active entities for real-time 3D globe visualization
                const sp = payload.spatial_estimate;
                if (sp && sp.lat != null && sp.lon != null) {
                  const lat = Number(sp.lat);
                  const lon = Number(sp.lon);
                  if (!isNaN(lat) && !isNaN(lon) && !(Math.abs(lat) <= 1.0 && Math.abs(lon) <= 1.0)) {
                    const threatId = `threat-${payload.alert_id}`;
                    const isExp = payload.valid_until ? new Date(payload.valid_until).getTime() < Date.now() : false;
                    setEntities((prev) => ({
                      ...prev,
                      [threatId]: {
                        entity_id: threatId,
                        entity_type: String(payload.primary_class || payload.class || 'threat'),
                        source_id: 'Module 3 Domain Fusion',
                        confidence: Number(payload.confidence ?? 0.85),
                        status: isExp ? 'INACTIVE' : 'ACTIVE',
                        last_observed_at: payload.created_at || new Date().toISOString(),
                        coordinates: {
                          lat,
                          lon,
                          alt: Number(sp.alt ?? 20.0),
                        },
                        attributes: {
                          source_module: 'Module 3',
                          derived_from_alert: payload.alert_id,
                          risk_level: rawRisk,
                          risk_score: Number(payload.risk_score ?? (rawRisk === 'CRITICAL' ? 0.94 : rawRisk === 'HIGH' ? 0.88 : 0.5)),
                          zone: sp.zone || 'OSM Zone',
                          geodetic_crs: sp.geodetic_crs || 'EPSG:4326',
                          valid_until: payload.valid_until || '',
                          created_at: payload.created_at || new Date().toISOString(),
                          explanation: alertObj.explanation,
                          ...payload.attributes,
                        },
                        evidence_hashes: payload.evidence_hash ? [payload.evidence_hash] : [],
                      },
                    }));
                  }
                }
              }
            } else if (msgType === 'UnitEvent') {
              const entId = payload.track_id || payload.event_id;
              if (entId) {
                setEntities((prev) => ({
                  ...prev,
                  [entId]: {
                    entity_id: entId,
                    entity_type: payload.class || 'tracked_object',
                    source_id: payload.source_id,
                    confidence: Number(payload.confidence ?? 1.0),
                    status: 'ACTIVE',
                    last_observed_at: payload.timestamp || new Date().toISOString(),
                    attributes: {
                      bbox: payload.bbox,
                      velocity: payload.velocity,
                      parent_frame_id: payload.parent_frame_id,
                      detection_zone: payload.detection_zone,
                      track_id: payload.track_id,
                    },
                    evidence_hashes: payload.parent_frame_id ? [payload.parent_frame_id] : [],
                  },
                }));
              }
            }
          } catch {
            // Malformed JSON safely ignored
          }
        };

        // Listen for named SSE message types
        sse.addEventListener('DecisionStatus', (evt: MessageEvent) => {
          handleGatewayEnvelope(evt.data, 'DecisionStatus');
        });
        sse.addEventListener('Recommendation', (evt: MessageEvent) => {
          handleGatewayEnvelope(evt.data, 'Recommendation');
        });
        sse.addEventListener('DomainAlert', (evt: MessageEvent) => {
          handleGatewayEnvelope(evt.data, 'DomainAlert');
        });
        sse.addEventListener('UnitEvent', (evt: MessageEvent) => {
          handleGatewayEnvelope(evt.data, 'UnitEvent');
        });

        // Also inspect generic broadcast messages
        sse.onmessage = (evt: MessageEvent) => {
          handleGatewayEnvelope(evt.data);
        };

        sse.onerror = () => {
          if (!isMounted) return;
          setSseConnected(false);
          if (sse) {
            sse.close();
            sse = null;
          }
          reconnectTimer = setTimeout(connectSSE, 3000);
        };
      } catch {
        if (!isMounted) return;
        setSseConnected(false);
        reconnectTimer = setTimeout(connectSSE, 5000);
      }
    };

    connectSSE();

    return () => {
      isMounted = false;
      clearTimeout(reconnectTimer);
      if (sse) {
        sse.close();
      }
    };
  }, []);

  // Periodic state refresh fallback to ensure zero-lag synchronization
  useEffect(() => {
    const timer = setInterval(() => {
      resyncSnapshot();
    }, 4000);
    return () => clearInterval(timer);
  }, [resyncSnapshot]);

  // Phase 2D.2: Typed Decision Submission to Module 6 Gateway
  const submitDecision = useCallback(
    async (
      recommendationId: string,
      decision: 'APPROVED' | 'REJECTED',
      reason: string
    ): Promise<{ success: boolean; error?: string }> => {
      // 1. Validate Recommendation Exists
      const rec = recommendations[recommendationId];
      if (!rec) {
        return { success: false, error: `Recommendation '${recommendationId}' not found.` };
      }

      // 2. Validate Recommendation is in Pending Review state
      const normStatus = (rec.status || '').toLowerCase().trim();
      if (normStatus !== 'pending review' && normStatus !== 'pending' && normStatus !== 'draft') {
        return {
          success: false,
          error: `Cannot submit decision: Recommendation status is '${rec.status}', not pending review.`,
        };
      }

      // 3. Validate Expiration (Strictly enforced — no bypass)
      if (rec.valid_until) {
        const validUntilDate = new Date(rec.valid_until);
        if (!isNaN(validUntilDate.getTime()) && validUntilDate.getTime() < Date.now()) {
          return {
            success: false,
            error: `Cannot submit decision: Recommendation has expired (valid until ${rec.valid_until}).`,
          };
        }
      }

      // 4. Validate Reason is Non-Empty
      const trimmedReason = (reason || '').trim();
      if (!trimmedReason) {
        return {
          success: false,
          error: 'Operational justification/reason is required and cannot be empty.',
        };
      }

      // 5. Prevent Duplicate / Concurrent Submissions
      const currentRecord = decisionRecords[recommendationId];
      if (currentRecord?.state === 'submitting' || currentRecord?.state === 'awaiting_confirmation') {
        return {
          success: false,
          error: 'A decision submission is already in progress for this recommendation.',
        };
      }

      // 6. Generate Unique Decision ID (crypto.randomUUID with fallback)
      let decisionId: string;
      if (typeof crypto !== 'undefined' && typeof crypto.randomUUID === 'function') {
        decisionId = `dec-${crypto.randomUUID()}`;
      } else {
        decisionId = `dec-${Date.now()}-${Math.random().toString(36).substring(2, 10)}`;
      }

      const signedAt = new Date().toISOString();

      // 7. Transition to 'submitting' state
      setDecisionRecords((prev) => ({
        ...prev,
        [recommendationId]: {
          recommendationId,
          decisionId,
          decision,
          state: 'submitting',
          reason: trimmedReason,
          submittedAt: signedAt,
        },
      }));

      // 8. Build Exact Decision Payload matching Module 6 Gateway Contract
      const payload = {
        decision_id: decisionId,
        recommendation_id: recommendationId,
        evidence_hash: rec.evidence_hash,
        operator_id: operatorProfile.operatorId,
        role: operatorProfile.role,
        decision: decision,
        rationale: trimmedReason,
        reason: trimmedReason,
        signed_at: signedAt,
      };

      try {
        const response = await fetch('/api/gateway/decisions', {
          method: 'POST',
          headers: {
            'Content-Type': 'application/json',
            'X-Operator-Id': operatorProfile.operatorId,
            'X-Role': operatorProfile.role,
          },
          body: JSON.stringify(payload),
        });

        if (!response.ok) {
          const errData = await response.json().catch(() => ({}));
          const errMsg = errData.detail || `Gateway error HTTP ${response.status}: ${response.statusText}`;
          setDecisionRecords((prev) => ({
            ...prev,
            [recommendationId]: {
              recommendationId,
              decisionId,
              decision,
              state: 'failed',
              reason: trimmedReason,
              submittedAt: signedAt,
              errorMessage: typeof errMsg === 'string' ? errMsg : JSON.stringify(errMsg),
            },
          }));
          return { success: false, error: typeof errMsg === 'string' ? errMsg : JSON.stringify(errMsg) };
        }

        // 9. HTTP Succeeded: Transition to 'awaiting_confirmation'
        // CRITICAL INVARIANT: DO NOT mark recommendation approved/rejected until confirmed by backend SSE!
        setDecisionRecords((prev) => ({
          ...prev,
          [recommendationId]: {
            recommendationId,
            decisionId,
            decision,
            state: 'awaiting_confirmation',
            reason: trimmedReason,
            submittedAt: signedAt,
          },
        }));

        return { success: true };
      } catch (err: unknown) {
        const netErr = err instanceof Error ? err.message : 'Network communication error';
        setDecisionRecords((prev) => ({
          ...prev,
          [recommendationId]: {
            recommendationId,
            decisionId,
            decision,
            state: 'failed',
            reason: trimmedReason,
            submittedAt: signedAt,
            errorMessage: netErr,
          },
        }));
        return { success: false, error: netErr };
      }
    },
    [recommendations, decisionRecords, operatorProfile]
  );

  return (
    <OperationalStateContext.Provider
      value={{
        streamVersion,
        syncStatus,
        entities,
        alerts,
        recommendations,
        deltaLog,
        selectedEntityId,
        setSelectedEntityId,
        selectedAlertId,
        setSelectedAlertId,
        selectedRecommendationId,
        setSelectedRecommendationId,
        clearSelection,
        operationalMode,
        setOperationalMode,
        resyncSnapshot,
        triggerPoll,
        isPolling,
        operatorProfile,
        setOperatorProfile,
        decisionRecords,
        submitDecision,
        sseConnected,
        globeNavigationTarget,
        setGlobeNavigationTarget,
        lastInspectionResult,
        clearInspectionResult,
        inspectRecommendation,
        showHistoricalAlerts,
        setShowHistoricalAlerts,
      }}
    >
      {children}
    </OperationalStateContext.Provider>
  );
};

export const useOperationalState = (): OperationalStateContextValue => {
  const ctx = useContext(OperationalStateContext);
  if (!ctx) {
    throw new Error('useOperationalState must be used within an OperationalStateProvider');
  }
  return ctx;
};

