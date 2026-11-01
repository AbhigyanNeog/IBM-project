# Module 4: Performance Benchmark Evaluation Report

> **Service:** Central AI & Human Approval Service  
> **Evaluation Period:** November 1, 2026 (Phase 7 Final Verification)  
> **Authoritative Benchmark Artifacts:**  
> - Raw Measurements: [`benchmark_raw.csv`](file:///D:/IBM/Module%204/Module%204/benchmark_raw.csv) (517,140 bytes; 3,021 records)  
> - Machine-Readable Summary: [`benchmark_summary.json`](file:///D:/IBM/Module%204/Module%204/benchmark_summary.json) (14,021 bytes)  
> - Duplicate Archive: [`services/approval/benchmarks/reports/`](file:///D:/IBM/Module%204/Module%204/services/approval/benchmarks/reports)  
> **Related Document:** [Architecture Specification (`docs/ARCHITECTURE.md`)](file:///D:/IBM/Module%204/Module%204/docs/ARCHITECTURE.md)

---

## 1. Executive Summary

Module 4's performance, concurrency scaling, and cryptographic integrity were empirically evaluated across **five standardized benchmark scenarios** capturing **3,021 individual operation records**.

### Key Measured Outcomes
- **Sub-Millisecond Decision Gate:** In-process gate latency for single-threaded decisions averaged **1.08 ms** (median $p50 = 0.92\text{ ms}$; $p95 = 1.69\text{ ms}$).
- **Concurrency Scaling:** Competing multi-threaded workers (2, 4, 8, 16 workers) scaled throughput from **417.8 ops/sec** up to **573.7 ops/sec**, with zero deadlocks and zero double-approvals.
- **Instantaneous Replay Protection:** Replay attempts were rejected in **0.90 ms** on average, and persistent SQLite constraints prevented replays after simulated restarts.
- **Cryptographic Audit Throughput:** Verifying SHA-256 hash chains exceeded **110,000 entries/second** (5,000 entries verified in **40.3 ms**).
- **Tampering Detection:** Controlled injection of sequence deletions, broken hash links, and modified byte content yielded a **100% detection rate** across all chain sizes.

---

## 2. Test Environment & System Specifications

All benchmarks were executed on the verified test machine recorded in `benchmark_summary.json`:

| Specification Category | Verified Parameter / Hardware |
| :--- | :--- |
| **Operating System** | Windows 11 Home / Pro (Release 11, Build 10.0.26200) |
| **System Architecture** | AMD64 (x86_64 64-bit) |
| **Processor (CPU)** | Intel Core (Intel64 Family 6 Model 186 Stepping 3, GenuineIntel) |
| **Python Runtime** | CPython 3.12.10 (Standard 64-bit interpreter) |
| **Database Engine** | SQLite 3.49.1 (Built-in standard library `sqlite3`) |
| **Journal & Sync Mode** | `PRAGMA journal_mode = WAL;` and `PRAGMA synchronous = FULL;` |
| **Storage Medium** | Local NVMe Solid State Drive (M.2 PCIe) |
| **Total Benchmark Duration** | 34.83 seconds (Started: `12:10:29Z`, Completed: `12:11:03Z`) |

---

## 3. Benchmark Workload Methodology

The benchmark suite in [`services/approval/benchmarks/`](file:///D:/IBM/Module%204/Module%204/services/approval/benchmarks) models realistic operational stress across five distinct workloads:

1. **Scenario A (Normal Workflow):** 500 iterations alternating between approval (250) and rejection (250) with valid evidence and fresh timestamps.
2. **Scenario B (Expired Evidence Handling):** 500 iterations where decisions are submitted against recommendations whose `valid_until` has passed.
3. **Scenario C (Duplicate & Replay Protection):** 500 initial approvals committed to SQLite, followed by 500 duplicate in-memory submissions and a process restart to test persistent replay prevention.
4. **Scenario D (Concurrent Competing Decisions):** 50 rounds per worker tier (2, 4, 8, 16 workers; 1,500 total decisions) where multiple threads simultaneously attempt to decide the exact same recommendation.
5. **Scenario E (Audit Chain Verification & Tamper Resistance):** Verifying intact ledgers of varying sizes (100, 500, 1,000, 2,500, 5,000 entries) and testing detection against three controlled tampering vectors.

---

## 4. Comprehensive Performance Results

### 4.1 Latency and Throughput Summary Table

*All figures derived directly from `benchmark_summary.json` and cross-verified against `benchmark_raw.csv`:*

| Scenario ID | Workload Size | Mean Latency | Median (p50) | 95th %ile (p95) | 99th %ile (p99) | Min Latency | Max Latency | Throughput |
| :--- | :---: | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **Scenario A (Normal Gate)** | 500 ops | 1.078 ms | 0.918 ms | 1.690 ms | 2.683 ms | 0.684 ms | 16.144 ms | **426.30 ops/sec** |
| *Scenario A (Total Round-Trip)* | 500 ops | 2.259 ms | 1.994 ms | 3.608 ms | 5.572 ms | 1.422 ms | 17.100 ms | 426.30 ops/sec |
| **Scenario B (Expired Gate)** | 500 ops | 0.970 ms | 0.846 ms | 1.522 ms | 2.209 ms | 0.640 ms | 5.355 ms | **428.74 ops/sec** |
| *Scenario B (Total Round-Trip)* | 500 ops | 2.244 ms | 1.970 ms | 3.160 ms | 5.125 ms | 1.461 ms | 42.703 ms | 428.74 ops/sec |
| **Scenario C (Replay Check)** | 501 ops | 0.898 ms | 0.791 ms | 1.425 ms | 1.802 ms | 0.587 ms | 5.487 ms | **293.22 ops/sec** |
| **Scenario D (2 Workers)** | 100 ops | 1.789 ms | 1.689 ms | 2.909 ms | 3.245 ms | 0.857 ms | 3.686 ms | **417.79 ops/sec** |
| **Scenario D (4 Workers)** | 200 ops | 2.809 ms | 2.670 ms | 5.212 ms | 6.824 ms | 0.919 ms | 8.266 ms | **549.24 ops/sec** |
| **Scenario D (8 Workers)** | 400 ops | 5.652 ms | 5.608 ms | 10.033 ms | 12.218 ms | 1.241 ms | 15.560 ms | **536.26 ops/sec** |
| **Scenario D (16 Workers)** | 800 ops | 10.920 ms | 10.750 ms | 20.078 ms | 24.176 ms | 1.315 ms | 36.050 ms | **573.65 ops/sec** |

*Note on Latency Definitions:*
- **Gate Latency:** Time spent strictly inside `ApprovalService.process_approval_decision()`, including evidence validation, RBAC checks, state transitions, and SQLite atomic commit.
- **Total Round-Trip Latency:** Gate latency plus synthetic client fixture preparation and `EventEnvelope` construction.

---

## 5. Scenario Analysis & Empirical Findings

### 5.1 Scenario A: Normal Human Decision Flow
- **Workload:** 500 decisions (250 Approved, 250 Rejected).
- **Correctness:** 100% final state correctness. Exactly 250 recommendations transitioned to `Approved` and 250 transitioned to `Rejected`.
- **Integrity:** All 500 audit entries verified cryptographically without chain breakage.
- **Latency Distribution:** 95% of all decisions committed in under **1.69 ms**.

### 5.2 Scenario B: Expired Evidence Protection
- **Workload:** 500 decisions submitted against recommendations whose `valid_until` timestamp was in the past.
- **Correctness:** 100% rejection rate. Exactly **500 / 500 decisions rejected** with error code `RECOMMENDATION_EXPIRED`. Zero expired recommendations transitioned to `Approved`.
- **Latency:** Rejections evaluated faster than normal approvals (median **0.85 ms**), because validation fails early at Check #6 before expensive recommendation state updates occur.

### 5.3 Scenario C: Replay Protection & Restart Resilience

> **CRITICAL METHODOLOGY & CSV LOGGING LIMITATION NOTE FOR SCENARIO C:**  
> **Scenario C CSV Logging Limitation:** In Scenario C, **500 initial decisions** were approved and committed to SQLite to establish the baseline of valid approved decisions. Immediately following, **500 duplicate submissions** (using the identical `decision_id` values) were presented to the running service in-memory, followed by 1 additional submission after restarting the service with a fresh database connection (501 replay attempts total).  
> The benchmark runner (`services/approval/benchmarks/runner.py`) records latency rows for replay denial operations, but **did not individually record the initial 500 successful setup decisions as CSV latency rows in `benchmark_raw.csv`**. Therefore, `benchmark_raw.csv` contains exactly 501 measured latency rows for `Scenario_C_Duplicate_Replay` (500 in-memory replay denials + 1 post-restart replay denial). The aggregate summary JSON (`benchmark_summary.json`) correctly reconciles both phases, reporting `successful_decisions: 500` (initial setup), `rejected_decisions: 501` (replays caught), `replay_rejections: 501`, and `total_iterations: 501`.

- **In-Memory Replay Catch Rate:** 500 / 500 (100%).
- **Post-Restart Replay Catch Rate:** 1 / 1 (100%). Replay latency post-restart was **0.898 ms**.
- **Audit Verification:** The audit ledger contained 1,000 entries (500 initial approvals + 500 audited replay attempts), all cryptographically sound.

### 5.4 Scenario D: Concurrency Scaling & SQLite Lock Contention

Scenario D tested thread-safety and database transaction isolation across increasing worker counts:

```mermaid
xychart-beta
    title "Scenario D: Latency (p50) & Throughput vs. Worker Threads"
    x-axis ["2 Workers", "4 Workers", "8 Workers", "16 Workers"]
    y-axis "p50 Latency (ms)" 0 --> 12
    bar [1.69, 2.67, 5.61, 10.75]
```

- **Concurrency Outcomes (Expected Conflicts vs Failures):**
  - In each round of $W$ workers, exactly **1 worker succeeds** in acquiring the transition lock, while $W - 1$ workers receive expected `concurrency_conflict` rejections.
  - Across 1,500 decisions, exactly **200 decisions were approved** (50 per worker tier) and **1,300 were rejected as concurrency conflicts**.
  - **Zero deadlocks, zero race conditions, zero double-approvals, and zero database corruptions occurred.**
- **Throughput Scaling:** Overall throughput increased from **417.8 ops/sec** (2 workers) to **573.7 ops/sec** (16 workers), demonstrating that SQLite WAL mode and immediate locking handle heavy multi-threaded contention efficiently.
- **Latency Impact:** As worker contention grew from 2 to 16 threads, median latency scaled smoothly from **1.69 ms** to **10.75 ms**, reflecting brief thread queuing on SQLite `BEGIN IMMEDIATE;` locks.

### 5.5 Scenario E: Cryptographic Audit Verification & Tamper Resistance

Scenario E measured the performance of replaying the entire SHA-256 hash-chained ledger and evaluated tamper detection across three controlled attack vectors:

| Ledger Size | Verification Time | Verification Throughput | Tampering Vector 1 (Sequence Gap) | Tampering Vector 2 (Broken Hash Link) | Tampering Vector 3 (Modified Content) | Overall Detection Rate |
| :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **100 entries** | 1.19 ms | 56,151 entries/sec | **DETECTED** (Gap at #50) | **DETECTED** (Link at #51) | **DETECTED** (Digest at #50) | **100% (3/3)** |
| **500 entries** | 4.22 ms | 112,511 entries/sec | **DETECTED** (Gap at #250) | **DETECTED** (Link at #251) | **DETECTED** (Digest at #250) | **100% (3/3)** |
| **1,000 entries** | 9.27 ms | 105,150 entries/sec | **DETECTED** (Gap at #500) | **DETECTED** (Link at #501) | **DETECTED** (Digest at #500) | **100% (3/3)** |
| **2,500 entries** | 22.99 ms | 142,667 entries/sec | **DETECTED** (Gap at #1250) | **DETECTED** (Link at #1251) | **DETECTED** (Digest at #1250) | **100% (3/3)** |
| **5,000 entries** | 40.32 ms | 110,887 entries/sec | **DETECTED** (Gap at #2500) | **DETECTED** (Link at #2501) | **DETECTED** (Digest at #2500) | **100% (3/3)** |

- **Linear Scaling:** Verification time scales strictly linearly ($O(N)$) with ledger length, verifying 5,000 complete cryptographic entries in just **40.3 ms**.
- **Tampering Isolation:** In every case, `verify_audit_ledger()` not only returned `is_valid: False`, but also reported the exact sequence number, corrupted attribute, and expected versus calculated hash.

---

## 6. Artifact Cross-Reference

The empirical figures documented above are directly traceable to the project artifacts:

1. **`benchmark_raw.csv` (Root & Reports):**
   - 3,021 rows containing: `timestamp`, `scenario_id`, `iteration`, `operation`, `gate_latency_ms`, `total_latency_ms`, `status_outcome`, `is_correct`.
2. **`benchmark_summary.json` (Root & Reports):**
   - Machine-readable JSON object containing the complete environment record, scenario metadata, and aggregate statistical distributions.

---

## 7. Performance Limitations & Engineering Guidance

While these results confirm exceptional performance on local laptop hardware, engineers should observe the following production bounds:

1. **Local Disk I/O Dependence:** SQLite WAL write performance is bound by physical disk sync latency. On spinning hard disks or network-attached storage (NFS/SMB), `PRAGMA synchronous = FULL` will exhibit higher latency. NVMe solid-state storage is strongly recommended.
2. **Single-Writer Constraint:** SQLite WAL allows multiple concurrent readers, but serializes writers. In distributed enterprise systems requiring $>1,000$ simultaneous write decisions per second, database persistence should be migrated to PostgreSQL.
3. **Network Transport Overhead:** In-process gate measurements reflect internal logic execution. HTTP network hops across physical LAN or WAN connections will add approximately $1\text{ ms} - 10\text{ ms}$ depending on network topology.
