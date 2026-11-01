# Module 4: Central AI & Human Approval Service

> **Part of:** Dual-Compliant, Air-Gapped Hierarchical AI System for Live Multi-Source Spatial Intelligence, Threat Assessment, and Human-Approved Operational Planning  
> **Module Owner:** Central AI Team (Student 4)  
> **Status:** Phase 7 Verified & Passing (204/204 Automated Tests Passing; 5/5 Benchmark Scenarios Verified)  
> **Authoritative Location:** `D:\IBM\Module 4\Module 4`

---

## 1. Executive Summary & Core Responsibility

Module 4 occupies the **Central / Global AI tier** of the hierarchical AI system. It serves as the authoritative operational decision coordinator and cryptographic audit authority, bridging upstream automated spatial intelligence with downstream human command:

```
[Module 1: Ingestion] ──► [Module 2: Unit AI] ──► [Module 3: Domain Fusion]
                                                                │ (DomainAlert)
                                                                ▼
                                                    [MODULE 4: CENTRAL AI]
                                                     (Recommendation / COP)
                                                                │
                                                                ▼
                                                    [Module 5: God's Eye View]
                                                    (Human Approval Decision)
```

### Critical Architectural Boundary & Invariants

> **CRITICAL ARCHITECTURAL INVARIANT:**  
> **Module 4 generates recommendations and coordinates human approval. It does not perform operational execution or independently determine hostility.**

1. **Strict Non-Execution:** Module 4 outputs non-executable recommendations (`Recommendation`) proposing benign operational courses of action (`inspect area`, `verify equipment`, `request another observation`, `dismiss alert`). It contains zero actuators, zero weapon interfaces, and zero operational dispatch mechanisms.
2. **Mandatory Human-in-the-Loop:** No recommendation can transition to `Approved` status without an explicit, cryptographically bound human decision (`ApprovalDecision`) submitted by an authorized operator.
3. **Cryptographic Traceability:** Every decision attempt (whether approved, rejected, or denied by policy) is permanently committed to an append-only, SHA-256 hash-chained audit ledger protected by engine-level SQLite triggers.
4. **Dynamic Invalidation:** If underlying sensor telemetry changes, upstream alerts are downgraded, or time windows expire, prior approvals are automatically invalidated, enforcing a fresh review cycle.

---

## 2. Core Features & Capabilities

- **Deterministic Recommendation Engine:** Ranks candidate actions using a deterministic multi-factor scoring model that balances risk weights, evidential confidence, freshness decay, and configurable resource limits.
- **Cryptographic Evidence Verification:** Computes and verifies canonical SHA-256 evidence hashes matching Module 3's exact canonical algorithm (`compute_module3_evidence_hash`), preventing data tampering across module boundaries.
- **14-Point Validation Gate:** Validates incoming operator decisions against recommendation existence, ID alignment, evidence hash match, RBAC permissions, risk hierarchy clearance, validity windows, replay protection, and state transition legality.
- **Deterministic State Machine:** Manages the full recommendation lifecycle (`Draft` -> `Pending Review` -> `Approved` / `Rejected` / `Expired` -> `Invalidated` / `Completed`).
- **Append-Only Tamper-Evident Audit Ledger:** Cryptographic hash chaining (`entry_hash = sha256(...)`) linking each entry to its predecessor (`prev_audit_hash`), with startup integrity checking and safe quarantine safeguards.
- **SQLite Persistence Layer:** Production-grade persistence with Write-Ahead Logging (`PRAGMA journal_mode = WAL`), immediate transaction isolation (`BEGIN IMMEDIATE;`), foreign key constraints, and crash consistency.
- **Central Operational Picture (COP):** Deeply immutable query service aggregating multi-zone threats, active alerts, recommendation statuses, and cryptographic evidence lineage graphs.
- **Standard Library REST API Server:** Zero-dependency HTTP server (`ApprovalHttpServer`) providing standardized endpoints for health probes, COP snapshots, recommendation queries, decision submission, and Module 3 polling.
- **Dual Security Model:** Constant-time service-level Bearer token authentication (`MODULE4_API_KEY`) paired with fine-grained domain Role-Based Access Control (RBAC).

