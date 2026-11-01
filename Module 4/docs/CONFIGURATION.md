# Module 4: Configuration Reference

> **Service:** Central AI & Human Approval Service  
> **Authoritative Root:** `D:\IBM\Module 4\Module 4`  
> **Related Document:** [Security & Authentication Guide (`docs/SECURITY_AND_AUTHENTICATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/SECURITY_AND_AUTHENTICATION.md)

---

## 1. Overview of Configuration Architecture

Module 4 utilizes a layered configuration model:

1. **Environment Variables:** Controls service transport security, API tokens, read route protection, and module import paths.
2. **Service Constructor Parameters:** Controls persistent storage engines, policy versioning, service identities, and startup quarantine behaviors.
3. **Pluggable Policy Objects:** Controls domain Role-Based Access Control (RBAC) and resource constraints.

---

## 2. Environment Variables Reference

The following environment variables are recognized and evaluated directly by the codebase:

| Variable Name | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| **`MODULE4_API_KEY`** | String | `None` (Disabled) | Primary Bearer token secret for service-level HTTP authentication. When set, all state-changing `POST` endpoints require `Authorization: Bearer <token>`. |
| **`MODULE4_BEARER_TOKEN`** | String | `None` (Disabled) | Alternative alias for `MODULE4_API_KEY`. Evaluated as fallback if `MODULE4_API_KEY` is not present. |
| **`MODULE4_PROTECT_READS`**| String | `""` (`False`) | When set to `"1"`, `"true"`, or `"yes"` (case-insensitive), extends Bearer token authentication to read endpoints (`/cop`, `/operational-picture`, `/recommendations`). |
| **`PYTHONPATH`** | String | N/A | Must include `D:\IBM\Module 4\Module 4` so Python can resolve absolute imports (`from services.approval...`). |

### Setting Environment Variables in PowerShell

```powershell
# Set service bearer token
$env:MODULE4_API_KEY = "example-air-gapped-secret-key"

# Enable read route protection (sensitive COP protection)
$env:MODULE4_PROTECT_READS = "true"

# Configure package root
$env:PYTHONPATH = "D:\IBM\Module 4\Module 4"
```

### Authentication Behavior Matrix

| Authentication Setting | Public Routes (`GET /health`, `OPTIONS`) | Read Routes (`GET /cop`, `GET /recommendations`) | State-Changing Routes (`POST /alerts/*`, `POST /decisions/*`, `POST /poll/*`) |
| :--- | :--- | :--- | :--- |
| **No Token Set** *(Default)* | Public (HTTP 200) | Public (HTTP 200) | Public (HTTP 200) |
| **`MODULE4_API_KEY` Set** | Public (HTTP 200) | Public (HTTP 200) | **Requires Bearer** (HTTP 401 if missing/invalid) |
| **`MODULE4_PROTECT_READS=true`** | Public (HTTP 200) | **Requires Bearer** (HTTP 401 if missing/invalid) | **Requires Bearer** (HTTP 401 if missing/invalid) |

---

## 3. Storage Layer Configuration

Configured during instantiation of [`SQLiteApprovalStorage`](file:///D:/IBM/Module%204/Module%204/services/approval/storage.py):

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| **`db_path`** | `str` or `Path` | `"data/approval_service.db"` | Path to the SQLite database file on disk. Passing `":memory:"` creates an ephemeral SQLite database. |

### Automatic SQLite PRAGMAs

When `SQLiteApprovalStorage` is initialized, it automatically configures SQLite engine PRAGMAs:

```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
```

- **`foreign_keys = ON`:** Guarantees relational integrity across alert junctions, decisions, and recommendations.
- **`journal_mode = WAL`:** Write-Ahead Logging allows readers to access the Central Operational Picture concurrently while writes are occurring without database locks.
- **`synchronous = FULL`:** Enforces complete disk synchronization on commit, guaranteeing crash consistency for the audit ledger.

---

## 4. Service Coordinator Parameters (`ApprovalService`)

Configured when instantiating [`ApprovalService`](file:///D:/IBM/Module%204/Module%204/services/approval/service.py):

```python
from services.approval.service import ApprovalService
from services.approval.storage import SQLiteApprovalStorage

service = ApprovalService(
    storage=SQLiteApprovalStorage(db_path="data/approval_service.db"),
    safe_quarantine=True,
    policy_version="1.0.0",
    producer_id="module-4-approval-service"
)
```

| Parameter | Type | Default | Description |
| :--- | :--- | :--- | :--- |
| **`storage`** | `ApprovalStorageProtocol` | `InMemoryApprovalStorage()` | Storage backend instance (`SQLiteApprovalStorage` or `InMemoryApprovalStorage`). |
| **`safe_quarantine`** | `bool` | `False` | Safe quarantine mode on audit integrity failure (detailed below). |
| **`policy_version`** | `str` | `"1.0.0"` | Policy version string attached to generated recommendations. |
| **`producer_id`** | `str` | `"module-4-approval-service"` | Service identifier populated in event envelopes and `ServiceHealth`. |
| **`constraints`** | `ResourceConstraints` | `ResourceConstraints()` | Prototype resource limits and task enablement. |

---

## 5. Safe Quarantine Behavior

Module 4 includes an automated cryptographic tamper-detection safeguard on startup (`_recover_state()`):

1. **When `safe_quarantine = False` (Strict Fail-Stop):**
   - If `verify_audit_ledger()` detects sequence gaps, broken hash links, or content modification in the database on startup, the service raises an unhandled `AuditIntegrityError` and crashes immediately.
2. **When `safe_quarantine = True` (Air-Gapped Resilient Quarantine):**
   - If tampering or corruption is detected, the service catches the error and activates quarantine mode (`self.is_quarantined = True`).
   - The service remains online so operators can query status.
   - `GET /health` reports state `UNHEALTHY` with detailed error messages in `details.quarantine_reason`.
   - `GET /cop` reports `system_status: "QUARANTINED"`.
   - All state-changing methods (`process_domain_alert`, `process_approval_decision`, `check_and_apply_invalidation`) immediately raise `AuditIntegrityError`, blocking state modifications until manual review.

---

## 6. Resource Constraints Configuration (`engine.py`)

Controls the candidate actions available to the recommendation ranking engine:

```python
from services.approval.engine import ResourceConstraints

constraints = ResourceConstraints(
    allow_inspect_area=True,          # Enables candidate action 'inspect area'
    allow_verify_equipment=True,       # Enables candidate action 'verify equipment'
    allow_request_observation=True,   # Enables candidate action 'request another observation'
    max_active_inspections=5          # Upper threshold for active inspection actions
)
```

If a constraint flag is disabled (`False`), the engine sets the candidate action score to `0.0`, preventing that action from being proposed.

---

## 7. Role-Based Access Control (RBAC) Configuration (`auth.py`)

Configured via `ConfigurableAuthorizationPolicy`:

```python
from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission

policy = ConfigurableAuthorizationPolicy(
    role_permissions={
        "COMMANDING_OFFICER": RolePermission(
            can_approve=True,
            can_reject=True,
            allowed_tasks=None,         # None means all 4 benign actions are permitted
            max_risk_level="CRITICAL"   # Permitted to approve up to CRITICAL risk
        ),
        "DUTY_OPERATOR": RolePermission(
            can_approve=True,
            can_reject=True,
            allowed_tasks={"inspect area", "verify equipment", "request another observation"},
            max_risk_level="HIGH"       # Cannot approve CRITICAL alerts
        ),
        "READ_ONLY_OBSERVER": RolePermission(
            can_approve=False,          # Cannot approve
            can_reject=False,           # Cannot reject
            allowed_tasks=set(),
            max_risk_level="LOW"
        )
    },
    default_allow=False  # Rejects unknown roles with UNAUTHORIZED_ROLE error
)
```

### Authoritative Risk Hierarchy

The authorization engine evaluates `max_risk_level` against the authoritative four-tier risk ranking:

| Risk Level | Numeric Rank | Description |
| :--- | :---: | :--- |
| **`CRITICAL`** | 4 | Highest severity threats; requires commanding authorization. |
| **`HIGH`** | 3 | Elevated threat detections. |
| **`MEDIUM`** | 2 | Moderate risk observations. |
| **`LOW`** | 1 | Minimal risk baseline events. |

If an alert has risk level `HIGH` and the operator's role has `max_risk_level="MEDIUM"`, the decision is denied by the 14-point validation gate, logged as a failed attempt, and audited.

---

## 8. Safe Configuration Template (`.env.example`)

A clean, safe `.env.example` template for Module 4 configuration:

```bash
# ==============================================================================
# Module 4: Central AI & Human Approval Service Configuration
# ==============================================================================

# Service-Level Bearer Token (Keep secret; do not commit actual values)
MODULE4_API_KEY=replace-with-secure-service-token

# Read Endpoint Protection (Set to true to protect /cop and /recommendations)
MODULE4_PROTECT_READS=false

# Service Identity Metadata
MODULE4_SERVICE_ID=module-4-approval-service
MODULE4_POLICY_VERSION=1.0.0

# Database Storage Location
MODULE4_DB_PATH=data/approval_service.db

# Upstream Module 3 Fusion Service
MODULE3_BASE_URL=http://localhost:8003
MODULE3_TIMEOUT_SECONDS=5.0
```
