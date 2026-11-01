# Module 4: Architecture Specification

> **Service:** Central AI & Human Approval Service (Module 4)  
> **Hierarchical Level:** Tier 3 — Central / Global AI Decision Coordination  
> **Authoritative Implementation:** [`services/approval/`](file:///D:/IBM/Module%204/Module%204/services/approval)  
> **Related Document:** [REST API Documentation (`docs/API_DOCUMENTATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/API_DOCUMENTATION.md)

---

## 1. Architectural Position in the Hierarchical AI System

The hierarchical AI research project organizes intelligence across five sequential layers and an integration bus:

```
[ Tier 1: Ingestion ]    Module 1: Data Acquisition & Trusted Ingestion (Local camera / replay)
                                │ (SourceFrame / SourceHealth)
                                ▼
[ Tier 2: Edge Unit ]    Module 2: Unit AI & Local Event Production (YOLOv8, IOUTracker)
                                │ (UnitEvent)
                                ▼
[ Tier 3: Domain AI ]    Module 3: Domain Fusion & Explainable Risk (Spatiotemporal clustering)
                                │ (DomainAlert)
                                ▼
[ Tier 4: Central AI]    MODULE 4: Central AI & Human Approval Service (Proposals & Audit)
                                │ (Recommendation, CentralOperationalPicture, DecisionStatus)
                                ▼
[ Tier 5: Operational]   Module 5: God's Eye View & Operator UI (Human Approval & COP display)
                                │
[ Cross-Cutting Bus ]   Module 6: Enterprise Integration Bus (NATS JetStream & Security)
```

Module 4 sits between **Domain Fusion (Module 3)** and the **Human Command Console (Module 5)**. Its mission is to transform automated spatial domain intelligence into structured, human-governed operational courses of action while maintaining an uncompromised cryptographic audit trail.

---

## 2. The Strict Non-Execution Invariant

> **CRITICAL ARCHITECTURAL GUARANTEE:**  
> **Module 4 generates proposals only. It never executes or triggers any operational action.**

The Module 4 architecture enforces this invariant at multiple levels:

1. **No Actuation Subsystems:** The codebase contains zero actuators, zero weapon or kinetic interfaces, zero remote execution plugins, and zero shell execution tools.
2. **Benign Action Vocabulary:** Recommendations are strictly constrained to four benign operational actions defined in `AllowedAction` (`inspect area`, `verify equipment`, `request another observation`, `dismiss alert`).
3. **Mandatory Human Decision Gate:** A recommendation proposal remains in `Pending Review` status indefinitely or until its validity window expires. It can **never** transition to `Approved` without an explicit, cryptographically verifiable `ApprovalDecision` submitted by an authenticated human operator.
4. **State Machine Confinement:** The state machine (`state_machine.py`) throws `InvalidStateTransitionError` if any transition to `Approved` is attempted without a valid `ApprovalDecision` attached.

---

## 3. Component Architecture & Class Collaboration

Module 4 is designed around decoupled, single-responsibility components communicating via strongly typed dataclass contracts:

```mermaid
classDiagram
    class ApprovalServiceRunner {
        +ingest_domain_alerts(payload) EventEnvelope
        +poll_and_ingest(status_filter) list[EventEnvelope]
        +submit_approval_decision(decision_input) EventEnvelope
        +get_cop(reference_time, zone) CentralOperationalPicture
        +get_service_health() ServiceHealth
    }

    class ApprovalService {
        -storage: ApprovalStorageProtocol
        -validator: ApprovalValidator
        -audit_ledger: AuditLedger
        -invalidation_detector: InvalidationDetector
        +process_domain_alert(envelope) EventEnvelope
        +process_approval_decision(envelope) EventEnvelope
        +check_and_apply_invalidation(...) InvalidationResult
        +get_service_health() ServiceHealth
    }

    class ApprovalValidator {
        -auth_policy: ConfigurableAuthorizationPolicy
        -processed_decision_ids: set[str]
        +validate_and_apply(decision, recommendation) ValidationResult
    }

    class InvalidationDetector {
        -_history: dict
        +check_and_apply_invalidation(...) InvalidationResult
        +reinitiate_review_cycle(recommendation) Recommendation
    }

    class AuditLedger {
        -_entries: list[AuditEntry]
        +append_entry(...) AuditEntry
        +verify() AuditVerificationResult
    }

    class CentralOperationalPictureService {
        -storage: ApprovalStorageProtocol
        +get_operational_picture(...) CentralOperationalPicture
        +get_evidence_lineage(rec_id) EvidenceLineageView
    }

    class SQLiteApprovalStorage {
        -db_path: str
        +transaction() Iterator
        +save_alerts_and_recommendation(...)
        +commit_approval_decision(...)
        +record_invalidation(...)
    }

    ApprovalServiceRunner --> ApprovalService : Coordinates
    ApprovalService --> ApprovalValidator : Validates decisions
    ApprovalService --> InvalidationDetector : Detects changes
    ApprovalService --> AuditLedger : Appends audit entries
    ApprovalService --> SQLiteApprovalStorage : Persists state
    ApprovalServiceRunner --> CentralOperationalPictureService : Queries
    CentralOperationalPictureService --> SQLiteApprovalStorage : Reads immutable data
```

---

## 4. Subsystem Deep-Dive

### 4.1 Ingestion & Evidence Engine (`evidence.py`)

Module 4 binds every incoming alert to a deterministic cryptographic representation before generating proposals:

1. **Module 3 Evidence Hash Verification:** Upstream alerts from Module 3 contain an `evidence_hash`. Module 4 implements `compute_module3_evidence_hash()` using Module 3's exact canonical algorithm:
   - Sort `supporting_event_ids` and `contradicting_event_ids`.
   - Round `risk_score` and `confidence` to 4 decimal places.
   - Encode canonical JSON and compute `sha256:<64 hex chars>`.
   - Incoming alerts with altered hashes are rejected immediately.
2. **Composite Evidence Hash:** For multi-alert recommendations, `compute_evidence_hash()` binds all constituent alerts deterministically ordered by `alert_id`.
3. **Internal Recommendation Hash:** `compute_recommendation_hash()` binds proposed task, rationale, validity window, policy version, and evidence hash to guarantee recommendation immutability.

### 4.2 Deterministic Recommendation Baseline Engine (`engine.py`)

When DomainAlerts arrive, `rank_and_generate_recommendation()` computes a proposal deterministically without external random state or LLM unpredictability:

- **Risk Weights:** `CRITICAL` = 1.0, `HIGH` = 0.8, `MEDIUM` = 0.5, `LOW` = 0.2.
- **Freshness Calculation:** Normalizes the remaining window between current reference time and `valid_until` (1.0 = >1 hour remaining; 0.0 = expired).
- **Candidate Scoring:**
  - `inspect area`: $0.45 \times \text{risk} + 0.35 \times \text{conf} + 0.20 \times \text{freshness} - (0.15 \text{ if missing evidence})$.
  - `verify equipment`: $0.35 \times \text{risk} + 0.30 \times \text{conf} + 0.15 \times \text{freshness} + (0.25 \text{ if sensor anomaly})$.
  - `request another observation`: $0.30 \times \text{risk} + \min(0.40, \text{missing} \times 0.20) + \max(0, (0.75 - \text{conf}) \times 0.5) + 0.15 \times \text{freshness}$.
  - `dismiss alert`: $0.60 \times (1.0 - \text{risk}) + 0.40 \times (1.0 - \text{conf})$.
- **Deterministic Action Selection:** Highest score wins; alphabetical tiebreaker guarantees 100% reproducible proposals.

### 4.3 14-Point Decision Validation Gate (`validator.py`)

When a human operator submits an `ApprovalDecision`, `ApprovalValidator.validate_and_apply()` enforces fourteen mandatory rules:

1. Recommendation exists in memory/storage.
2. Recommendation ID in decision matches active recommendation.
3. Evidence hash in decision matches active recommendation evidence hash.
4. Operator's claimed role is authorized by `ConfigurableAuthorizationPolicy`.
5. Operator's role has sufficient risk clearance for the highest alert risk (`RISK_HIERARCHY`).
6. Recommendation has not expired (`valid_until` check).
7. Decision `signed_at` is within the recommendation validity period.
8. Decision value is strictly `APPROVED` or `REJECTED`.
9. Non-empty justification reason is supplied.
10. Replay protection: `decision_id` has never been processed before.
11. Cross-recommendation approval is blocked (Decision for Recommendation A cannot approve Recommendation B).
12. Recommendation is not in a terminal state (`Completed`, `Rejected`, `Expired`).
13. State machine validates the legality of the requested transition.
14. Transition is applied strictly through the state machine.

### 4.4 Recommendation Lifecycle State Machine (`state_machine.py`)

```mermaid
stateDiagram-v2
    [*] --> Draft : Created
    Draft --> PendingReview : Proposal Ready
    PendingReview --> Approved : Human APPROVE (Valid Gate)
    PendingReview --> Rejected : Human REJECT
    PendingReview --> Expired : Time Exceeded valid_until
    Approved --> Completed : Operation Finished
    Approved --> Invalidated : Evidence Altered / Downgraded
    Invalidated --> PendingReview : Re-initiated Review Cycle
    Rejected --> [*] : Terminal (Immutable)
    Expired --> [*] : Terminal (Immutable)
    Completed --> [*] : Terminal (Immutable)
```

- **Terminal States:** `Completed`, `Rejected`, and `Expired` are deeply immutable. Any attempt to transition out of a terminal state raises `TerminalStateError`.
- **Invalidated State:** When upstream evidence changes, `Approved` transitions to `Invalidated`. Direct re-approval is blocked; the recommendation must re-enter `Pending Review` via `reinitiate_review_cycle()`.

### 4.5 Append-Only Cryptographic Audit Ledger (`audit.py`)

Every decision attempt (accepted approvals, manual rejections, policy denials, tampered evidence attempts) appends an immutable `AuditEntry` to the ledger:

$$\text{entry\_hash} = \text{sha256}(\text{canonical}(\text{fields} + \text{prev\_audit\_hash}))$$

- **Genesis Hash:** The first entry links to `sha256:0000000000000000000000000000000000000000000000000000000000000000`.
- **Verification Engine:** `verify_audit_ledger()` replays the full ledger, verifying:
  1. Sequence continuity (no gaps or deleted entries).
  2. Hash chain links (`prev_audit_hash == entries[i-1].entry_hash`).
  3. Content integrity (recalculated hash matches stored hash).
  4. Evidence hash formatting and consistency.
  5. State transition legality per recommendation.
  6. Replay prevention across all processed decision IDs.
- **Safe Quarantine:** If `verify_audit_ledger()` detects tampering on startup, the service enters `is_quarantined = True`, reporting `UNHEALTHY` via `/health` and blocking state modifications while preserving read access.

### 4.6 SQLite Persistence Layer (`storage.py`)

Module 4 utilizes a robust, zero-dependency SQLite architecture:

- **Engine-Level Immutability Triggers:**
  ```sql
  CREATE TRIGGER prevent_audit_update BEFORE UPDATE ON audit_entries
  BEGIN SELECT RAISE(ABORT, 'audit_entries table is strictly append-only; UPDATE is prohibited.'); END;

  CREATE TRIGGER prevent_audit_delete BEFORE DELETE ON audit_entries
  BEGIN SELECT RAISE(ABORT, 'audit_entries table is strictly append-only; DELETE is prohibited.'); END;
  ```
- **Concurrency PRAGMAs:**
  - `PRAGMA foreign_keys = ON;` (Referential integrity enforced).
  - `PRAGMA journal_mode = WAL;` (Write-Ahead Logging permits concurrent readers during writes).
  - `PRAGMA synchronous = FULL;` (Zero corruption on OS power loss).
- **Explicit ACID Transactions:** Every decision commit uses `BEGIN IMMEDIATE;`, atomically updating recommendation state, recording approval decision, logging processed decision ID, and appending audit entry in a single transaction.

### 4.7 Central Operational Picture (COP) Read Model (`cop.py`)

The COP engine consolidates stored entities into deeply immutable, queryable operational snapshots:

- **Deep Immutability:** All collections are immutable Python `tuple` instances; all mappings use `types.MappingProxyType`. Callers cannot mutate returned operational pictures.
- **Multi-Zone Aggregation:** Aggregates alerts, maximum risk scores, active counts, and participating cameras grouped by operational zone (e.g. `zone_compressor_alpha`).
- **Cryptographic Evidence Lineage:** Reconstructs the exact chain of custody for any recommendation:
  $$\text{UnitEvent (M2)} \longrightarrow \text{DomainAlert (M3)} \longrightarrow \text{Recommendation (M4)} \longrightarrow \text{ApprovalDecision (M5)}$$
  Verifies that recomputing the hash over constituent alerts matches `recommendation.evidence_hash`.

---

## 5. Security & Authentication Architecture

Module 4 separates **transport security** from **operator identity**:

1. **Transport Ingress Security:** Constant-time Bearer token comparison (`secrets.compare_digest`) protects HTTP entrypoints.
2. **Domain Authorization Policy (`auth.py`):** Configurable RBAC policy evaluating:
   - `can_approve` and `can_reject` flags.
   - `allowed_tasks` restrictions.
   - `max_risk_level` clearance against `RISK_HIERARCHY`:
     $$\text{CRITICAL (4)} > \text{HIGH (3)} > \text{MEDIUM (2)} > \text{LOW (1)}$$
3. **Stream Draining Protection:** Inbound HTTP streams are fully drained before authentication rejections to prevent socket reset errors (`WinError 10053`) on Windows platforms.

---

## 6. End-to-End Lifecycle Data Flow

```mermaid
sequenceDiagram
    autonumber
    actor Sensor as Module 3 (Domain Fusion)
    participant Runner as ApprovalHttpServer (runner.py)
    participant Service as ApprovalService (service.py)
    participant Engine as RecommendationEngine (engine.py)
    participant Storage as SQLite Storage (storage.py)
    actor Operator as Module 5 (Human Operator)

    Sensor->>Runner: POST /alerts/domain (DomainAlert JSON)
    Runner->>Service: process_domain_alert(DomainAlert)
    Service->>Service: verify_module3_evidence_hash()
    Service->>Engine: rank_and_generate_recommendation()
    Engine-->>Service: Recommendation (Pending Review)
    Service->>Storage: save_alerts_and_recommendation() (Atomic WAL)
    Service-->>Runner: EventEnvelope(Recommendation)
    Runner-->>Sensor: HTTP 200 OK (EventEnvelope)

    Operator->>Runner: GET /cop (Operational Picture Query)
    Runner->>Storage: Read active alerts & pending recs
    Storage-->>Runner: Immutable COP snapshot
    Runner-->>Operator: HTTP 200 OK (COP JSON)

    Operator->>Runner: POST /decisions (ApprovalDecision JSON)
    Runner->>Service: process_approval_decision(EventEnvelope)
    Service->>Service: 14-Point Validation Gate
    Service->>Service: State Machine (Pending Review -> Approved)
    Service->>Service: AuditLedger.append_entry() (SHA-256 Chained)
    Service->>Storage: commit_approval_decision() (ACID Commit)
    Service-->>Runner: EventEnvelope(DecisionStatus)
    Runner-->>Operator: HTTP 200 OK (DecisionStatus + audit_ref)
```
