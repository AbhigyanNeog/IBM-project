# Module 4: Troubleshooting and Operational Limitations Guide

> **Service:** Central AI & Human Approval Service  
> **Authoritative Root:** `D:\IBM\Module 4\Module 4`  
> **Related Document:** [Startup and Shutdown Guide (`docs/STARTUP_AND_SHUTDOWN.md`)](file:///D:/IBM/Module%204/Module%204/docs/STARTUP_AND_SHUTDOWN.md)

---

## 1. System Boundaries & Invariant Limitations

Before troubleshooting operational anomalies, engineers must understand the explicit boundaries of the Module 4 research prototype:

1. **Strict Non-Execution Invariant:**
   - Module 4 coordinates recommendations and human approvals. It **never** executes, dispatches, or actuates physical hardware, reconnaissance drones, or weapons.
   - Any perceived lack of automated operational actuation is an **intended safety feature**, not a defect.
2. **Declarative Operator Identity (No PKI Digital Signatures):**
   - The fields `operator_id` and `role` inside incoming decisions are declarative JSON strings.
   - Module 4 evaluates role permissions via RBAC, but does **not** cryptographically verify individual operator signatures (e.g. X.509 PKI, Ed25519 keys, or CAC/PIV smart cards). Authentication of the human operator must be performed at the upstream gateway or UI layer (Module 5).
3. **NATS JetStream Bus Unverified in Module 4:**
   - Module 4 provides HTTP REST interfaces and RFC 4122 `EventEnvelope` structures.
   - Direct pub/sub integration with NATS JetStream (`hev.v1.domain.alert`, `hev.v1.recommendation`) is governed by **Module 6 (Enterprise Integration Bus)** and has not been verified within Module 4.

---

## 2. Common Errors and Resolution Procedures

### 2.1 `ModuleNotFoundError: No module named 'services'`

- **Symptom:** Running tests or Python commands fails with:
  ```text
  ModuleNotFoundError: No module named 'services'
  ```
- **Root Cause:** Python does not know where to locate the root `services/` directory because `$env:PYTHONPATH` is unset or misconfigured.
- **Diagnostic Command (PowerShell):**
  ```powershell
  $env:PYTHONPATH
  ```
- **Resolution:**
  Set `$env:PYTHONPATH` in your current PowerShell session to the authoritative Module 4 directory:
  ```powershell
  cd "D:\IBM\Module 4\Module 4"
  $env:PYTHONPATH = "D:\IBM\Module 4\Module 4"
  ```
  *Note:* Do not append `\services` to the path; point directly to the folder *containing* `services`.

---

### 2.2 TCP Port Conflicts (`[WinError 10048]`)

- **Symptom:** Starting `ApprovalHttpServer` fails with:
  ```text
  OSError: [WinError 10048] Only one usage of each socket address (protocol/network address/port) is normally permitted
  ```
- **Root Cause:** Another process (e.g., an orphaned server instance or another local service) is actively listening on TCP port `8004`.
- **Diagnostic Command (PowerShell):**
  ```powershell
  Get-NetTCPConnection -LocalPort 8004 -ErrorAction SilentlyContinue | Select-Object LocalAddress, LocalPort, OwningProcess, State
  ```
- **Resolution:**
  Terminate the orphaned process using its PID:
  ```powershell
  Stop-Process -Id <OwningProcessId> -Force
  ```
  Or reconfigure `ApprovalHttpServer` to bind to an alternative port (e.g., `8005`):
  ```python
  server = ApprovalHttpServer(runner, port=8005)
  ```

---

### 2.3 Module 3 Connection Failures (`ConnectionError` / HTTP 502)

- **Symptom:** Invoking `POST /poll/module3` returns:
  ```json
  {
    "error": "Module 3 upstream connection failed: Module 3 unavailable at http://localhost:8003/alerts: ...",
    "status": "error"
  }
  ```
- **Root Cause:** Upstream Module 3 is not running on `http://localhost:8003`.
- **Diagnostic Command:**
  ```powershell
  Test-NetConnection -ComputerName "localhost" -Port 8003
  ```
- **Resolution:**
  1. Open a separate terminal and start Module 3:
     ```powershell
     cd "D:\IBM\IBM-project\Module-3"
     .\.venv\Scripts\Activate.ps1
     uvicorn src.main:app --host 0.0.0.0 --port 8003
     ```
  2. Verify Module 3 responds on `http://localhost:8003/health`.
  3. Re-issue `POST http://127.0.0.1:8004/poll/module3`.
  *Note:* Module 4 will operate perfectly in standalone mode without Module 3; only active polling is impacted.

---

### 2.4 HTTP Status Codes & Troubleshooting

| HTTP Code | Error Condition | Root Cause | Resolution |
| :---: | :--- | :--- | :--- |
| **401** | `Unauthorized: Missing Authorization header...` | Ingress token configured (`MODULE4_API_KEY`), but client omitted header. | Include `Authorization: Bearer <token>` in request headers. |
| **401** | `Unauthorized: Invalid Bearer token.` | Bearer token does not match `MODULE4_API_KEY`. | Verify the token configured in environment matches request. |
| **400** | `Malformed JSON payload` | Client sent invalid JSON or syntax error. | Validate JSON syntax using `jq` or `Test-Json`. |
| **400** | `Cannot process inactive upstream alert...` | Alert status is `EXPIRED`, `SUPERSEDED`, or `INVALIDATED`. | Ingest only `ACTIVE` or `DOWNGRADED` alerts. |
| **400** | `Invalid upstream evidence hash...` | Upstream alert evidence hash does not match computed hash. | Alert data was altered in transit; check upstream fusion data. |
| **404** | `Recommendation '<id>' not found.` | Requested recommendation ID does not exist in SQLite. | Verify ID using `GET /recommendations` before querying. |
| **502** | `Module 3 upstream connection failed...` | Module 3 is offline or timed out (>5.0s). | Verify Module 3 service is active on port 8003. |

---

## 3. SQLite Concurrency, Locking, & WAL Management

### 3.1 Database Locked (`OperationalError: database is locked`)
- **Symptom:** High-concurrency operations throw SQLite busy/locked errors.
- **Root Cause:** Another process opened `data/approval_service.db` without WAL mode or held an open transaction outside `BEGIN IMMEDIATE;`.
- **Diagnostic Command:**
  Verify journal mode:
  ```powershell
  python -c "import sqlite3; conn = sqlite3.connect('data/approval_service.db'); print(conn.execute('PRAGMA journal_mode;').fetchone()[0])"
  ```
- **Resolution:**
  - Ensure the journal mode is `wal`. If it reports `delete`, execute:
    ```sql
    PRAGMA journal_mode = WAL;
    ```
  - Ensure external database viewers (DB Browser for SQLite, DBeaver) are in read-only mode and not holding open write locks.

---

## 4. Audit Integrity Failures & Safe Quarantine Recovery

### 4.1 What Triggers an Audit Integrity Failure
During service hydration (`_recover_state()`), `verify_audit_ledger()` detects:
1. **Sequence Gaps:** Sequence numbers are not strictly $1, 2, \dots, N$ (e.g. an entry was deleted).
2. **Broken Hash Links:** An entry's `prev_audit_hash` does not match the previous entry's `entry_hash`.
3. **Content Tampering:** Recalculated SHA-256 digest differs from recorded `entry_hash`.
4. **State Machine Violations:** Transitions in the ledger violate state rules.

### 4.2 Recovering from Safe Quarantine
When `safe_quarantine=True`, the service enters quarantine mode:
- `GET /health` returns `state: "UNHEALTHY"`.
- `details.quarantine_reason` describes the exact corruption sequence number.

#### Step-by-Step Diagnostic & Recovery Procedure:
1. **Query Quarantine Diagnostics:**
   ```powershell
   Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/health" | Select-Object -ExpandProperty details
   ```
2. **Inspect Corrupted Audit Entry:**
   Open the database and inspect the entry identified in the error message:
   ```powershell
   python -c "
   import sqlite3, json
   conn = sqlite3.connect('data/approval_service.db')
   cur = conn.execute('SELECT sequence_number, entry_hash, payload_json FROM audit_entries ORDER BY sequence_number DESC LIMIT 5;')
   for r in cur.fetchall(): print(r[0], r[1])
   "
   ```
3. **Restore from Clean Backup:**
   If the database was corrupted by disk failure or unauthorized tampering, restore from the latest verified backup:
   ```powershell
   Copy-Item "data/backup_approval_service.db" "data/approval_service.db" -Force
   ```
4. **Restart Service:** Restart the service and verify `state: "HEALTHY"`.

---

## 5. Architectural & Deployment Limitations

### 5.1 Multi-Process In-Memory Caching
- `ApprovalService` maintains an in-memory dictionary cache (`_recommendations`, `_alerts`, `_approvals`) synced with SQLite.
- If multiple separate Python processes (e.g. multiple Gunicorn worker processes) point to the same SQLite database without process coordination, in-memory caches will drift out of sync.
- **Guidance:** In the current prototype architecture, deploy `ApprovalHttpServer` as a **single multi-threaded process** (`ThreadedHTTPServer`). For multi-process clustering, use a shared caching layer (Redis) or refactor storage to query SQLite directly on each read.

### 5.2 Absence of CLI Entrypoint in `runner.py`
- [`runner.py`](file:///D:/IBM/Module%204/Module%204/services/approval/runner.py) is designed as an importable module library. Executing `python services/approval/runner.py` directly does nothing and exits cleanly without error.
- **Guidance:** Follow the exact commands in [`docs/STARTUP_AND_SHUTDOWN.md`](file:///D:/IBM/Module%204/Module%204/docs/STARTUP_AND_SHUTDOWN.md) to launch the server using inline Python or a launcher script.

### 5.3 Production Deployment Requirements
For production field deployment beyond the laptop research prototype:
1. **Deploy Behind Reverse Proxy:** Place Module 4 behind Nginx, Caddy, or Envoy to provide TLS 1.3 encryption, rate limiting, and HTTP/2 buffering.
2. **Migrate to PostgreSQL for Enterprise Scale:** While SQLite WAL mode handles 500+ ops/sec easily, multi-node active-active architectures require migrating `ApprovalStorageProtocol` to PostgreSQL.
3. **External Secrets Management:** Do not store `MODULE4_API_KEY` in plain text environment files; inject secrets via HashiCorp Vault or Kubernetes Secrets.
