# Module 4: Storage and Persistence Specification

> **Service:** Central AI & Human Approval Service  
> **Authoritative Implementation:** [`services/approval/storage.py`](file:///D:/IBM/Module%204/Module%204/services/approval/storage.py)  
> **Related Document:** [Architecture Specification (`docs/ARCHITECTURE.md`)](file:///D:/IBM/Module%204/Module%204/docs/ARCHITECTURE.md)

---

## 1. Storage Architecture Overview

Module 4 utilizes a decoupled, protocol-driven persistence layer that abstracts data storage behind [`ApprovalStorageProtocol`](file:///D:/IBM/Module%204/Module%204/services/approval/storage.py#L32-L139). This abstraction enables production deployments to run on a robust SQLite engine while lightweight unit test suites can use an in-memory test double without altering business logic.

```
+-------------------------------------------------------------+
|                  ApprovalStorageProtocol                     |
+-------------------------------------------------------------+
                               ▲
                               │
            +------------------+------------------+
            │                                     │
+-----------------------+             +-----------------------+
|  SQLiteApprovalStorage|             |InMemoryApprovalStorage|
|  - WAL Journaling     |             | - Ephemeral dicts     |
|  - Engine Triggers    |             | - Zero disk I/O       |
|  - ACID Transactions  |             | - Unit test double    |
+-----------------------+             +-----------------------+
```

---

## 2. Storage Protocols & Implementations

### 2.1 `ApprovalStorageProtocol`
The storage interface enforces strict separation between database management and approval orchestration. Key protocol operations include:
- `initialize()`: Sets up tables, indexes, and engine-level triggers.
- `save_alerts_and_recommendation(alerts, recommendation, received_at)`: Atomically upserts domain alerts and links them to a recommendation.
- `commit_approval_decision(decision, updated_recommendation, audit_entry, is_accepted, received_at)`: Atomically applies state transitions, records decisions, updates processed decision IDs, and appends to the audit ledger.
- `record_invalidation(invalidation_record, updated_recommendation, audit_entry)`: Atomically records invalidation history, updates recommendation status to `Invalidated`, and writes an audit entry.
- `get_audit_entries()` / `get_last_audit_entry()`: Retrieves the sequence-ordered immutable audit ledger.
- `load_processed_decision_ids()`: Restores processed decision identifiers to prevent replay attacks across application restarts.

### 2.2 `InMemoryApprovalStorage`
An ephemeral implementation backed by native Python dictionaries and lists. Used in legacy unit tests and fast sandbox evaluations. Does not write to disk.

### 2.3 `SQLiteApprovalStorage`
The production-grade persistence engine. It executes all DDL and DML operations against a local SQLite database (`data/approval_service.db` by default) with full ACID compliance and write-ahead logging.

---

## 3. Relational Schema Reference (Seven Tables)

SQLite schema definitions are initialized in `storage.py` via `executescript()`. The schema consists of **seven relational tables**:

```mermaid
erDiagram
    domain_alerts ||--o{ recommendation_alerts : "linked in"
    recommendations ||--|{ recommendation_alerts : "composed of"
    recommendations ||--o{ approval_decisions : "evaluated by"
    recommendations ||--o{ invalidation_history : "tracks changes"
    recommendations ||--o{ audit_entries : "audited under"
    processed_decisions ||--|| approval_decisions : "deduplicates"

    domain_alerts {
        TEXT alert_id PK
        TEXT upstream_evidence_hash
        TEXT risk_level
        REAL risk_score
        REAL confidence
        TEXT status
        TEXT valid_until
        TEXT created_at
        TEXT received_at
        TEXT payload_json
    }

    recommendations {
        TEXT recommendation_id PK
        TEXT proposed_task
        TEXT status
        TEXT evidence_hash
        TEXT policy_version
        TEXT valid_until
        TEXT created_at
        TEXT rationale
        TEXT upstream_hashes_json
        TEXT payload_json
    }

    recommendation_alerts {
        TEXT recommendation_id PK, FK
        TEXT alert_id PK, FK
    }

    approval_decisions {
        TEXT decision_id PK
        TEXT recommendation_id FK
        TEXT operator_id
        TEXT role
        TEXT decision
        TEXT reason
        TEXT evidence_hash
        TEXT signed_at
        TEXT received_at
        TEXT payload_json
    }

    audit_entries {
        INTEGER sequence_number PK
        TEXT operator_id
        TEXT role
        TEXT decision
        TEXT timestamp
        TEXT recommendation_id
        TEXT decision_id
        TEXT evidence_hash
        TEXT state_transition
        TEXT reason
        TEXT prev_audit_hash
        TEXT entry_hash UK
        TEXT payload_json
    }

    invalidation_history {
        INTEGER id PK
        TEXT recommendation_id FK
        TEXT invalidation_reason
        TEXT invalidated_at
        TEXT original_evidence_hash
        TEXT new_evidence_hash
        TEXT original_recommendation_hash
        TEXT new_recommendation_hash
        TEXT previous_approval_json
    }

    processed_decisions {
        TEXT decision_id PK
        TEXT recommendation_id
        TEXT processed_at
        TEXT outcome
    }
```

### 3.1 `domain_alerts`
Stores upstream alerts ingested from Module 3.
- `alert_id` (TEXT, PRIMARY KEY): Unique alert identifier (UUID or string).
- `upstream_evidence_hash` (TEXT): Canonical hash computed by Module 3.
- `risk_level` (TEXT, NOT NULL): Risk classification (`LOW`, `MEDIUM`, `HIGH`, `CRITICAL`).
- `risk_score` (REAL): Upstream numeric risk score [0.0, 1.0].
- `confidence` (REAL, NOT NULL): Spatial evidence confidence [0.0, 1.0].
- `status` (TEXT, NOT NULL, DEFAULT `'ACTIVE'`): State (`ACTIVE`, `DOWNGRADED`, `SUPERSEDED`, `EXPIRED`, `INVALIDATED`).
- `valid_until` (TEXT, NOT NULL): ISO-8601 validity expiration timestamp.
- `created_at` (TEXT): Upstream creation timestamp.
- `received_at` (TEXT, NOT NULL): Ingestion timestamp.
- `payload_json` (TEXT, NOT NULL): Complete raw JSON object preserving extended fields.
- **Indexes:** `idx_domain_alerts_status`, `idx_domain_alerts_valid_until`.

### 3.2 `recommendations`
Stores generated recommendation proposals.
- `recommendation_id` (TEXT, PRIMARY KEY): e.g. `REC-4A2B8F1C3E5D`.
- `proposed_task` (TEXT, NOT NULL): Benign proposed action.
- `status` (TEXT, NOT NULL): Lifecycle state (`Draft`, `Pending Review`, `Approved`, `Rejected`, `Expired`, `Invalidated`, `Completed`).
- `evidence_hash` (TEXT, NOT NULL): Canonical composite evidence hash.
- `policy_version` (TEXT, NOT NULL): Active policy version (e.g. `1.0.0`).
- `valid_until` (TEXT, NOT NULL): Earliest constituent alert expiration.
- `created_at` (TEXT, NOT NULL): Generation timestamp.
- `rationale` (TEXT, NOT NULL): Human-readable decision justification.
- `upstream_hashes_json` (TEXT, NOT NULL): JSON array of constituent alert hashes.
- `payload_json` (TEXT, NOT NULL): Complete serialized `Recommendation` dataclass.
- **Indexes:** `idx_recommendations_status`, `idx_recommendations_evidence_hash`.

### 3.3 `recommendation_alerts` (Junction Table)
Maintains many-to-many relationship between recommendations and constituent alerts.
- `recommendation_id` (TEXT, NOT NULL, FK -> `recommendations.recommendation_id` ON DELETE CASCADE).
- `alert_id` (TEXT, NOT NULL, FK -> `domain_alerts.alert_id` ON DELETE RESTRICT).
- **Primary Key:** `(recommendation_id, alert_id)`.

### 3.4 `approval_decisions`
Stores accepted human operator decisions.
- `decision_id` (TEXT, PRIMARY KEY): e.g. `DEC-2026-001`.
- `recommendation_id` (TEXT, NOT NULL, FK -> `recommendations.recommendation_id` ON DELETE RESTRICT).
- `operator_id` (TEXT, NOT NULL): Human operator identifier.
- `role` (TEXT, NOT NULL): Operator's role (e.g. `AUTHORIZED_OPERATOR`).
- `decision` (TEXT, NOT NULL): `APPROVED` or `REJECTED`.
- `reason` (TEXT, NOT NULL): Required justification text.
- `evidence_hash` (TEXT, NOT NULL): Evidence hash at the time of signing.
- `signed_at` (TEXT, NOT NULL): ISO-8601 signature timestamp.
- `received_at` (TEXT, NOT NULL): Module 4 ingestion timestamp.
- `payload_json` (TEXT, NOT NULL): Complete serialized decision payload.
- **Index:** `idx_approval_decisions_rec_id`.

### 3.5 `audit_entries` (Append-Only Ledger)
Maintains the cryptographic SHA-256 hash-chained audit trail.
- `sequence_number` (INTEGER, PRIMARY KEY): Strictly increasing 1-based index (1, 2, 3...).
- `operator_id` (TEXT, NOT NULL): Operator ID or `SYSTEM`.
- `role` (TEXT, NOT NULL): Operator role.
- `decision` (TEXT, NOT NULL): Outcome decision (`APPROVED`, `REJECTED`, `INVALIDATED`, `*_REJECTED`).
- `timestamp` (TEXT, NOT NULL): ISO-8601 event timestamp.
- `recommendation_id` (TEXT, NOT NULL): Target recommendation.
- `decision_id` (TEXT, NOT NULL): Ingress decision ID.
- `evidence_hash` (TEXT, NOT NULL): Active evidence hash.
- `state_transition` (TEXT, NOT NULL): Transition string (e.g. `Pending Review -> Approved`).
- `reason` (TEXT, NOT NULL): Audit rationale or rejection reason.
- `prev_audit_hash` (TEXT, NOT NULL): SHA-256 hash of previous entry (or genesis hash).
- `entry_hash` (TEXT, NOT NULL, UNIQUE): SHA-256 hash of this entry.
- `payload_json` (TEXT, NOT NULL): Serialized `AuditEntry` payload.
- **Indexes:** `idx_audit_entries_rec_id`, `idx_audit_entries_entry_hash`.

### 3.6 `invalidation_history`
Preserves historical approval metadata when an approved recommendation is invalidated.
- `id` (INTEGER, PRIMARY KEY AUTOINCREMENT): Surrogate sequence key.
- `recommendation_id` (TEXT, NOT NULL, FK -> `recommendations.recommendation_id` ON DELETE RESTRICT).
- `invalidation_reason` (TEXT, NOT NULL): Reason for invalidation (e.g. evidence changed, validity expired).
- `invalidated_at` (TEXT, NOT NULL): ISO-8601 invalidation timestamp.
- `original_evidence_hash` (TEXT, NOT NULL): Evidence hash when originally approved.
- `new_evidence_hash` (TEXT): New altered evidence hash.
- `original_recommendation_hash` (TEXT, NOT NULL): Internal proposal hash when approved.
- `new_recommendation_hash` (TEXT, NOT NULL): New proposal hash.
- `previous_approval_json` (TEXT, NOT NULL): Complete preserved `ApprovalDecision` JSON.
- **Index:** `idx_invalidation_rec_id`.

### 3.7 `processed_decisions` (Replay Prevention)
Enforces idempotency and prevents decision replay across application restarts.
- `decision_id` (TEXT, PRIMARY KEY): Unique decision identifier.
- `recommendation_id` (TEXT, NOT NULL): Associated recommendation.
- `processed_at` (TEXT, NOT NULL): Ingestion timestamp.
- `outcome` (TEXT, NOT NULL): `ACCEPTED` or `REJECTED_ATTEMPT`.

---

## 4. Engine-Level Immutability Triggers

To prevent administrative or SQL injection attacks from tampering with the audit ledger, `SQLiteApprovalStorage.initialize()` installs engine-level triggers on `audit_entries`:

```sql
CREATE TRIGGER IF NOT EXISTS prevent_audit_update
BEFORE UPDATE ON audit_entries
BEGIN
    SELECT RAISE(ABORT, 'audit_entries table is strictly append-only; UPDATE is prohibited.');
END;

CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
BEFORE DELETE ON audit_entries
BEGIN
    SELECT RAISE(ABORT, 'audit_entries table is strictly append-only; DELETE is prohibited.');
END;
```

Any attempt to execute an `UPDATE` or `DELETE` statement against `audit_entries` aborts immediately with an explicit error, even if executed by administrative database connections.

---

## 5. Concurrency & Transaction Management

Module 4 utilizes SQLite's Write-Ahead Logging (WAL) architecture for concurrent read and write operations:

```sql
PRAGMA foreign_keys = ON;
PRAGMA journal_mode = WAL;
PRAGMA synchronous = FULL;
```

### 5.1 Concurrency Invariants
- **Concurrent Non-Blocking Readers:** Readers querying the Central Operational Picture (`GET /cop`) or health (`GET /health`) read from the WAL snapshot and never block or get blocked by incoming approval writes.
- **Immediate Write Transactions:** All state-modifying operations wrap SQL statements inside `BEGIN IMMEDIATE;` via `storage.transaction()`. This acquires an immediate reserved lock, preventing deadlocks (`SQLITE_BUSY`) among competing writer threads.
- **Thread Safety:** The database connection is guarded by an internal reentrant lock (`threading.RLock`) in addition to SQLite's native WAL file locks.

### 5.2 Atomic State Transitions & Rollback
In `commit_approval_decision()`:
1. `processed_decisions` inserts `decision_id` (fails on replay duplicate PK).
2. Concurrency check validates `recommendation.status == 'Pending Review'` (fails if competing worker already approved).
3. Recommendation state is updated to `Approved` or `Rejected`.
4. `approval_decisions` records the decision details.
5. `audit_entries` appends the cryptographic audit record.
6. If any step fails or an exception occurs, `ROLLBACK;` is executed, in-memory state is reverted, and the database remains completely pristine.

### 5.3 State Preservation on Duplicate Re-Ingestion
When duplicate or updated alerts arrive for an existing recommendation:
- If recommendation status is `Pending Review`, `valid_until` and metadata are updated.
- If recommendation status is in any terminal or advanced state (`Approved`, `Rejected`, `Completed`, `Expired`, `Invalidated`), **the status is never overwritten or reset to Pending Review**.

---

## 6. Restart Recovery & Audit Quarantine

When `ApprovalService` initializes:

1. **State Hydration:**
   - Loads all stored recommendations, constituent alerts, and active approvals.
   - Restores the invalidation history into `InvalidationDetector`.
   - Hydrates `processed_decision_ids` into the validator memory pool to guarantee zero replay vulnerabilities across process restarts.
2. **Cryptographic Audit Ledger Verification:**
   - Calls `verify_audit_ledger(stored_entries)`.
   - Validates sequence numbering (1 to N without gaps).
   - Validates previous hash links from genesis (`prev_audit_hash == entries[i-1].entry_hash`).
   - Recalculates canonical SHA-256 digests for every entry.
   - Verifies state transitions and evidence format.
3. **Quarantine Handling (`safe_quarantine`):**
   - If audit verification passes: Service enters normal `OPERATIONAL` status.
   - If audit verification fails:
     - When `safe_quarantine=False`: Raises `AuditIntegrityError` and terminates process.
     - When `safe_quarantine=True`: Sets `is_quarantined = True`, reports `UNHEALTHY` on `GET /health`, reports `QUARANTINED` in COP queries, and refuses all subsequent state-changing write operations.

---

## 7. Backup and Maintenance Considerations

1. **WAL Checkpointing:** Periodic checkpointing commits WAL pages to the primary `.db` file. Clean shutdown via `server.stop()` automatically closes connections and flushes the WAL log.
2. **Safe Backups:** Because the database runs in WAL mode, do not perform raw file copies while the service is active. Use SQLite's online backup API or execute:
   ```powershell
   sqlite3 "data/approval_service.db" ".backup 'data/backup_approval_service.db'"
   ```
3. **Single Database File:** The entire system state (alerts, proposals, decisions, audit logs, and replay caches) is self-contained within `data/approval_service.db`, ensuring straightforward archiving and air-gapped transport.