---

## 3. System Architecture & Data Flow

```mermaid
flowchart TD
    subgraph Upstream ["Upstream Domain Intelligence"]
        M3["Module 3: Domain Fusion"] -- "DomainAlert (HTTP / REST)" --> Ingress["REST Ingress / Poller\n(runner.py)"]
    end

    subgraph Module4 ["Module 4: Central AI & Human Approval"]
        Ingress --> EvVerify["Evidence Engine\n(evidence.py)"]
        EvVerify -- "Verified Alert" --> RecEngine["Recommendation Engine\n(engine.py)"]
        RecEngine -- "Deterministic Proposal" --> SM["State Machine: Pending Review\n(state_machine.py)"]
        SM --> Storage[("SQLite Database / WAL\n(storage.py)")]

        M5_In["Human Operator Decision\n(Module 5 Console)"] -- "ApprovalDecision" --> ValGate["14-Point Validation Gate\n(validator.py)"]
        ValGate -- "RBAC Check" --> AuthPolicy["Authorization Policy\n(auth.py)"]
        ValGate -- "Validated Transition" --> SM
        ValGate -- "Cryptographic Record" --> AuditLedger["Append-Only Audit Ledger\n(audit.py)"]
        AuditLedger --> Storage

        InvDet["Invalidation Detector\n(invalidation.py)"] -. "Alert Change / Expiry" .-> SM

        Storage --> COP["Central Operational Picture Service\n(cop.py)"]
    end

    subgraph Downstream ["Downstream Command & Monitoring"]
        COP -- "GET /cop (Snapshot)" --> M5_Out["Module 5: God's Eye View"]
        Ingress -- "DecisionStatus" --> M5_Out
        Ingress -- "GET /health (ServiceHealth)" --> M6["Module 6: NATS Bus"]
    end
```

---

## 4. Interface Contracts Summary

Module 4 communicates using standardized event contracts and the project-wide `EventEnvelope`:

| Message Contract | Direction | Transport / Endpoint | Description |
| :--- | :--- | :--- | :--- |
| **`DomainAlert`** | Inbound (M3 -> M4) | `POST /alerts/domain`<br>`POST /poll/module3` | Upstream spatial alert containing 7 core fields + 10 extended fields (risk score, zone, spatial estimate, upstream evidence hash). |
| **`Recommendation`** | Outbound (M4 -> M5) | `GET /recommendations`<br>`GET /recommendations/{id}` | Non-executable proposal specifying proposed task, rationale, evidence hash, validity window, and status. |
| **`ApprovalDecision`** | Inbound (M5 -> M4) | `POST /decisions`<br>`POST /decisions/approval` | Human operator decision specifying `decision_id`, `recommendation_id`, `evidence_hash`, `operator_id`, `role`, `decision` (`APPROVED` / `REJECTED`), and justification `reason`. |
| **`DecisionStatus`** | Outbound (M4 -> M5) | Response to `POST /decisions` | Final outcome emitting resulting status, reason, committed timestamp, and cryptographic `audit_ref`. |
| **`ServiceHealth`** | Outbound (M4 -> M6) | `GET /health` | Standardized health payload conforming to `service_health.schema.json` reporting service state, uptime, and quarantine status. |
| **`CentralOperationalPicture`** | Outbound (M4 -> M5) | `GET /cop`<br>`GET /cop/envelope` | Deeply immutable snapshot of active alerts, zone rollups, recommendation states, and recent activity. |

---

## 5. Permitted Operational Actions & Human Invariant

Module 4 limits all generated recommendations strictly to the **four benign actions** authorized for the research prototype:

1. **`inspect area`**: Proposes dispatching local reconnaissance or camera focus to verify an anomalous region. Favored for high-risk, high-confidence alerts with complete evidence.
2. **`verify equipment`**: Proposes technical sensor diagnostics or hardware calibration. Favored when telemetry mentions sensor or equipment anomalies.
3. **`request another observation`**: Proposes awaiting additional sensor corroboration before operational commitment. Favored when confidence is low or evidence is missing.
4. **`dismiss alert`**: Proposes closing an alert assessed as benign noise or negligible risk.

