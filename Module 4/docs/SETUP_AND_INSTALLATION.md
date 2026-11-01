# Module 4: Setup and Installation Guide

> **Service:** Central AI & Human Approval Service  
> **Target Environment:** Windows 11 / Windows 10 (PowerShell 5.1 / 7+) or Linux (Ubuntu 22.04+)  
> **Authoritative Root:** `D:\IBM\Module 4\Module 4`  
> **Related Document:** [Startup and Shutdown Guide (`docs/STARTUP_AND_SHUTDOWN.md`)](file:///D:/IBM/Module%204/Module%204/docs/STARTUP_AND_SHUTDOWN.md)

---

## 1. Supported Python Version

Module 4 is developed and verified on:

- **Python Version:** Python **3.12.x** (Standard 64-bit CPython).
- **SQLite Version:** Built-in `sqlite3` (SQLite **3.45+**; verified on **3.49.1**).

Module 4 relies on Python 3.12 features including `datetime.timezone.utc`, `dataclasses(frozen=True)`, `types.MappingProxyType`, and standard library typing enhancements.

---

## 2. Dependency Architecture

### Core Runtime Dependencies: Zero External Packages

The entire core Module 4 production implementation is constructed **exclusively using the Python standard library**. It requires **zero** external pip packages for production deployment:

| Capability | Standard Library Module Used | Description |
| :--- | :--- | :--- |
| **Data Contracts** | `dataclasses`, `enum`, `typing` | Strongly typed frozen data models and schemas |
| **Database Persistence** | `sqlite3` | Full relational database with WAL mode and engine triggers |
| **HTTP Transport** | `http.server`, `socketserver` | High-concurrency multi-threaded HTTP server |
| **HTTP Client** | `urllib.request`, `urllib.parse` | Upstream Module 3 REST polling and health probes |
| **Cryptographic Hashing** | `hashlib` | SHA-256 evidence hashing and chained audit ledger |
| **Secure Authentication** | `secrets` | Constant-time digest comparison (`compare_digest`) |
| **Concurreny & Locks** | `threading` | Thread-safe locks (`threading.RLock`) for SQLite safety |
| **Deep Immutability** | `types.MappingProxyType` | Read-only operational picture snapshots |
| **Time & Identifiers** | `datetime`, `uuid` | RFC 4122 UUID generation and ISO-8601 timestamps |

### Automated Test Dependencies

Only the test suite requires third-party packages:

1. **`pytest`** (v8.0+): Test runner and discovery framework.
2. **`jsonschema`** (v4.20+): Used exclusively by [`test_service_health.py`](file:///D:/IBM/Module%204/Module%204/services/approval/tests/test_service_health.py) to validate emitted `ServiceHealth` payloads against `service_health.schema.json`.

---

## 3. Windows PowerShell Setup Instructions

Follow these step-by-step instructions to prepare your local development environment.

### Step 1: Open PowerShell and Navigate to Module 4

Open Windows PowerShell (Run as Administrator is *not* required):

```powershell
cd "D:\IBM\Module 4\Module 4"
```

Verify you are in the authoritative directory containing `services/`:

```powershell
Get-ChildItem -Directory
```

*Expected output:*
```text
Directory: D:\IBM\Module 4\Module 4

Mode                LastWriteTime         Length Name
----                -------------         ------ ----
d-----       01-11-2026     19:15                docs
d-----       01-11-2026     18:52                services
```

### Step 2: Configure Virtual Environment

You have two options for your virtual environment:

#### Option A: Use the Shared Project Virtual Environment (Recommended)

If the hierarchical AI repository is cloned, utilize the existing virtual environment:

```powershell
# Verify Python from the shared environment
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\python.exe" --version
```

#### Option B: Create a Dedicated Virtual Environment

Alternatively, create a clean dedicated virtual environment inside Module 4:

```powershell
# Create virtual environment with Python 3.12
py -3.12 -m venv .venv

# Activate the virtual environment
.\.venv\Scripts\Activate.ps1

# Verify active Python interpreter
python --version
```

If you created a new environment, install only the test dependencies:

```powershell
pip install pytest jsonschema
```

---

## 4. Configuring PYTHONPATH

Because Module 4 uses absolute package imports (`from services.approval...`), Python must know the location of the package root.

### Temporary Session Configuration (PowerShell)

In your current PowerShell window, set `$env:PYTHONPATH`:

```powershell
$env:PYTHONPATH = "D:\IBM\Module 4\Module 4"
```

To verify the variable is active:

```powershell
$env:PYTHONPATH
```

### Windows Command Prompt (`cmd.exe`)

```cmd
set PYTHONPATH=D:\IBM\Module 4\Module 4
```

### Linux / macOS (`bash` / `zsh`)

```bash
export PYTHONPATH="/path/to/Module 4/Module 4"
```

---

## 5. Verifying the Installation

### Test 1: Run Acceptance Demo (Zero Dependencies)

Verify the core engine and state machine by running the self-contained demonstration:

```powershell
python services/approval/demo.py
```

*Expected output:* The script will execute 6 scenarios (Approval, Rejection, Tampered Evidence Rejection, Unauthorized Role Rejection, Dynamic Invalidation, Audit Verification) and output:

```text
============================================================
FINAL AUDIT VERIFICATION
============================================================
Audit valid: True
Entries checked: 6
Errors detected: 0
============================================================
DEMO COMPLETE
============================================================
```

### Test 2: Run Contract Alignment Tests

Verify that data contracts and serialization operate correctly:

```powershell
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests/test_contracts.py -v
```

*Expected output:* 8 passed in ~0.05s.

### Test 3: Run Full Automated Test Suite

Run the complete regression suite across all 15 test files:

```powershell
& "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests -q
```

*Expected output:*
```text
.............................................................. [ 30%]
...................................................................... [ 64%]
........................................................................ [100%]
204 passed, 12 subtests passed in 16.75s
```

---

## 6. Troubleshooting Common Setup Errors

### Issue 1: `ModuleNotFoundError: No module named 'services'`

- **Symptom:** Running tests or Python scripts results in:
  ```text
  ModuleNotFoundError: No module named 'services'
  ```
- **Root Cause:** The `PYTHONPATH` environment variable is either unset or pointing to the wrong folder.
- **Resolution:** Execute in PowerShell:
  ```powershell
  $env:PYTHONPATH = "D:\IBM\Module 4\Module 4"
  ```
  Ensure you do not point to `D:\IBM\Module 4\Module 4\services`; point to the directory *containing* `services`.

### Issue 2: Script Execution Disabled in PowerShell (`PSSecurityException`)

- **Symptom:** Activating the virtual environment displays:
  ```text
  File ...\Activate.ps1 cannot be loaded because running scripts is disabled on this system.
  ```
- **Root Cause:** Windows PowerShell execution policy restricts unsigned scripts by default.
- **Resolution:** Set the execution policy for your current user process:
  ```powershell
  Set-ExecutionPolicy -ExecutionPolicy RemoteSigned -Scope Process
  .\.venv\Scripts\Activate.ps1
  ```

### Issue 3: `ImportError: cannot import name 'jsonschema'`

- **Symptom:** Running `test_service_health.py` fails with missing `jsonschema`.
- **Root Cause:** Executing with a Python interpreter that does not have test dependencies installed.
- **Resolution:** Run tests using the venv executable where `jsonschema` is installed:
  ```powershell
  & "D:\IBM\IBM-project\Module-3\.venv\Scripts\pytest.exe" services/approval/tests
  ```
  Or install it into your active environment with `pip install jsonschema`.
