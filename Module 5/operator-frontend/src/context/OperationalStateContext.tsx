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
} from '../types/operational_state';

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

  const setSelectedEntityId = useCallback((id: string | null) => {
    setSelectedEntityIdState(id);
    if (id) {
      setSelectedAlertIdState(null);
      setSelectedRecommendationIdState(null);
    }
  }, []);

  const setSelectedAlertId = useCallback((id: string | null) => {
    setSelectedAlertIdState(id);
    if (id) {
      setSelectedEntityIdState(null);
      setSelectedRecommendationIdState(null);
    }
  }, []);

  const setSelectedRecommendationId = useCallback((id: string | null) => {
    setSelectedRecommendationIdState(id);
    if (id) {
      setSelectedEntityIdState(null);
      setSelectedAlertIdState(null);
    }
  }, []);

  const clearSelection = useCallback(() => {
    setSelectedEntityIdState(null);
    setSelectedAlertIdState(null);
    setSelectedRecommendationIdState(null);
  }, []);

  const wsRef = useRef<WebSocket | null>(null);
  const versionRef = useRef<number>(0);
  versionRef.current = streamVersion;

  // Snapshot recovery function
  const resyncSnapshot = useCallback(async () => {
    try {
      setSyncStatus('RESYNCING');
      const res = await fetch('http://127.0.0.1:8005/api/v1/state/snapshot');
      if (!res.ok) {
        throw new Error(`Snapshot request failed with status: ${res.status}`);
      }
      const snapshot: StateSnapshot = await res.json();
      setStreamVersion(snapshot.stream_version);
      versionRef.current = snapshot.stream_version;
      setEntities(snapshot.entities || {});
      setAlerts(snapshot.alerts || {});
      setRecommendations(snapshot.recommendations || {});
      setSyncStatus('SYNCHRONIZED');

      // Inform server via ACK that we have adopted the snapshot version
      if (wsRef.current && wsRef.current.readyState === WebSocket.OPEN) {
        wsRef.current.send(JSON.stringify({ type: 'ACK', version: snapshot.stream_version }));
      }
    } catch (err) {
      console.warn('Snapshot resynchronization failed:', err);
      setSyncStatus('DISCONNECTED');
    }
  }, []);

  // Upstream integration poll trigger
  const triggerPoll = useCallback(async () => {
    try {
      setIsPolling(true);
      const res = await fetch('http://127.0.0.1:8005/api/v1/integrations/poll', {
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

      const url = `ws://127.0.0.1:8005/ws/updates?client_version=${versionRef.current}`;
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

