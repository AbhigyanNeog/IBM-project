# Module 4: Automated Test Documentation

> **Service:** Central AI & Human Approval Service  
> **Test Framework:** `pytest` (v8.0+) / `unittest`  
> **Authoritative Test Suite Directory:** [`services/approval/tests/`](file:///D:/IBM/Module%204/Module%204/services/approval/tests)  
> **Status:** **204 / 204 Tests Passing** (+12 Subtests Passing in 16.75s)  
> **Related Document:** [Setup and Installation (`docs/SETUP_AND_INSTALLATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/SETUP_AND_INSTALLATION.md)

---

## 1. Test Architecture & Methodology

Module 4 utilizes a comprehensive multi-layered automated test strategy designed to guarantee mathematical correctness, schema compliance, cryptographic security, and crash-resilient persistence:

```
+-------------------------------------------------------------+
|                      REGRESSION TEST SUITE                  |
|                 (204 Automated Tests Passing)               |
+-------------------------------------------------------------+
                               │
       +-----------------------+-----------------------+
       │                                               │
       ▼                                               ▼
[ Unit & Contract Tests ]                  [ Integration & System Tests ]
 - test_contracts.py (8)                    - test_service.py (22)
 - test_state_machine_auth.py (14)          - test_runner.py (16)
 - test_validator.py (14)                   - test_api_auth.py (14)
 - test_evidence_engine.py (12)             - test_module3_alignment.py (12)
 - test_invalidation.py (10)                - test_service_health.py (6)
 - test_audit.py (14)
 - test_storage.py (18)
 - test_persistence_defects.py (14)
 - test_cop.py (26)
 - test_benchmarks.py (4)
```

### Core Testing Invariants
1. **Zero External Mock Dependencies:** Tests run with clean, deterministic local fixtures without relying on external cloud networks or real cameras.
2. **Crash & Tamper Injections:** Tests explicitly inject byte corruptions, hash mismatches, sequence deletions, and power-loss rollbacks to verify failure resilience.
3. **Dual Backend Symmetry:** Storage tests verify identical functional outcomes on both `SQLiteApprovalStorage` and `InMemoryApprovalStorage`.

---

## 2. Test Catalog (All 15 Test Files)

The automated test suite contains **15 test files** covering 204 tests and 12 subtests:

| # | Test File | Test Count | Category | Focus Areas Verified |
| :---: | :--- | :---: | :--- | :--- |
| **1** | [`test_api_auth.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_api_auth.py) | **11** | Security & Auth | Ingress Bearer token authentication, constant-time compare (`secrets.compare_digest`), route protection, stream draining (preventing WinError 10053), and CORS preflight. |
| **2** | [`test_audit.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_audit.py) | **14** | Audit & Cryptography | Append-only SHA-256 hash chaining, genesis hash linkage, sequence continuity, and full verification detecting sequence gaps, broken links, content edits, and illegal transitions. |
| **3** | [`test_benchmarks.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_benchmarks.py) | **18** | Performance & Framework | Benchmark runner temporary database isolation, percentile statistics calculation, CSV export formatting, subtest execution across workloads, and synthetic fixture generation sanity. |
| **4** | [`test_contracts.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_contracts.py) | **5** | Contracts | Dataclass schemas, enum constraints, serialization/deserialization round-trips for `DomainAlert`, `Recommendation`, `ApprovalDecision`, `DecisionStatus`, and `EventEnvelope`. |
| **5** | [`test_cop.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_cop.py) | **23** | COP Read Model | Central Operational Picture query service: deep immutability (`tuple`, `MappingProxyType`), multi-zone threat aggregation, cryptographic evidence lineage graphs, and quarantine status reporting. |
| **6** | [`test_evidence_engine.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_evidence_engine.py) | **8** | Evidence & Ranking | Canonical SHA-256 evidence hashing, deterministic candidate scoring across four benign actions, risk weights, freshness decay, and resource constraints. |
| **7** | [`test_invalidation.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_invalidation.py) | **9** | Invalidation | Dynamic invalidation detector: evidence modifications, task alterations, rationale changes, policy bumps, prior approval preservation (`InvalidationRecord`), and review cycle re-initiation. |
| **8** | [`test_module3_alignment.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_module3_alignment.py) | **10** | Inter-Module Contracts | Full 17-field `DomainAlert` parsing and serialization, canonical evidence hash verification against Module 3's algorithm, tampered hash rejection, and `DOWNGRADED` handling. |
| **9** | [`test_persistence_defects.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_persistence_defects.py) | **16** | Persistence & Concurrency | Atomic transaction rollback on audit failure, state preservation on duplicate alert re-ingestion (preventing status reset), and competing concurrent decision conflicts. |
| **10** | [`test_runner.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_runner.py) | **27** | Transport & Ingress | `Module3RestClient` (fetch alerts, fetch by ID, health), `ApprovalServiceRunner` orchestration, `ApprovalHttpServer` socket lifecycle, route handling, request body draining, error handling, and loopback polling. |
| **11** | [`test_service.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_service.py) | **18** | Service Orchestration | `ApprovalService` coordinator: single and batch alert ingestion, human decision processing, state machine transitions, audit logging, and safe quarantine checks. |
| **12** | [`test_service_health.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_service_health.py) | **6** | Health Contract | Canonical validation of `ServiceHealth` against upstream `service_health.schema.json`, quarantine reporting, and non-mutating status probes. |
| **13** | [`test_state_machine_auth.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_state_machine_auth.py) | **11** | State Machine & RBAC | State transition DAG, immutable terminal states (`Completed`, `Rejected`, `Expired`), permitted vs prohibited transitions, and `ConfigurableAuthorizationPolicy`. |
| **14** | [`test_storage.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_storage.py) | **14** | Persistence | SQLite 7-table schema, foreign-key cascade/restrict rules, WAL mode, engine-level immutability triggers (`prevent_audit_update`, `prevent_audit_delete`), and replay table. |
| **15** | [`test_validator.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_validator.py) | **14** | Validation Gate | The complete 14-point validation gate: target recommendation matching, evidence hash equality, validity window checks, replay prevention, and non-empty justification reasons. |
| **TOTAL** | **15 Files** | **204 Tests** | — | **All 204 automated tests pass (+12 subtests).** |

---

## 3. Environment Prerequisites & Execution Commands

### Prerequisites
- Python 3.12 64-bit CPython.
- `$env:PYTHONPATH` configured to `D:\IBM\Module 4\Module 4`.
- Dependencies: `pytest` and `jsonschema` (installed in the project virtual environment).

### Command 1: Run Full Regression Test Suite

Open Windows PowerShell and execute:

```powershell
cd "D:\IBM\Module 4\Module 4"
$env:PYTHONPATH = "D:\IBM\Module 4\Module 4"

& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests -v
```

*Verified Output Summary:*
```text
============================= 204 passed, 12 subtests passed in 16.75s ==============================
```

### Command 2: Run a Specific Test Module

To run contract tests only:
```powershell
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests/test_contracts.py -v
```

To run security and API authentication tests:
```powershell
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests/test_api_auth.py -v
```

To run persistence and SQLite trigger tests:
```powershell
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests/test_storage.py -v
```

### Command 3: Run with Quiet Summary

```powershell
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests -q
```

---

## 4. Test Category Deep-Dive

### 4.1 Contract & Schema Tests (`test_contracts.py`, `test_service_health.py`)
- Validates that `DomainAlert.to_dict()` and `from_dict()` round-trip losslessly, preserving all 17 authoritative fields.
- Validates that `ServiceHealth.to_dict()` matches the JSON schema rules in `service_health.schema.json` without schema drift.
- Asserts that `AllowedAction` strictly restricts tasks to the four benign actions.

### 4.2 State Machine & Validation Gate Tests (`test_state_machine_auth.py`, `test_validator.py`)
- Injects illegal transitions (e.g. `Pending Review` $\longrightarrow$ `Completed` or transitioning out of `Rejected`) and asserts `InvalidStateTransitionError` and `TerminalStateError`.
- Injects decisions targeting wrong recommendations, mismatched evidence hashes, expired valid_until timestamps, unauthorized roles, and empty justification reasons.
- Verifies that replaying a decision with the same `decision_id` is rejected.

### 4.3 Persistence & Transaction Tests (`test_storage.py`, `test_persistence_defects.py`)
- Directly attempts SQL `UPDATE` and `DELETE` queries on `audit_entries` to verify that SQLite engine triggers abort the statements with `"audit_entries table is strictly append-only"`.
- Injects a simulated storage crash mid-transaction and verifies atomic rollback via `BEGIN IMMEDIATE;`.
- Simulates re-ingesting alerts for an already `Approved` recommendation and verifies the status is preserved and not reset to `Pending Review`.

### 4.4 Central Operational Picture (COP) Tests (`test_cop.py`)
- Asserts that all returned views (`OperationalAlertView`, `OperationalRecommendationView`, `ZoneOperationalSummary`) are deeply immutable (`tuple` and `MappingProxyType`), throwing `TypeError` if a caller attempts mutation.
- Verifies multi-zone aggregation (e.g. filtering by `zone_compressor_alpha`).
- Verifies cryptographic lineage reconstruction by recomputing evidence hashes across constituent alerts.

### 4.5 Ingress & Transport Security Tests (`test_api_auth.py`, `test_runner.py`)
- Starts real loopback HTTP servers on ephemeral free ports.
- Verifies HTTP 401 on missing, malformed, or incorrect Bearer tokens.
- Verifies constant-time comparison and request stream draining under Windows sockets.
- Tests CORS `OPTIONS` preflight headers.
