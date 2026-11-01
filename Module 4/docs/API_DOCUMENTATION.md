# Module 4: REST API Documentation

> **Service:** Central AI & Human Approval Service  
> **Default Loopback Binding:** `http://127.0.0.1:8004`  
> **Authoritative Implementation:** [`services/approval/runner.py`](file:///D:/IBM/Module%204/Module%204/services/approval/runner.py)  
> **Related Document:** [Architecture Specification (`docs/ARCHITECTURE.md`)](file:///D:/IBM/Module%204/Module%204/docs/ARCHITECTURE.md)

---

## 1. Overview & Protocol Architecture

Module 4 provides a high-performance, threaded HTTP REST API built on Python's standard library (`http.server.HTTPServer` with `socketserver.ThreadingMixIn`). It provides zero-dependency transport for:

1. **System Health Probes:** Universal, unauthenticated service health reporting.
2. **Central Operational Picture (COP):** Rich, deeply immutable snapshots of system operational state, active alerts, zones, and recommendations.
3. **Domain Alert Ingress:** Ingestion of fused alerts from Module 3.
4. **Active Polling Ingress:** Manual or automated polling trigger to pull alerts directly from Module 3.
5. **Human Approval Gates:** Ingestion and validation of human operator decisions, returning cryptographic audit references.

---

## 2. Authentication & Authorization Model

Module 4 employs a **two-tier security model**:

1. **Transport / Service Authentication (Bearer Token):**
   - Configured via environment variables `MODULE4_API_KEY` or `MODULE4_BEARER_TOKEN`.
   - When set, all state-changing `POST` routes require an `Authorization: Bearer <token>` header.
   - Comparison is performed using constant-time evaluation (`secrets.compare_digest`) to prevent timing attacks.
   - `GET /health` is **always unauthenticated** to allow orchestrators and container probes to query status.
   - Read routes (`/cop`, `/recommendations`) are unauthenticated by default, but can be protected by setting `MODULE4_PROTECT_READS=true`.
2. **Domain / Operator Authorization (RBAC):**
   - A valid service Bearer token proves *caller transport legitimacy*, but does **not** authenticate individual human operators.
   - Human operator permissions, roles (`role`), and risk clearances are evaluated independently inside the payload by [`auth.py`](file:///D:/IBM/Module%204/Module%204/services/approval/auth.py).

---

## 3. Standard Headers & Error Formats

### Request Headers

| Header | Required | Description |
| :--- | :--- | :--- |
| `Content-Type` | Yes (for POST) | Must be `application/json; charset=utf-8`. |
| `Authorization` | Conditional | `Bearer <token>` when authentication is enabled. |
| `Accept` | Recommended | `application/json`. |

### Standard Error Response Format

All error responses return a standardized JSON structure with appropriate HTTP status codes:

```json
{
  "error": "Detailed description of the error.",
  "status": "error"
}
```

For unauthorized requests (HTTP 401), the header `WWW-Authenticate: Bearer realm="module-4-approval-service"` is included.

---

## 4. Endpoint Reference Catalog

### 4.1 System Health: `GET /health`

Returns service health, uptime, and database storage statistics conforming strictly to `service_health.schema.json`.

- **Method:** `GET`
- **Path:** `/health` (also aliased at `/`)
- **Authentication:** Unauthenticated (Always public for orchestrators).
- **Query Parameters:** None.
- **Successful Response (HTTP 200 OK):**

```json
{
  "event_id": "9b1deb4d-3b7d-4bad-9bdd-2b0d7b3dcb6d",
  "service_id": "module-4-approval-service",
  "state": "HEALTHY",
  "version": "1.0.0",
  "checked_at": "2026-11-01T12:00:00.000000+00:00",
  "details": {
    "quarantined": false,
    "quarantine_reason": null,
    "uptime_seconds": 320.45,
    "recommendations_count": 12,
    "alerts_count": 15,
    "approvals_count": 8,
    "storage_backend": "SQLiteApprovalStorage",
    "non_execution_policy": "STRICTLY_ENFORCED"
  }
}
```

- **PowerShell Example:**

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/health" | ConvertTo-Json -Depth 4
```

---

### 4.2 Central Operational Picture: `GET /cop` & `GET /operational-picture`

Returns a deeply immutable snapshot of the operational state, including multi-zone rollups, active alerts, pending recommendations, approved actions, and recent audit activity.

- **Method:** `GET`
- **Path:** `/cop` or `/operational-picture`
- **Authentication:** Public by default; requires `Bearer <token>` if `MODULE4_PROTECT_READS=true`.
- **Query Parameters:**
  - `reference_time` *(string, optional)*: ISO-8601 timestamp string (e.g., `2026-11-01T12:00:00Z`). Used to evaluate alert and recommendation freshness deterministically.
  - `zone` *(string, optional)*: Operational zone filter (e.g., `zone_compressor_alpha`).
- **Successful Response (HTTP 200 OK):**

```json
{
  "snapshot_id": "b0f7e1b5-685b-4328-b997-7c70c0c53874",
  "generated_at": "2026-11-01T12:00:05.123456+00:00",
  "system_status": "OPERATIONAL",
  "quarantine_errors": [],
  "zones": {
    "zone_compressor_alpha": {
      "zone_id": "zone_compressor_alpha",
      "active_alert_count": 1,
      "total_alert_count": 1,
      "max_risk_level": "HIGH",
      "max_risk_score": 0.85,
      "pending_recommendation_count": 1,
      "approved_recommendation_count": 0,
      "alert_ids": ["b1b0c442-98fc-1c14-9afb-f4c8996fb930"],
      "recommendation_ids": ["REC-4A2B8F1C3E5D"],
      "participating_sources": ["cam-north-01", "cam-south-02"],
      "has_contradictions": false,
      "has_missing_evidence": false
    }
  },
  "active_alerts": [
    {
      "alert_id": "b1b0c442-98fc-1c14-9afb-f4c8996fb930",
      "zone": "zone_compressor_alpha",
      "primary_class": "equipment",
      "risk_level": "HIGH",
      "risk_score": 0.85,
      "confidence": 0.90,
      "status": "ACTIVE",
      "is_expired": false,
      "valid_until": "2026-11-01T14:00:00Z",
      "created_at": "2026-11-01T10:00:00Z",
      "received_at": "2026-11-01T10:00:01Z",
      "participating_sources": ["cam-north-01", "cam-south-02"],
      "supporting_event_ids": ["e3b0c442-98fc-1c14-9afb-f4c8996fb924"],
      "contradicting_event_ids": [],
      "missing_evidence": [],
      "has_contradicting_evidence": false,
      "has_missing_evidence": false,
      "spatial_estimate": {"x": 12.5, "y": 4.2, "z": 1.0, "uncertainty_radius_m": 0.35},
      "upstream_evidence_hash": "sha256:d8e8fca2dc0f896fd7cb4cb0031ba249",
      "linked_recommendation_id": "REC-4A2B8F1C3E5D"
    }
  ],
  "pending_recommendations": [
    {
      "recommendation_id": "REC-4A2B8F1C3E5D",
      "proposed_task": "verify equipment",
      "status": "Pending Review",
      "rationale": "Selected 'verify equipment' (score=0.825). Aggregated metrics: max_risk=0.80, avg_confidence=0.90.",
      "policy_version": "1.0.0",
      "valid_until": "2026-11-01T14:00:00Z",
      "is_expired": false,
      "created_at": "2026-11-01T10:00:01Z",
      "evidence_hash": "sha256:4a8b792ff0301a238cd23bb99201a0984ba1029c",
      "upstream_evidence_hashes": ["sha256:d8e8fca2dc0f896fd7cb4cb0031ba249"],
      "linked_alert_ids": ["b1b0c442-98fc-1c14-9afb-f4c8996fb930"],
      "zones": ["zone_compressor_alpha"],
      "highest_risk_level": "HIGH",
      "approval_decision": null,
      "invalidation_count": 0,
      "last_invalidation": null
    }
  ],
  "approved_recommendations": [],
  "rejected_recommendations": [],
  "invalidated_recommendations": [],
  "expired_recommendations": [],
  "historic_alerts": [],
  "recent_activity": [],
  "counts": {
    "total_alerts": 1,
    "active_alerts": 1,
    "historic_alerts": 0,
    "pending_recommendations": 1,
    "approved_recommendations": 0,
    "rejected_recommendations": 0,
    "invalidated_recommendations": 0,
    "expired_recommendations": 0,
    "total_recommendations": 1,
    "audit_entry_count": 0
  },
  "audit_ledger_valid": true
}
```

- **PowerShell Example:**

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/cop?zone=zone_compressor_alpha" | ConvertTo-Json -Depth 6
```

---

### 4.3 Central Operational Picture Envelope: `GET /cop/envelope`

Exports the Central Operational Picture snapshot wrapped in a canonical RFC 4122 compliant `EventEnvelope`.

- **Method:** `GET`
- **Path:** `/cop/envelope`
- **Authentication:** Same as `/cop`.
- **Query Parameters:** `reference_time`, `zone`.
- **Successful Response (HTTP 200 OK):**

```json
{
  "message_id": "f5e927a4-0c5a-4b9e-b9b5-c7e6c9a2c1f0",
  "message_type": "CentralOperationalPicture",
  "schema_version": "1.0.0",
  "run_id": "3a7c6f08-9b5d-4f1e-8e2b-1c9f7a4e5d6c",
  "producer": "module-4-cop-service",
  "produced_at": "2026-11-01T12:00:05.123456+00:00",
  "correlation_id": "b0f7e1b5-685b-4328-b997-7c70c0c53874",
  "causation_id": "b0f7e1b5-685b-4328-b997-7c70c0c53874",
  "payload": {
    "snapshot_id": "b0f7e1b5-685b-4328-b997-7c70c0c53874",
    "system_status": "OPERATIONAL",
    "...": "Full COP snapshot object"
  }
}
```

- **PowerShell Example:**

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/cop/envelope" | ConvertTo-Json -Depth 5
```

---

### 4.4 Recommendations Collection: `GET /recommendations`

Retrieves an array of all recommendations persisted in the system.

- **Method:** `GET`
- **Path:** `/recommendations`
- **Authentication:** Same as `/cop`.
- **Query Parameters:** None.
- **Successful Response (HTTP 200 OK):** Returns a JSON list of recommendation objects.

```json
[
  {
    "recommendation_id": "REC-4A2B8F1C3E5D",
    "alert_ids": ["b1b0c442-98fc-1c14-9afb-f4c8996fb930"],
    "proposed_task": "verify equipment",
    "rationale": "Selected 'verify equipment' (score=0.825).",
    "evidence_hash": "sha256:4a8b792ff0301a238cd23bb99201a0984ba1029c",
    "policy_version": "1.0.0",
    "status": "Pending Review",
    "valid_until": "2026-11-01T14:00:00Z"
  }
]
```

- **PowerShell Example:**

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/recommendations" | ConvertTo-Json -Depth 4
```

---

### 4.5 Recommendation Lineage: `GET /recommendations/{id}`

Retrieves a specific recommendation by its ID, augmented with its complete cryptographic evidence lineage graph.

- **Method:** `GET`
- **Path:** `/recommendations/{id}`
- **Authentication:** Same as `/cop`.
- **Successful Response (HTTP 200 OK):**

```json
{
  "recommendation_id": "REC-4A2B8F1C3E5D",
  "alert_ids": ["b1b0c442-98fc-1c14-9afb-f4c8996fb930"],
  "proposed_task": "verify equipment",
  "rationale": "Selected 'verify equipment' (score=0.825).",
  "evidence_hash": "sha256:4a8b792ff0301a238cd23bb99201a0984ba1029c",
  "policy_version": "1.0.0",
  "status": "Pending Review",
  "valid_until": "2026-11-01T14:00:00Z",
  "evidence_lineage": {
    "recommendation_id": "REC-4A2B8F1C3E5D",
    "recommendation_evidence_hash": "sha256:4a8b792ff0301a238cd23bb99201a0984ba1029c",
    "constituent_alerts": [
      {
        "alert_id": "b1b0c442-98fc-1c14-9afb-f4c8996fb930",
        "evidence_hash": "sha256:d8e8fca2dc0f896fd7cb4cb0031ba249",
        "status": "ACTIVE",
        "risk_level": "HIGH",
        "confidence": 0.90
      }
    ],
    "participating_sources": ["cam-north-01", "cam-south-02"],
    "supporting_events": ["e3b0c442-98fc-1c14-9afb-f4c8996fb924"],
    "contradicting_events": [],
    "missing_evidence": [],
    "lineage_intact": true
  }
}
```

- **Error Response (HTTP 404 Not Found):**

```json
{
  "error": "Recommendation 'REC-NONEXISTENT' not found.",
  "status": "error"
}
```

- **PowerShell Example:**

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/recommendations/REC-4A2B8F1C3E5D" | ConvertTo-Json -Depth 5
```

---

### 4.6 Ingest Domain Alerts: `POST /alerts/domain` & `POST /events/domain-alert`

Ingests upstream `DomainAlert` events (single, batch list, or `EventEnvelope`), binds ordered evidence, generates a deterministic `Recommendation` proposal in `Pending Review` status, and emits an `EventEnvelope` containing the proposal.

- **Method:** `POST`
- **Path:** `/alerts/domain` or `/events/domain-alert`
- **Authentication:** Requires `Authorization: Bearer <token>` when authentication is enabled.
- **Request Body:** Accepts either a bare list of alerts, a single alert dictionary, or an `EventEnvelope`:

```json
[
  {
    "alert_id": "b1b0c442-98fc-1c14-9afb-f4c8996fb930",
    "fusion_run_id": "c1b0c442-98fc-1c14-9afb-f4c8996fb931",
    "primary_class": "equipment",
    "zone": "zone_compressor_alpha",
    "risk_level": "HIGH",
    "risk_score": 0.85,
    "confidence": 0.90,
    "supporting_event_ids": ["e3b0c442-98fc-1c14-9afb-f4c8996fb924"],
    "contradicting_event_ids": [],
    "participating_sources": ["cam-north-01", "cam-south-02"],
    "explanation": "Elevated thermal signature on compressor C-1 with optical corroboration.",
    "missing_evidence": [],
    "evidence_hash": "sha256:c221b203c9d7d8e614d3f32e29381691f13b631d8e12d3c9071fe1e60471ea86",
    "created_at": "2026-11-01T10:00:00Z",
    "valid_until": "2026-11-01T14:00:00Z",
    "status": "ACTIVE"
  }
]
```

- **Successful Response (HTTP 200 OK):** Returns an `EventEnvelope` wrapping the generated `Recommendation`.

```json
{
  "message_id": "a9d7c5b1-2e4f-4a8b-9c1d-3e5f7a9b1c3d",
  "message_type": "Recommendation",
  "schema_version": "1.0.0",
  "run_id": "c1b0c442-98fc-1c14-9afb-f4c8996fb931",
  "producer": "module-4-approval-service",
  "produced_at": "2026-11-01T10:00:01.456789+00:00",
  "correlation_id": "c1b0c442-98fc-1c14-9afb-f4c8996fb931",
  "causation_id": "b1b0c442-98fc-1c14-9afb-f4c8996fb930",
  "payload": {
    "recommendation_id": "REC-4A2B8F1C3E5D",
    "alert_ids": ["b1b0c442-98fc-1c14-9afb-f4c8996fb930"],
    "proposed_task": "verify equipment",
    "rationale": "Selected 'verify equipment' (score=0.825). Aggregated metrics: max_risk=0.80, avg_confidence=0.90, freshness=1.00, missing_evidence_count=0.",
    "evidence_hash": "sha256:4a8b792ff0301a238cd23bb99201a0984ba1029c54e0c4f4a3d21b7e98a3c21a",
    "policy_version": "1.0.0",
    "status": "Pending Review",
    "valid_until": "2026-11-01T14:00:00Z"
  }
}
```

- **Error Responses:**
  - **HTTP 400 Bad Request:** Malformed JSON payload or inactive upstream alert (`EXPIRED`, `SUPERSEDED`, `INVALIDATED`) or upstream evidence hash mismatch.
  - **HTTP 401 Unauthorized:** Missing or invalid Bearer token.
- **PowerShell Example:**

```powershell
$headers = @{
    "Content-Type"  = "application/json"
    "Authorization" = "Bearer dev-secret-token"
}

$body = @(
    @{
        alert_id             = "ALT-TEST-001"
        risk_level           = "HIGH"
        confidence           = 0.88
        explanation          = "Vibration anomaly in pump station."
        supporting_event_ids = @("EVT-1", "EVT-2")
        missing_evidence     = @()
        valid_until          = "2026-11-01T18:00:00Z"
        status               = "ACTIVE"
    }
) | ConvertTo-Json -Depth 4

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8004/alerts/domain" -Headers $headers -Body $body | ConvertTo-Json -Depth 5
```

---

### 4.7 Active Module 3 Polling Trigger: `POST /poll/module3`

Triggers Module 4 to execute an active HTTP poll of Module 3's REST API (`GET http://localhost:8003/alerts`), ingest active alerts, and produce corresponding recommendations.

- **Method:** `POST`
- **Path:** `/poll/module3`
- **Authentication:** Requires Bearer token when authentication is enabled.
- **Request Body (Optional):**

```json
{
  "status_filter": "ACTIVE"
}
```

*Note:* If `status_filter` is omitted, Module 4 defaults to `"ACTIVE"` to prevent fetching historical inactive alerts.

- **Successful Response (HTTP 200 OK):**

```json
{
  "status": "success",
  "recommendations_generated": 1,
  "envelopes": [
    {
      "message_id": "a9d7c5b1-2e4f-4a8b-9c1d-3e5f7a9b1c3d",
      "message_type": "Recommendation",
      "payload": { "..." : "Recommendation proposal payload" }
    }
  ]
}
```

- **Error Response (HTTP 502 Bad Gateway):** Module 3 service is unreachable:

```json
{
  "error": "Module 3 upstream connection failed: Module 3 unavailable at http://localhost:8003/alerts: <urlopen error [WinError 10061] No connection could be made because the target machine actively refused it>",
  "status": "error"
}
```

- **PowerShell Example:**

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8004/poll/module3" -Headers @{"Authorization"="Bearer dev-secret-token"} | ConvertTo-Json -Depth 5
```

---

### 4.8 Submit Human Approval Decision: `POST /decisions` & `POST /decisions/approval`

Ingests a human operator's decision (`APPROVED` or `REJECTED`), executes the 14-point validation gate, transitions the state machine, records an append-only cryptographic audit entry, commits atomically to SQLite, and emits a `DecisionStatus` envelope.

- **Method:** `POST`
- **Path:** `/decisions` or `/decisions/approval`
- **Authentication:** Requires Bearer token when authentication is enabled.
- **Request Body:** Accepts either a bare `ApprovalDecision` dictionary or an `EventEnvelope`:

```json
{
  "decision_id": "DEC-2026-11-01-001",
  "recommendation_id": "REC-4A2B8F1C3E5D",
  "evidence_hash": "sha256:4a8b792ff0301a238cd23bb99201a0984ba1029c54e0c4f4a3d21b7e98a3c21a",
  "operator_id": "OPR-SARAH-CONNOR",
  "role": "AUTHORIZED_OPERATOR",
  "decision": "APPROVED",
  "reason": "Confirmed physical pressure telemetry variance with field sensor.",
  "signed_at": "2026-11-01T10:15:00Z"
}
```

- **Successful Response (HTTP 200 OK):** Returns an `EventEnvelope` wrapping `DecisionStatus`.

```json
{
  "message_id": "7b8a9c0d-1e2f-4a5b-8c9d-0e1f2a3b4c5d",
  "message_type": "DecisionStatus",
  "schema_version": "1.0.0",
  "run_id": "3a7c6f08-9b5d-4f1e-8e2b-1c9f7a4e5d6c",
  "producer": "module-4-approval-service",
  "produced_at": "2026-11-01T10:15:01.123456+00:00",
  "correlation_id": "DEC-2026-11-01-001",
  "causation_id": "REC-4A2B8F1C3E5D",
  "payload": {
    "event_id": "d4e5f6a7-b8c9-4d0e-1f2a-3b4c5d6e7f8a",
    "recommendation_id": "REC-4A2B8F1C3E5D",
    "decision_id": "DEC-2026-11-01-001",
    "status": "Approved",
    "reason": "Decision successfully validated and applied.",
    "committed_at": "2026-11-01T10:15:01.123456+00:00",
    "audit_ref": "sha256:9f8e7d6c5b4a3a2b1c0d9e8f7a6b5c4d3e2f1a0b9c8d7e6f5a4b3c2d1e0f9a8b"
  }
}
```

*Note on Validation Rejections:* If validation fails (e.g., unauthorized role, evidence hash mismatch, expired validity window), the response remains HTTP 200, but emits `status: "Rejected"` with the exact denial reason. The failed attempt is permanently recorded in the cryptographic audit ledger.

- **PowerShell Example:**

```powershell
$decision = @{
    decision_id       = "DEC-$(Get-Random)"
    recommendation_id = "REC-4A2B8F1C3E5D"
    evidence_hash     = "sha256:4a8b792ff0301a238cd23bb99201a0984ba1029c54e0c4f4a3d21b7e98a3c21a"
    operator_id       = "OPR-SARAH"
    role              = "AUTHORIZED_OPERATOR"
    decision          = "APPROVED"
    reason            = "Confirmed physical readings match field gauge."
    signed_at         = (Get-Date).ToUniversalTime().ToString("yyyy-MM-ddTHH:mm:ssZ")
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8004/decisions" `
    -Headers @{"Content-Type"="application/json"; "Authorization"="Bearer dev-secret-token"} `
    -Body $decision | ConvertTo-Json -Depth 5
```

---

### 4.9 CORS Preflight: `OPTIONS *`

Handles browser CORS preflight requests across all endpoints.

- **Method:** `OPTIONS`
- **Path:** Any path (`/`, `/health`, `/cop`, `/alerts/domain`, `/decisions`, etc.)
- **Authentication:** Unauthenticated.
- **Successful Response (HTTP 204 No Content):**
  - Headers:
    - `Access-Control-Allow-Origin: *`
    - `Access-Control-Allow-Methods: GET, POST, OPTIONS`
    - `Access-Control-Allow-Headers: Content-Type, Authorization`