Under no circumstances can Module 4 authorize kinetic engagement, autonomous intervention, or offensive action.

---

## 6. Project Directory Layout

```text
D:\IBM\Module 4\Module 4\
├── README.md                                # Master project documentation (this file)
├── benchmark_raw.csv                        # Authoritative raw benchmark data (3,021 measured operations)
├── benchmark_summary.json                   # Authoritative summary metrics JSON across 5 scenarios
├── docs/                                    # Technical documentation suite
│   ├── API_DOCUMENTATION.md                 # Complete HTTP REST API reference and schemas
│   ├── ARCHITECTURE.md                      # Detailed architectural design and component specifications
│   ├── SETUP_AND_INSTALLATION.md            # Environment prerequisites, venv, and PYTHONPATH setup
│   ├── STARTUP_AND_SHUTDOWN.md              # Startup procedures, server execution, and health checks
│   └── CONFIGURATION.md                     # Environment variables, RBAC, and quarantine configuration
└── services/
    └── approval/                            # Authoritative Module 4 Python implementation
        ├── __init__.py                      # Package root
        ├── audit.py                         # Append-only SHA-256 audit ledger and verification
        ├── auth.py                          # Configurable RBAC policy and risk clearance hierarchy
        ├── contracts.py                     # Typed dataclasses, enums, and schema serializers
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
        │   ├── execute_benchmarks.py        # Executable driver for the 5-scenario workload
        │   ├── fixtures.py                  # Deterministic synthetic test fixtures
        │   ├── reporters.py                 # Latency percentile calculators and exporters
        │   ├── runner.py                    # Benchmark runner with isolated temporary databases
        │   └── reports/                     # Preserved duplicate benchmark artifacts
        └── tests/                           # 15 automated test suites (204 passing tests)
            ├── test_api_auth.py             # REST API token authentication and route protection
            ├── test_audit.py                # Audit hash chaining and tamper detection
            ├── test_benchmarks.py           # Benchmark runner and reporter sanity checks
            ├── test_contracts.py            # Event contracts and serialization round-trips
            ├── test_cop.py                  # COP read models, immutability, and zone rollups
            ├── test_evidence_engine.py      # Evidence hashing, ranking, and scoring
            ├── test_invalidation.py         # Dynamic invalidation and review re-initiation
            ├── test_module3_alignment.py    # Upstream Module 3 schema and hash compatibility
            ├── test_persistence_defects.py  # Concurrency, state preservation, and rollback
            ├── test_runner.py               # REST client, poller, and HTTP handler integration
            ├── test_service.py              # End-to-end service coordinator workflows
            ├── test_service_health.py       # ServiceHealth schema validation and reporting
            ├── test_state_machine_auth.py   # State machine transitions and RBAC rules
            ├── test_storage.py              # SQLite schema, foreign keys, triggers, and WAL
            └── test_validator.py            # 14-point validation gate requirements
```

---

## 7. Quick-Start Guide (Windows PowerShell)

### Prerequisites

- Python 3.12 (CPython 64-bit).
- Core service uses Python standard library only (zero external runtime dependencies).
- Testing and benchmarking require `pytest` and `jsonschema` (available in project virtual environment).

### Step 1: Set PowerShell Environment

Open Windows PowerShell and set the `PYTHONPATH` to the authoritative Module 4 directory:

```powershell
cd "D:\IBM\Module 4\Module 4"
$env:PYTHONPATH = "D:\IBM\Module 4\Module 4"
```

### Step 2: Run the Standalone Acceptance Demo

The acceptance demo validates all 6 core functional scenarios in-memory without external services:

```powershell
python services/approval/demo.py
```

