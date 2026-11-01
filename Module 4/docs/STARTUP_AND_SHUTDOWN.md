# Module 4: Startup and Shutdown Guide

> **Service:** Central AI & Human Approval Service  
> **Default Port:** `8004` (`http://127.0.0.1:8004`)  
> **Authoritative Root:** `D:\IBM\Module 4\Module 4`  
> **Related Document:** [Configuration Guide (`docs/CONFIGURATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/CONFIGURATION.md)

---

## 1. Overview of Execution Modes

Module 4 supports three primary execution patterns:

1. **Standalone In-Memory Acceptance Demo:** Validates all six core decision scenarios in a single self-contained script.
2. **REST API Server (SQLite Persistent Mode):** Standard production mode storing alerts, recommendations, approvals, and audit entries in SQLite with WAL mode.
3. **REST API Server (In-Memory Ephemeral Mode):** Lightweight mode for rapid testing and continuous integration without database disk I/O.

---

## 2. Running the Acceptance Demo

The acceptance demo is located in [`services/approval/demo.py`](file:///D:/IBM/Module%204/Module%204/services/approval/demo.py). It demonstrates:
- Scenario 1: Normal alert ingestion, recommendation proposal, and human approval.
- Scenario 2: Benign alert rejection with justification logging.
- Scenario 3: Corrupted / forged evidence hash rejection and audit record creation.
- Scenario 4: Unauthorized role rejection via RBAC policy.
- Scenario 5: Dynamic invalidation when telemetry changes mid-stream.
- Scenario 6: Cryptographic SHA-256 audit ledger chain verification.

### Command (PowerShell)

```powershell
cd "D:\IBM\Module 4\Module 4"
$env:PYTHONPATH = "D:\IBM\Module 4\Module 4"

python services/approval/demo.py
```

*Expected Exit Code:* `0` (Success).

---

## 3. Starting the HTTP REST API Server

> **IMPORTANT ARCHITECTURAL NOTE:**  
> The file [`services/approval/runner.py`](file:///D:/IBM/Module%204/Module%204/services/approval/runner.py) defines the classes `ApprovalServiceRunner` and `ApprovalHttpServer`. It does not contain an assumed hardcoded CLI entrypoint (`if __name__ == '__main__':`). The server is started cleanly using Python initialization commands or scripts as documented below.

### Method A: One-Line PowerShell Execution (Foreground)

You can launch the server directly from PowerShell using an inline Python command:

```powershell
cd "D:\IBM\Module 4\Module 4"
$env:PYTHONPATH = "D:\IBM\Module 4\Module 4"

python -c "
from services.approval.runner import ApprovalHttpServer, ApprovalServiceRunner
import time, signal, sys

runner = ApprovalServiceRunner(db_path='data/approval_service.db')
server = ApprovalHttpServer(runner, host='127.0.0.1', port=8004)
server.start()
print('Module 4 Approval Server running at http://127.0.0.1:8004 (Press Ctrl+C to stop)...')

try:
    while True:
        time.sleep(1)
except KeyboardInterrupt:
    print('\nStopping server...')
    server.stop()
    print('Server stopped gracefully.')
"
```

### Method B: Dedicated Python Launcher Script

If you prefer a clean multi-line script, create a local runner script (e.g. `start_service.py`):

```python
"""Local launcher for Module 4 Approval Service."""
import os
import sys
import time

# Ensure Module 4 root is in sys.path
sys.path.insert(0, os.path.abspath("."))

from services.approval.runner import ApprovalHttpServer, ApprovalServiceRunner
from services.approval.service import ApprovalService
from services.approval.storage import SQLiteApprovalStorage

def main():
    # 1. Initialize SQLite persistence
    storage = SQLiteApprovalStorage(db_path="data/approval_service.db")

    # 2. Initialize Approval Service Coordinator
    service = ApprovalService(
        storage=storage,
        policy_version="1.0.0",
        producer_id="module-4-approval-service",
        safe_quarantine=True
    )

    # 3. Initialize Ingress Runner
    runner = ApprovalServiceRunner(service=service)

    # 4. Initialize and start HTTP server
    server = ApprovalHttpServer(
        runner=runner,
        host="127.0.0.1",
        port=8004
    )
    server.start()
    print("Module 4 Approval Service listening on http://127.0.0.1:8004")

    # Keep main thread alive
    try:
        while True:
            time.sleep(1)
    except KeyboardInterrupt:
        print("\nShutting down Module 4 server...")
        server.stop()
        print("Module 4 shutdown complete.")

if __name__ == "__main__":
    main()
```

Run via:

```powershell
python start_service.py
```

---

## 4. Configuring Storage Backends

### SQLite Persistent Mode (Production Standard)

In SQLite mode, all alerts, recommendations, decisions, and audit entries are persisted to disk. Immutability triggers and WAL journaling are enabled automatically:

```python
from services.approval.storage import SQLiteApprovalStorage
from services.approval.service import ApprovalService
from services.approval.runner import ApprovalServiceRunner, ApprovalHttpServer

storage = SQLiteApprovalStorage(db_path="data/approval_service.db")
service = ApprovalService(storage=storage)
runner = ApprovalServiceRunner(service=service)
server = ApprovalHttpServer(runner, host="127.0.0.1", port=8004)
server.start()
```

### In-Memory Storage Mode (Fast Testing Double)

In-memory mode stores all state in ephemeral Python dictionaries and lists. Ideal for automated test suites or isolated sandbox environments:

```python
from services.approval.storage import InMemoryApprovalStorage
from services.approval.service import ApprovalService
from services.approval.runner import ApprovalServiceRunner, ApprovalHttpServer

storage = InMemoryApprovalStorage()
service = ApprovalService(storage=storage)
runner = ApprovalServiceRunner(service=service)
server = ApprovalHttpServer(runner, host="127.0.0.1", port=8004)
server.start()
```

---

## 5. Health Check & Startup Verification

Once started, probe the service using the standardized health endpoint:

```powershell
Invoke-RestMethod -Method Get -Uri "http://127.0.0.1:8004/health" | ConvertTo-Json -Depth 4
```

*Expected output:*
```json
{
  "event_id": "8f3b2e1a-4c5d-6e7f-8a9b-0c1d2e3f4a5b",
  "service_id": "module-4-approval-service",
  "state": "HEALTHY",
  "version": "1.0.0",
  "checked_at": "2026-11-01T12:00:00.000000+00:00",
  "details": {
    "quarantined": false,
    "quarantine_reason": null,
    "uptime_seconds": 12.34,
    "recommendations_count": 0,
    "alerts_count": 0,
    "approvals_count": 0,
    "storage_backend": "SQLiteApprovalStorage",
    "non_execution_policy": "STRICTLY_ENFORCED"
  }
}
```

If the health check returns `state: "HEALTHY"`, the service is fully operational and ready to process requests.

---

## 6. Clean Shutdown Procedures

Proper shutdown is critical to ensure that Write-Ahead Log (WAL) transactions are cleanly checkpointed and thread pools are gracefully joined.

### Foreground Shutdown

If running in a foreground terminal, press **`Ctrl + C`**. The signal handler intercepts the interrupt, executes `server.stop()`, and exits cleanly.

### In-Code Programmatic Shutdown

When embedding Module 4 in test fixtures or lifecycle managers:

```python
# Gracefully shutdown server and join daemon threads
server.stop()

# Close SQLite connection pool
service.storage.close()
```

### What `server.stop()` Does

1. Calls `self.server.shutdown()`, terminating active socket listening loops.
2. Calls `self.server.server_close()`, releasing port 8004 immediately.
3. Joins the background server thread (`self._thread.join(timeout=2.0)`).
4. Commits remaining WAL frames to the SQLite database.

---

## 7. Background Process Handling in Windows PowerShell

To run Module 4 as a persistent background process during testing:

### Starting as a PowerShell Background Job

```powershell
$job = Start-Job -ScriptBlock {
    $env:PYTHONPATH = "D:\IBM\Module 4\Module 4"
    python -c "
from services.approval.runner import ApprovalHttpServer, ApprovalServiceRunner
import time
runner = ApprovalServiceRunner(db_path='data/approval_service.db')
server = ApprovalHttpServer(runner, host='127.0.0.1', port=8004)
server.start()
while True: time.sleep(1)
"
}

# Verify job is running
Get-Job -Id $job.Id
```

### Stopping the Background Job

```powershell
Stop-Job -Id $job.Id
Remove-Job -Id $job.Id
```

### Alternative: Dedicated Separate Terminal Window

```powershell
Start-Process powershell -ArgumentList "-NoExit", "-Command", "cd 'D:\IBM\Module 4\Module 4'; `$env:PYTHONPATH='D:\IBM\Module 4\Module 4'; python start_service.py"
```

---

## 8. Module 3 Connectivity & Integration Requirements

Module 4 is designed to integrate seamlessly with **Module 3 (Domain Fusion & Explainable Risk)**:

### Default Address & Port Alignment

- Module 3 default service address: `http://localhost:8003`.
- Module 4 poller target: `http://localhost:8003/alerts`.

### Standalone vs Connected Operation

1. **Standalone Mode:** Module 4 does **not** require Module 3 to be running to start up or process decisions. It can operate autonomously, ingesting alerts directly via `POST /alerts/domain` and responding to COP queries.
2. **Active Polling Mode:** When `POST /poll/module3` is invoked, Module 4 attempts to connect to Module 3:
   - If Module 3 is active: Returns HTTP 200 with generated recommendations.
   - If Module 3 is offline: Returns HTTP 502 Bad Gateway (`Module 3 upstream connection failed`). Module 4 remains healthy and does not crash.

### Starting Module 3 for Live Inter-Module Integration

If you wish to test live inter-module integration, start Module 3 in a separate terminal:

```powershell
cd "D:\IBM\IBM-project\Module-3"
.\.venv\Scripts\Activate.ps1
uvicorn src.main:app --host 0.0.0.0 --port 8003
```

Once Module 3 is live, trigger Module 4 polling:

```powershell
Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8004/poll/module3"
```
