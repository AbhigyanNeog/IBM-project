# Module 4: Security and Authentication Specification

> **Service:** Central AI & Human Approval Service  
> **Authoritative Implementations:**  
> - Ingress Authentication: [`services/approval/runner.py`](file:///D:/IBM/Module%204/Module%204/services/approval/runner.py)  
> - Role-Based Authorization: [`services/approval/auth.py`](file:///D:/IBM/Module%204/Module%204/services/approval/auth.py)  
> - Audit Cryptography: [`services/approval/audit.py`](file:///D:/IBM/Module%204/Module%204/services/approval/audit.py)  
> **Related Document:** [Configuration Reference (`docs/CONFIGURATION.md`)](file:///D:/IBM/Module%204/Module%204/docs/CONFIGURATION.md)

---

## 1. Security Architecture & Threat Model

Module 4 operates in an air-gapped, dual-compliant research prototype environment. It enforces a defense-in-depth architecture across three distinct security boundaries:

```
+-----------------------------------------------------------------------------------+
| LAYER 1: TRANSPORT & SERVICE INGRESS SECURITY                                    |
| - Constant-time Bearer token verification (secrets.compare_digest)                |
| - Configurable route protection (MODULE4_API_KEY, MODULE4_PROTECT_READS)          |
| - Request stream draining (WinError 10053 socket reset mitigation)               |
+-----------------------------------------------------------------------------------+
                                         │
                                         ▼
+-----------------------------------------------------------------------------------+
| LAYER 2: DOMAIN AUTHORIZATION & RBAC (Role-Based Access Control)                  |
| - Independent verification of operator roles and task allowances                  |
| - Authoritative risk clearance hierarchy (CRITICAL > HIGH > MEDIUM > LOW)         |
| - Separation of calling-service auth from human operator identity                 |
+-----------------------------------------------------------------------------------+
                                         │
                                         ▼
+-----------------------------------------------------------------------------------+
| LAYER 3: DATA INTEGRITY & AUDIT CRYPTOGRAPHY                                      |
| - Canonical SHA-256 evidence hashing binding alerts to proposals                  |
| - Append-only, tamper-evident audit ledger with cryptographic hash chaining       |
| - Engine-level SQLite immutability triggers (prohibiting UPDATE and DELETE)        |
| - Startup integrity verification with safe quarantine mode                        |
+-----------------------------------------------------------------------------------+
```

---

## 2. Ingress Transport Security (Bearer Authentication)

### 2.1 Configuration
Transport security is governed by environment variables in [`runner.py`](file:///D:/IBM/Module%204/Module%204/services/approval/runner.py):
- `MODULE4_API_KEY` / `MODULE4_BEARER_TOKEN`: Defines the shared secret required in the `Authorization: Bearer <token>` header.
- When omitted or empty, transport authentication is **disabled**, permitting open access for local development and unit tests.
- When set, all state-modifying `POST` endpoints (`/alerts/domain`, `/events/domain-alert`, `/poll/module3`, `/decisions`, `/decisions/approval`) strictly require a valid Bearer token.

### 2.2 Constant-Time Evaluation
To eliminate timing attacks where an adversary measures string comparison latency byte-by-byte to deduce tokens, `runner.py` uses Python's standard library `secrets.compare_digest`:

```python
incoming_token = parts[1].strip()
if not secrets.compare_digest(incoming_token, effective_token):
    # Returns HTTP 401 Unauthorized
```

### 2.3 Stream Draining & Socket Reset Protection
Under Windows, if an HTTP server returns an HTTP 401 error and closes or resets the connection before the client finishes writing the request body, the operating system raises a connection reset error (`[WinError 10053] An established connection was aborted by the software in your host machine`).

To guarantee transport reliability, `runner.py` explicitly drains incoming request bytes before evaluating authentication:

```python
content_length = int(self.headers.get("Content-Length", 0))
body_bytes = self.rfile.read(content_length) if content_length > 0 else b""
if not self._check_authenticated():
    return
```

### 2.4 Read-Route Protection (`MODULE4_PROTECT_READS`)
- By default, `GET /cop`, `GET /operational-picture`, and `GET /recommendations` are unauthenticated to allow local dashboards and monitoring consoles to display situational awareness without managing credentials.
- When `MODULE4_PROTECT_READS=true` is set, read endpoints enforce the same Bearer token requirements as write endpoints.
- `GET /health` and `OPTIONS` preflight requests **always remain unauthenticated** to enable infrastructure health monitoring.

---

## 3. Separation of Service Authentication vs. Operator Identity

> **IMPORTANT SECURITY DISTINCTION:**  
> **Bearer token authentication verifies the calling transport service (e.g. Module 5 UI Backend), NOT the individual human operator.**  
> Module 4 does not implement Public Key Infrastructure (PKI) operator digital signatures or X.509 certificates.

1. **Service Authentication (Transport Level):**
   - Proves that the HTTP request originated from an authorized client possessing the shared secret.
2. **Operator Identity (Application Level):**
   - The fields `operator_id` (e.g. `"OPR-SARAH"`) and `role` (e.g. `"AUTHORIZED_OPERATOR"`) inside JSON payloads are declarative claims submitted by the operator interface.
   - Module 4 evaluates whether the *claimed role* has sufficient permissions under the active RBAC policy to authorize the action.
   - Authenticating the individual human operator (via Multi-Factor Authentication, Single Sign-On, or CAC/PIV smart cards) is the architectural responsibility of the upstream UI/gateway (Module 5), not Module 4.

---

## 4. Role-Based Access Control (RBAC) & Risk Hierarchy

Domain authorization is managed by [`ConfigurableAuthorizationPolicy`](file:///D:/IBM/Module%204/Module%204/services/approval/auth.py) and evaluated in the 14-point validation gate.

### 4.1 `RolePermission` Contract
Every configured role defines four authorization boundaries:
- `can_approve` (bool): Permitted to grant approval (`APPROVED`).
- `can_reject` (bool): Permitted to reject recommendations (`REJECTED`).
- `allowed_tasks` (Optional[Set[str]]): Specific subset of allowed actions (e.g. `{"inspect area"}`), or `None` to permit all 4 benign actions.
- `max_risk_level` (Optional[str]): Highest risk level the role is permitted to evaluate.

### 4.2 Authoritative Risk Clearance Hierarchy
Risk levels are evaluated strictly against the numeric hierarchy defined in [`auth.py`](file:///D:/IBM/Module%204/Module%204/services/approval/auth.py#L20-L26):

$$\text{CRITICAL (Rank 4)} > \text{HIGH (Rank 3)} > \text{MEDIUM (Rank 2)} > \text{LOW (Rank 1)}$$

```python
max_rank = RISK_HIERARCHY.get(permission.max_risk_level.upper(), 99)
target_rank = RISK_HIERARCHY.get(risk_level.upper(), 0)
if target_rank > max_rank:
    # Denied: Role maximum risk clearance is insufficient
```

### 4.3 Default Allow vs. Default Deny
- `default_allow = False` (Standard): Unrecognized roles are rejected with `UNAUTHORIZED_ROLE`.
- `default_allow = True` (Permissive Testing Double): Unrecognized roles are granted access with a logged policy notice.

---

## 5. Cryptographic Audit Tamper Detection & Safe Quarantine

### 5.1 Chained SHA-256 Ledger
Every decision attempt (both successful commitments and denied attempts) appends an immutable record:

$$\text{entry\_hash} = \text{sha256}(\text{canonical}(\text{fields} + \text{prev\_audit\_hash}))$$

- **Genesis Hash:** The first entry links to `sha256:` followed by 64 zeros.
- **Strict Canonicalization:** Uses sorted JSON keys and minimal separators `(',', ':')` to guarantee platform-independent digest stability.

### 5.2 SQLite Engine-Level Protection
Engine-level triggers (`prevent_audit_update` and `prevent_audit_delete`) abort any direct SQL modification of `audit_entries`, defeating compromised administrator connections.

### 5.3 Startup Replay Verification
During initialization, `verify_audit_ledger()` replays the entire database ledger:
1. Verifies sequence numbers $1, 2, \dots, N$ (detecting deleted rows).
2. Verifies hash-chain linkages ($\text{prev\_audit\_hash}_{i} == \text{entry\_hash}_{i-1}$).
3. Recalculates and verifies SHA-256 digests (detecting content alterations).
4. Verifies state transitions against the state machine.
5. Verifies decision ID replay prevention.

### 5.4 Safe Quarantine Safeguards
- If tampering is detected and `safe_quarantine = True` is configured:
  1. `ApprovalService.is_quarantined` is set to `True`.
  2. Health check returns `state: "UNHEALTHY"` and exposes the tamper diagnostics in `details.quarantine_reason`.
  3. COP queries report `system_status: "QUARANTINED"`.
  4. All write methods immediately raise `AuditIntegrityError`, blocking unauthorized state modifications while keeping diagnostic reads available.

---

## 6. Known Security Limitations & Trade-offs

1. **Shared Transport Secret:** The Bearer token is a single shared secret across all connecting service clients. Individual client certificates or asymmetric API keys are not implemented.
2. **Declarative Operator Identity:** As noted, operator IDs and roles are passed in JSON payloads without digital signatures (e.g. Ed25519/ECDSA).
3. **Unencrypted Database at Rest:** The SQLite database file (`approval_service.db`) is stored as standard plaintext on the local filesystem. At-rest encryption requires operating system full-disk encryption (BitLocker / LUKS) or SQLite SEE / SQLCipher.
4. **Transport Layer Security (TLS):** The standard library HTTP server binds to HTTP. For production deployments, it must be deployed behind an SSL/TLS reverse proxy (e.g., Nginx, Caddy, Envoy) to encrypt data in transit over physical networks.

---

## 7. STRIDE Threat and Mitigation Matrix

| Threat Category (STRIDE) | Specific Attack Vector | Architectural Mitigation in Module 4 |
| :--- | :--- | :--- |
| **Spoofing** | Adversary sends fake domain alerts pretending to be Module 3. | Canonical upstream evidence hash verification (`verify_module3_evidence_hash`); Bearer token authentication on `/alerts/domain`. |
| **Spoofing** | Adversary injects decisions without authorization. | Ingress Bearer token required on `/decisions`; constant-time token comparison; RBAC policy validation. |
| **Tampering** | Attacker modifies an active recommendation or evidence in flight. | Decisions must include exact `evidence_hash`. Mismatched hashes are rejected by the 14-point validation gate. |
| **Tampering** | Attacker modifies stored audit records directly in SQLite. | Engine-level triggers block `UPDATE`/`DELETE`; startup cryptographic chain verification detects tampering; triggers Safe Quarantine. |
| **Repudiation** | Operator claims they did not approve an action. | Immutable `AuditEntry` records operator ID, role, signature timestamp, evidence hash, and state transition in the cryptographic hash chain. |
| **Information Disclosure** | Unauthorized actors read active alerts and operational pictures. | Configurable read protection (`MODULE4_PROTECT_READS=true`) requires Bearer token on `/cop` and `/recommendations`. |
| **Denial of Service** | Attacker replays historical decisions to corrupt system state. | Idempotent replay protection caches IDs in memory and enforces primary key uniqueness on the `processed_decisions` table. |
| **Denial of Service** | Competing decisions cause database locking deadlocks. | SQLite WAL mode (`PRAGMA journal_mode = WAL`) and immediate write transactions (`BEGIN IMMEDIATE;`) eliminate deadlocks. |
| **Elevation of Privilege** | Low-privilege operator approves high-risk critical alert. | Authoritative four-tier risk hierarchy (`RISK_HIERARCHY`) strictly restricts approvals to roles with matching risk clearance. |
| **Operational Safety** | System accidentally triggers kinetic or autonomous weapons. | **Strict Non-Execution Invariant:** Code contains zero actuation interfaces and is restricted strictly to four benign proposals. |