*Expected output:*
```text
============================================================
      MODULE 4 -- CENTRAL AI APPROVAL DEMO
============================================================
...
=> SCENARIO 1 RESULT: SUCCESS (Approved and Audited)
=> SCENARIO 2 RESULT: SUCCESS (Rejected and Audited)
=> SCENARIO 3 RESULT: SUCCESS (Tampered evidence rejected and attempt audited)
=> SCENARIO 4 RESULT: SUCCESS (Unauthorized role denied and attempt audited)
=> SCENARIO 5 RESULT: SUCCESS (Approved -> Invalidated, prior approval preserved)
FINAL AUDIT VERIFICATION
Audit valid: True | Entries checked: 6 | Errors detected: 0
============================================================
DEMO COMPLETE
============================================================
```

### Step 3: Run the Automated Test Suite

Execute the full automated test suite using the shared project virtual environment:

```powershell
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests -v
```

*Verified status:* **204 passed, 12 subtests passed** in ~16.75s.

### Step 4: Start the HTTP REST API Server

Initialize and start the threaded REST API server on loopback port 8004 using Python:

```powershell
python -c "from services.approval.runner import ApprovalHttpServer, ApprovalServiceRunner; runner = ApprovalServiceRunner(db_path='data/approval_service.db'); server = ApprovalHttpServer(runner, host='127.0.0.1', port=8004); server.start(); print('Server running at http://127.0.0.1:8004. Press Ctrl+C to stop.'); import time; (lambda: [time.sleep(1) for _ in iter(int, 1)])()"
```

In a second terminal, verify service health:

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/health" | ConvertTo-Json -Depth 4
```

---

## 8. Performance Benchmarks Summary

Module 4 performance was evaluated across five rigorous benchmark scenarios, capturing **3,021 raw operation records** committed to [`benchmark_raw.csv`](file:///D:/IBM/Module%204/Module%204/benchmark_raw.csv) and summarized in [`benchmark_summary.json`](file:///D:/IBM/Module%204/Module%204/benchmark_summary.json):

| Scenario | Workload | Latency (p50) | Latency (p95) | Throughput | Result |
| :--- | :--- | :--- | :--- | :--- | :--- |
| **A: Normal Workflow** | 500 decisions | 0.92 ms | 1.69 ms | 426.3 ops/sec | 100% correct; 0 conflicts |
| **B: Expired Evidence** | 500 decisions | 0.85 ms | 1.52 ms | 428.7 ops/sec | 100% rejection rate |
| **C: Replay Protection** | 501 decisions | 0.79 ms | 1.42 ms | 293.2 ops/sec | Post-restart replay blocked |
| **D: Concurrent (16 workers)** | 800 decisions | 10.75 ms | 20.08 ms | 573.6 ops/sec | 0 deadlocks; 0 double-approvals |
| **E: Audit Verification** | 5,000 entries | 39.90 ms | 44.42 ms | 110,887 entries/s | 100% tampering detection across 3 vectors |

---

## 9. Documentation Directory Index

Detailed technical specifications are organized into dedicated guides within the [`docs/`](file:///D:/IBM/Module%204/Module%204/docs) directory:

- [API Documentation (`docs/API_DOCUMENTATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/API_DOCUMENTATION.md): Detailed endpoint catalog, request/response schemas, error handling, and PowerShell examples.
- [Architecture (`docs/ARCHITECTURE.md`)](file:///D:/IBM/Module%204/Module%204/docs/ARCHITECTURE.md): Component responsibilities, data flow, cryptographic chaining, and non-execution invariant.
- [Setup and Installation (`docs/SETUP_AND_INSTALLATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/SETUP_AND_INSTALLATION.md): Environment setup, Python configuration, PYTHONPATH, and verification.
- [Startup and Shutdown (`docs/STARTUP_AND_SHUTDOWN.md`)](file:///D:/IBM/Module%204/Module%204/docs/STARTUP_AND_SHUTDOWN.md): Server execution, daemon management, and health monitoring.
- [Configuration (`docs/CONFIGURATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/CONFIGURATION.md): Environment variables (`MODULE4_API_KEY`, `MODULE4_PROTECT_READS`), RBAC options, and safe quarantine behavior.
