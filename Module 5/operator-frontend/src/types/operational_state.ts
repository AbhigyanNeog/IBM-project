/**
 * Canonical Operational State TypeScript Definitions for Module 5.
 * Strictly mirrors the backend Pydantic internal state models.
 */

export type EntityStatus = 'ACTIVE' | 'DEGRADED' | 'STALE' | 'INACTIVE';

export type FreshnessLevel = 'FRESH' | 'DEGRADED' | 'STALE' | 'UNKNOWN';

export type StateOperation = 'UPSERT' | 'DELETE' | 'STATUS_UPDATE';

export type SyncStatus = 'CONNECTING' | 'SYNCHRONIZED' | 'RESYNCING' | 'DISCONNECTED';

export interface EntityRecord {
  entity_id: string;
  entity_type: string;
  source_id?: string;
  coordinates?: {
    lat?: number;
    lon?: number;
    alt?: number;
    x?: number;
    y?: number;
    z?: number;
  };
  confidence: number;
  status: EntityStatus;
  last_observed_at: string;
  attributes: Record<string, unknown>;
  evidence_hashes: string[];
}

export interface OperationalAlert {
  alert_id: string;
  risk_level: string;
  confidence: number;
  explanation: string;
  supporting_entity_ids: string[];
  missing_evidence: string[];
  valid_until: string;
  created_at: string;
  evidence_hash?: string;
  spatial_estimate?: {
    x?: number;
    y?: number;
    z?: number;
    zone?: string;
    lat?: number;
    lon?: number;
    alt?: number;
    uncertainty_radius_m?: number;
    geodetic_crs?: string;
  };
  attributes?: Record<string, unknown>;
}

export interface OperationalRecommendation {
  recommendation_id: string;
  alert_ids: string[];
  proposed_task: string;
  rationale: string;
  evidence_hash: string;
  policy_version: string;
  status: string;
  valid_until: string;
  created_at: string;
  attributes?: Record<string, unknown>;
}

export interface StateDelta {
  delta_id: string;
  from_version: number;
  to_version: number;
  entity_type: string;
  entity_id: string;
  operation: StateOperation;
  timestamp: string;
  payload_hash: string;
  payload: Record<string, unknown>;
}

export interface StateSnapshot {
  stream_version: number;
  timestamp: string;
  operational_mode: string;
  entities: Record<string, EntityRecord>;
  alerts: Record<string, OperationalAlert>;
  recommendations: Record<string, OperationalRecommendation>;
  state_hash: string;
}

export type SpatialLocationType = 'GEOGRAPHIC' | 'IMAGE_SPACE' | 'UNAVAILABLE';

export interface GlobeNavigationTarget {
  lat: number;
  lon: number;
  alt?: number;
  targetId: string;
  label?: string;
  timestamp?: number;
}

export interface InspectionResult {
  recommendationId: string;
  alertId?: string;
  entityId?: string;
  spatialType: SpatialLocationType;
  message: string;
  target?: GlobeNavigationTarget;
}



// --- Module 2 Dedicated AI Processing & Pipeline Telemetry Models ---

export interface M2SourceDetail {
  source_id: string;
  status: string;
  fps: number;
  last_sequence: number;
  last_seen: string | null;
  total_frames: number;
  total_detections: number;
  active_tracks_count: number;
  avg_inference_ms: number;
  tracks_created?: number;
  tracks_recovered?: number;
  tracks_lost?: number;
}

export interface M2PipelineSummary {
  service_id: string;
  uptime_seconds: number;
  input: {
    source: string;
    total_frames_received: number;
    total_frames_processed: number;
    authorized_frames: number;
    rejected_unauthorized: number;
    checksum_failures: number;
    duplicate_frames: number;
    out_of_order_frames: number;
    dropped_frames: number;
    pending_queue_depth: number;
    incoming_fps: number;
    last_received_iso: string | null;
    connected_sources_count: number;
    total_known_sources: number;
    sources: Record<string, M2SourceDetail>;
  };
  processing: {
    yolo_status: string;
    bytetrack_status: string;
    model_name: string;
    model_id: string;
    model_hash: string;
    device: string;
    confidence_threshold: number;
    current_latency_ms: number;
    avg_latency_ms: number;
    p50_latency_ms: number;
    p95_latency_ms: number;
    processing_fps: number;
    total_detections: number;
    avg_detections_per_frame: number;
    active_tracks_count: number;
    unique_tracks_count: number;
    tracks_created_total: number;
    tracks_recovered_total: number;
    tracks_lost_total: number;
  };
  output: {
    destination: string;
    subject: string;
    nats_url: string;
    nats_connected: boolean;
    stream_name: string;
    total_unit_events_generated: number;
    total_unit_events_published: number;
    publish_failures: number;
    publication_rate_eps: number;
    last_published_iso: string | null;
    module3_consumption: {
      reachable: boolean;
      service_state: string;
      events_processed: number;
      active_alerts_count: number;
      delivery_verified: boolean;
      checked_at?: string;
    };
    has_latest_payload: boolean;
  };
  flow_stages: Array<{
    name: string;
    role: string;
    status: string;
  }>;
}

export interface M2DetectionRecord {
  event_id: string;
  parent_frame_id: string;
  source_id: string;
  sequence: number;
  class_name: string;
  confidence: number;
  track_id: string;
  bbox: {
    x: number;
    y: number;
    width: number;
    height: number;
  };
  position: {
    center_x: number;
    center_y: number;
  };
  velocity: number;
  direction: number;
  hits: number;
  misses: number;
  inference_latency_ms: number;
  timestamp: string;
}
