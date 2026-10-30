# Module 5: Cross-Module Integration Requirements & Contract Verification Register

**Document ID:** `M5-INTEGRATION-REQUIREMENTS-V1`  
**Owner:** Student 5 (Shared Operational Picture, God's Eye View & Operator Interface)  
**Last Updated:** 2026-10-30  
**Status:** ACTIVE SPECIFICATION & GAP TRACKER  

---

## 1. Overview & Architectural Principle

Module 5 provides the **Shared Operational Picture, God's Eye View, and Human-in-the-Loop Operator Interface** for the Hierarchical AI System. To ensure parallel, independent development without introducing mock drift or invented contracts:

1. **No Invented Contracts:** Module 5 does not invent message types, field names, coordinate conventions, or REST routes.
2. **Decoupled Internal Architecture:** The backend State Projector operates strictly on internal canonical representations. Pluggable adapters interface with external messages once their schemas are verified.
3. **Pending Verification Status:** All cross-module contracts, subjects, and parameters listed below are explicitly marked **`STATUS: PENDING VERIFICATION`** until peer students formally sign off on the exact schemas.
4. **Zero Active Bus Ingestion in Phase 1:** NATS JetStream listeners and approval message publishing remain inactive until verification is complete.

---

## 2. Integration Requirements Matrix

### 2.1 Student 1 (Module 1 – Ingestion & Source Gateway)

| Requirement Item | Specific Integration Detail Required | Intended Module 5 Usage | Verification Status |
| :--- | :--- | :--- | :--- |
| **NATS Subject** | Confirm subject: `hev.v1.source.health` | Ingestion of source operational availability. | `STATUS: PENDING VERIFICATION WITH STUDENT 1` |
| **Payload Schema** | Confirm payload fields: `event_id` (UUID), `source_id` (str), `state` (enum), `last_seen` (ISO 8601 UTC), `frame_rate` (float), `time_offset_ms` (float), `drop_count` (int), `reason` (str). | Ingest sensor health to calculate freshness and render camera status in God's Eye View and List. | `STATUS: PENDING VERIFICATION WITH STUDENT 1` |
| **Sensor Coordinate Frame** | Exact coordinate system for camera mount positions: WGS84 (`latitude`, `longitude`, `altitude`) vs. local Cartesian tabletop coordinates (`x`, `y`, `z` in meters). | Placement of camera icons in CesiumJS 3D/2D space. | `STATUS: PENDING VERIFICATION WITH STUDENT 1` |
| **Camera Extrinsics & Intrinsics** | Orientation convention (yaw, pitch, roll or quaternions) and field-of-view angle (FOV in degrees). | Rendering visual camera frustum pyramids on the God's Eye View map. | `STATUS: PENDING VERIFICATION WITH STUDENT 1` |
| **Visual Frame Endpoint** | URI format of `frame_ref` in `SourceFrame` (e.g., HTTP REST URL `http://host:port/frames/{id}`, local file volume mount, or base64 chunk). | Displaying sensor snapshot in the operator Evidence Drawer upon entity selection. | `STATUS: PENDING VERIFICATION WITH STUDENT 1` |

---

### 2.2 Student 2 (Module 2 – Unit AI & Local Event Production)

| Requirement Item | Specific Integration Detail Required | Intended Module 5 Usage | Verification Status |
| :--- | :--- | :--- | :--- |
| **NATS Subject** | Confirm subject: `hev.v1.unit.event` | Ingestion of localized object detections and tracks. | `STATUS: PENDING VERIFICATION WITH STUDENT 2` |
| **Payload Schema** | Confirm payload fields: `event_id`, `parent_frame_id`, `model_id`, `model_hash`, `class`, `track_id`, `confidence`, `region`, `observed_at`. | Ingest tracked detections into state projector and map entity layer. | `STATUS: PENDING VERIFICATION WITH STUDENT 2` |
| **Region Bounding Box Format** | Confirm `region` structure: normalized `[ymin, xmin, ymax, xmax]` in range `[0.0, 1.0]`, absolute pixel `[x, y, width, height]`, or polygon vertices. | Rendering bounding overlay on camera preview in Evidence Drawer. | `STATUS: PENDING VERIFICATION WITH STUDENT 2` |
| **Spatial Ground Projection** | Responsibility agreement: Does Module 2 emit world coordinates, or does Module 5 project camera image coordinates onto ground plane via homography? | Correct positioning of track pins on CesiumJS map. | `STATUS: PENDING VERIFICATION WITH STUDENT 2` |
| **Track Expiration Lifecycle** | Expected track timeout window (milliseconds or seconds) before a non-updated `track_id` is considered expired or dropped. | Configurable freshness tracking without premature entity removal. | `STATUS: PENDING VERIFICATION WITH STUDENT 2` |

---

### 2.3 Student 3 (Module 3 – Domain Fusion & Threat Assessment)

| Requirement Item | Specific Integration Detail Required | Intended Module 5 Usage | Verification Status |
| :--- | :--- | :--- | :--- |
| **NATS Subject** | Confirm subject: `hev.v1.domain.alert` | Ingestion of correlated threats and rule violations. | `STATUS: PENDING VERIFICATION WITH STUDENT 3` |
| **Payload Schema** | Confirm payload fields: `alert_id`, `supporting_event_ids`, `risk_level`, `confidence`, `explanation`, `missing_evidence`, `valid_until`. | Flagging tactical entities, opening alert banners, and populating evidence drawer. | `STATUS: PENDING VERIFICATION WITH STUDENT 3` |
| **Risk Level Enumeration** | Allowed values for `risk_level` (e.g., `"LOW"`, `"MEDIUM"`, `"HIGH"`, `"CRITICAL"`). | Severity badge coloring and sorting priority in Synchronized List. | `STATUS: PENDING VERIFICATION WITH STUDENT 3` |
| **Spatial Alert Boundaries** | Geometry structure for geofence breaches or zone warnings (e.g., GeoJSON Polygon, circle radius, or centroid of supporting events). | Rendering tactical threat perimeter overlays in God's Eye View. | `STATUS: PENDING VERIFICATION WITH STUDENT 3` |
| **Evidence Lineage References** | Format of `supporting_event_ids` (list of `event_id` UUIDs linking to `UnitEvent` messages). | Interactive lineage navigation in Evidence Drawer. | `STATUS: PENDING VERIFICATION WITH STUDENT 3` |

---

### 2.4 Student 4 (Module 4 – Central AI & Approval Service)

| Requirement Item | Specific Integration Detail Required | Intended Module 5 Usage | Verification Status |
| :--- | :--- | :--- | :--- |
| **NATS Subject (Incoming)** | Confirm subject: `hev.v1.recommendation` | Displaying proposed operational tasks requiring human approval. | `STATUS: PENDING VERIFICATION WITH STUDENT 4` |
| **Recommendation Schema** | Confirm payload fields: `recommendation_id`, `alert_ids`, `proposed_task`, `rationale`, `evidence_hash`, `policy_version`, `status`, `valid_until`. | Populating the Human-in-the-Loop Operator Review screen. | `STATUS: PENDING VERIFICATION WITH STUDENT 4` |
| **Permitted Proposed Tasks** | Controlled taxonomy of valid tasks (e.g., `"inspect area"`, `"verify equipment"`, `"request another observation"`, `"dismiss alert"`). | Safe rendering in review dialog; zero invented tasks. | `STATUS: PENDING VERIFICATION WITH STUDENT 4` |
| **NATS Subject (Outgoing)** | Confirm subject: `hev.v1.approval.decision` | Publishing the human operator's decision. | `STATUS: PENDING VERIFICATION WITH STUDENT 4` |
| **Approval Decision Schema** | Confirm payload fields: `decision_id`, `recommendation_id`, `evidence_hash`, `operator_id`, `role`, `decision` (`"APPROVED"` / `"REJECTED"`), `reason`, `signed_at`. | Generating cryptographically grounded approval message. | `STATUS: PENDING VERIFICATION WITH STUDENT 4` |
| **Authentication & Authorization** | Operator authentication mechanism (e.g., mTLS client certificate, signed JWT header, or cryptographic keypair). | Verifying operator authorization. *(Client-side role selectors do not provide security.)* | `STATUS: PENDING VERIFICATION WITH STUDENT 4 & 6` |
| **NATS Subject (Execution Status)** | Confirm subject: `hev.v1.decision.status` (`event_id`, `recommendation_id`, `decision_id`, `status`, `reason`, `committed_at`, `audit_ref`). | Updating decision status in timeline and list. | `STATUS: PENDING VERIFICATION WITH STUDENT 4` |
| **Invalidation Behavior** | Exact error or status message returned when an operator attempts to approve an expired or invalidated recommendation. | Preventing stale decisions and alerting operator if state shifted during review. | `STATUS: PENDING VERIFICATION WITH STUDENT 4` |

---

### 2.5 Student 6 (Module 6 – Integration Bus & Assurance Spine)

| Requirement Item | Specific Integration Detail Required | Intended Module 5 Usage | Verification Status |
| :--- | :--- | :--- | :--- |
| **Common Event Envelope** | Standard envelope fields: `message_id`, `message_type`, `schema_version`, `run_id`, `producer`, `produced_at`, `correlation_id`, `causation_id`, `payload`. | Uniform message decoding in State Adapter. | `STATUS: PENDING VERIFICATION WITH STUDENT 6` |
| **NATS JetStream Configuration** | Broker URL (e.g., `nats://127.0.0.1:4222`), Stream name (`HEV_STREAM`), and subject patterns (`hev.v1.>`). | Asynchronous connection parameters. | `STATUS: PENDING VERIFICATION WITH STUDENT 6` |
| **Module 5 Port Allocations** | Official port numbers in `docker-compose.yml`: e.g. FastAPI backend (`8005`), React frontend (`5173`). | Multi-container coordination without port collisions. | `STATUS: PENDING VERIFICATION WITH STUDENT 6` |
| **Service Health Protocol** | Confirm subject: `hev.v1.service.health` and payload structure for Module 5 heartbeat reporting. | Emitting Module 5 uptime and state projection health to Module 6 aggregator. | `STATUS: PENDING VERIFICATION WITH STUDENT 6` |
| **Offline Map Asset Packaging** | Local directory path, volume mount, or lightweight tile server specification for air-gapped Cesium map assets (zero internet). | Configuring Cesium offline provider in air-gapped environments. | `STATUS: PENDING VERIFICATION WITH STUDENT 6` |

---

## 3. Configurable Parameters Awaiting Team Agreement

The following parameters must be configured via environment variables rather than hard-coded, pending final agreement:

1. **Heartbeat Staleness Thresholds:**
   - Degraded window: `STALENESS_DEGRADED_SECONDS` (default: 10.0s, pending team agreement).
   - Stale/Offline window: `STALENESS_OFFLINE_SECONDS` (default: 30.0s, pending team agreement).
2. **WebSocket Keepalive & Reconnect:**
   - Heartbeat interval: `WS_HEARTBEAT_INTERVAL_SECONDS` (default: 5.0s).
   - Reconnect backoff maximum: `WS_RECONNECT_MAX_BACKOFF_SECONDS` (default: 30.0s).
3. **Air-Gap / Operational Mode:**
   - Profile flag: `OPERATIONAL_MODE` (`offline` vs. `cloud`, default: `offline`).

---

## 4. Phase Verification Checklist

- [ ] Student 1 confirmed `hev.v1.source.health` schema and coordinate system.
- [ ] Student 2 confirmed `hev.v1.unit.event` schema and bounding box convention.
- [ ] Student 3 confirmed `hev.v1.domain.alert` schema and risk level taxonomy.
- [ ] Student 4 confirmed `hev.v1.recommendation` and `hev.v1.approval.decision` contracts.
- [ ] Student 4 confirmed operator identity and signature verification requirements.
- [ ] Student 6 confirmed NATS JetStream stream names, credentials, and port allocations.
- [ ] Student 6 confirmed offline map asset volume mount for air-gapped deployment.

