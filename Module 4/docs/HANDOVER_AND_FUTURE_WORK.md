# Module 4: Handover and Future Work Documentation

> **Service:** Central AI & Human Approval Service  
> **Hierarchical Level:** Tier 3 — Global / Central Decision Coordination  
> **Authoritative Root:** `D:\IBM\Module 4\Module 4`  
> **Status:** **PHASE 7 VERIFIED & COMPLETE**  
> **Target Audience:** Incoming Maintainers, Module 5 (Operator UI), and Module 6 (Integration Bus)

---

## 1. Module 4 Purpose, Boundaries & Current Status

### 1.1 Purpose
Module 4 functions as the central operational decision coordinator and cryptographic audit authority for the hierarchical AI system. It converts automated spatial threat intelligence from Module 3 into deterministic, human-governed operational courses of action.

### 1.2 Core Architectural Boundaries
1. **Strict Non-Execution Invariant:** Module 4 outputs non-executable recommendations (`Recommendation`) proposing four benign actions (`inspect area`, `verify equipment`, `request another observation`, `dismiss alert`). It contains **zero** physical actuators, weapon interfaces, or direct operational dispatch plugins.
2. **Mandatory Human Decision Gate:** Recommendations can never transition to `Approved` without an explicit, valid human `ApprovalDecision`.
3. **Cryptographic Traceability:** All decision attempts are committed to an append-only, SHA-256 hash-chained audit ledger protected by SQLite engine triggers.

