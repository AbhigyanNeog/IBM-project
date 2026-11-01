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