### 1.3 Implementation Status
- **Core Implementation:** 100% complete and operational in [`services/approval/`](file:///D:/IBM/Module%204/Module%204/services/approval).
- **Automated Regression Suite:** **204 / 204 tests passing** (+12 subtests passing in 16.75s) across 15 test files.
- **Performance Evaluation:** All 5 benchmark scenarios evaluated and recorded across **3,021 raw operation records** in [`benchmark_raw.csv`](file:///D:/IBM/Module%204/Module%204/benchmark_raw.csv) and [`benchmark_summary.json`](file:///D:/IBM/Module%204/Module%204/benchmark_summary.json).
- **Documentation Suite:** 14 technical documents covering architecture, APIs, setup, startup, configuration, storage, workflows, security, integration, tests, benchmarks, troubleshooting, and handover.

---

## 2. Directory Layout & Key Deliverables

```text
D:\IBM\Module 4\Module 4\
├── README.md                                # Master project documentation & quickstart
├── benchmark_raw.csv                        # Authoritative raw benchmark data (3,021 records)
├── benchmark_summary.json                   # Machine-readable summary metrics JSON
├── docs/                                    # Technical documentation suite
│   ├── API_DOCUMENTATION.md                 # Complete HTTP REST API reference
│   ├── ARCHITECTURE.md                      # Detailed architectural design & Mermaid diagrams
│   ├── SETUP_AND_INSTALLATION.md            # Environment prerequisites, venv, and PYTHONPATH
│   ├── STARTUP_AND_SHUTDOWN.md              # Startup procedures, server execution, health checks
│   ├── CONFIGURATION.md                     # Env vars, RBAC options, safe quarantine
│   ├── STORAGE_AND_PERSISTENCE.md           # 7-table schema, immutability triggers, WAL PRAGMAs
│   ├── APPROVAL_WORKFLOW.md                 # State machine diagram, 14-point gate, invalidation
│   ├── SECURITY_AND_AUTHENTICATION.md       # Bearer token auth, constant-time compare, RBAC
│   ├── MODULE3_INTEGRATION.md               # Contract alignment, evidence hash, live polling
│   ├── TEST_DOCUMENTATION.md                # 204 test catalog, execution guide, categories
│   ├── BENCHMARK_REPORT.md                  # Comprehensive 5-scenario evaluation report
│   ├── TROUBLESHOOTING_AND_LIMITATIONS.md   # Failure modes, diagnostics, system bounds
│   └── HANDOVER_AND_FUTURE_WORK.md          # Handover notes for Modules 5 & 6, roadmap (this file)
└── services/
    └── approval/                            # Authoritative Python implementation
        ├── audit.py                         # Append-only SHA-256 audit ledger and verification
        ├── auth.py                          # Configurable RBAC policy and risk clearance hierarchy
        ├── contracts.py                     # Strongly typed data contracts and serializers
        ├── cop.py                           # Central Operational Picture (COP) query service
        ├── demo.py                          # 6-scenario in-memory demonstration runner
        ├── engine.py                        # Deterministic recommendation baseline ranking engine
        ├── evidence.py                      # Canonical evidence hashing and Module 3 verification
        ├── invalidation.py                  # Dynamic invalidation detector and review re-initiator
        ├── runner.py                        # HTTP REST API server, request handlers, and M3 client
        ├── service.py                       # ApprovalService coordinator and state orchestrator
        ├── state_machine.py                 # Recommendation lifecycle state machine
        ├── storage.py                       # SQLite persistence (WAL mode, triggers, ACID transactions)
        ├── validator.py                     # 14-point human approval validation gate
        ├── benchmarks/                      # Performance benchmarking framework
        │   └── reports/                     # Preserved duplicate benchmark artifacts
        └── tests/                           # 15 automated test suites
```

---

## 3. Quick Reference: Running & Testing Module 4

```powershell
# 1. Set environment
cd "D:\IBM\Module 4\Module 4"
$env:PYTHONPATH = "D:\IBM\Module 4\Module 4"

# 2. Run standalone demonstration (zero external dependencies)
python services/approval/demo.py

# 3. Run full automated test suite (204 passing tests)
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests -v

# 4. Start HTTP REST API server (port 8004)
python -c "from services.approval.runner import ApprovalHttpServer, ApprovalServiceRunner; runner = ApprovalServiceRunner(); server = ApprovalHttpServer(runner, port=8004); server.start(); print('Server running at http://127.0.0.1:8004...'); import time; (lambda: [time.sleep(1) for _ in iter(int, 1)])()"

# 5. Check service health
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/health" | ConvertTo-Json -Depth 4
```

---

## 4. Downstream Interface Handover Notes

Module 4 exposes standardized interfaces designed for consumption by downstream modules:

### 4.1 Handover to Student 5: Module 5 (God's Eye View & Operator UI)

Module 5 provides the tactical common operational picture display and human decision interface. Module 4 exposes three primary endpoints for Module 5 integration:

1. **Querying Situational Awareness (`GET /cop` or `GET /cop/envelope`):**
   - Polls or queries the Central Operational Picture snapshot.
   - Provides multi-zone threat summaries (`zones`), active alerts (`active_alerts`), pending recommendations (`pending_recommendations`), approved actions (`approved_recommendations`), and recent activity timeline (`recent_activity`).
   - Supports query parameters `?reference_time=<ISO8601>` (for deterministic replay) and `?zone=<ZONE_ID>` (for spatial filtering).
2. **Inspecting Recommendation Lineage (`GET /recommendations/{id}`):**
   - Retrieves the full recommendation payload and its cryptographic `evidence_lineage` tree.
   - Enables Module 5 to visually trace an alert back to its parent `UnitEvent` IDs and contributing cameras.
3. **Submitting Human Operator Decisions (`POST /decisions` or `POST /decisions/approval`):**
   - Submits human decisions (`APPROVED` or `REJECTED`).
   - **Handover Requirement for Module 5:** Module 5 must authenticate the human operator and supply the operator's claimed `operator_id`, `role`, and mandatory justification `reason` in the decision payload.
   - If `MODULE4_API_KEY` is configured, Module 5 backend must include `Authorization: Bearer <token>`.

### 4.2 Handover to Student 6: Module 6 (Enterprise Integration Bus & NATS)

Module 6 manages enterprise NATS JetStream messaging, health monitoring aggregation, and software supply chain assurance (SBOM):

1. **Standardized Health Monitoring (`GET /health`):**
   - Returns a `ServiceHealth` JSON payload strictly compliant with `service_health.schema.json`.
   - Exposes `state` (`HEALTHY` or `UNHEALTHY`), `uptime_seconds`, `quarantined` boolean, and entity counts.
   - Module 6's health monitoring daemon can scrape `http://127.0.0.1:8004/health` at regular intervals without credentials.
2. **Canonical Event Envelopes (`EventEnvelope`):**
   - Module 4 encapsulates outgoing recommendations and decision statuses using the project-wide `EventEnvelope` structure (RFC 4122 UUID `message_id`, `run_id`, `correlation_id`, `causation_id`).
   - These envelopes are immediately serializable and ready for publishing onto NATS JetStream topics (e.g. `hev.v1.recommendation`, `hev.v1.decision.status`).
3. **Pending Bus Integration:**
   - Native NATS JetStream subscription (consuming `hev.v1.domain.alert` directly from NATS instead of HTTP polling) is pending Module 6 deployment.

---

## 5. Outstanding Integration Dependencies

The following integrations are pending external module deployment:

| Integration Dependency | Status | Architectural Owner | Next Steps / Notes |
| :--- | :---: | :--- | :--- |
| **Module 3 HTTP Polling** | **Verified** | Module 3 & Module 4 | Functional over HTTP loopback; verified with synthetic fixtures. |
| **Module 5 UI REST Consumption** | **Pending** | Module 5 (Student 5) | Module 4 endpoints (`/cop`, `/decisions`) are ready for Module 5 frontend/backend integration. |
| **Module 6 NATS JetStream Bus** | **Pending** | Module 6 (Student 6) | Module 4 emits schema-compliant envelopes; native NATS pub/sub adapter to be connected. |
| **Module 6 Health Aggregation** | **Ready** | Module 6 (Student 6) | `GET /health` is operational and schema-compliant. |

---

## 6. Prioritized Future Work Roadmap

For future iterations beyond the research prototype:

### Priority 1: Native NATS JetStream Adapter
- Implement an asynchronous NATS subscriber within `runner.py` that listens directly on `hev.v1.domain.alert`, eliminating the need for HTTP polling while retaining REST as an administrative fallback.

### Priority 2: Cryptographic Operator Signatures (PKI / Ed25519)
- Transition from declarative JSON operator claims to asymmetric cryptographic signatures (e.g. Ed25519 or X.509 certificates).
- Operators sign the recommendation's `evidence_hash` using hardware security tokens (YubiKey / smart cards), achieving non-repudiation.

### Priority 3: PostgreSQL Multi-Node Persistence Adapter
- Implement an alternative `PostgreSQLApprovalStorage` implementing `ApprovalStorageProtocol`.
- Enables horizontal scaling and multi-node active-active clustering beyond SQLite's single-writer limit.

### Priority 4: Audit Ledger Compaction & Cold Storage Archiving
- Implement an archival policy to snapshot and compress historical audit entries older than 90 days into immutable, WORM (Write Once, Read Many) cold storage while preserving the root cryptographic anchor.
