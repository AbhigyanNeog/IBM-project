# Module 6: STRIDE Threat Model & Security Assessment

**Project:** Module 6 Integration Bus, Deployment and Assurance  
**Target Environment:** Controlled Tabletop Research Prototype / PS-1 Air-Gapped Hierarchical AI System  
**Framework:** Microsoft STRIDE (Spoofing, Tampering, Repudiation, Information Disclosure, Denial of Service, Elevation of Privilege)  
**Status:** Living Architectural Security Assessment  
**Contract Version:** Frozen Version 1 (`schemas/v1/*`, `schemas/registry.json`)  

---

## 1. Executive Summary & Operational Context

This document establishes a practical STRIDE threat model for the **Module 6 Integration Bus and Common Data Contracts** subsystem within the Hierarchical AI Research Prototype.

### 1.1 Prototype Operational Context
Module 6 is designed as a **controlled tabletop research prototype** operating either in local developer workstations (`laptop` profile), shared team integration environments (`team` profile), or isolated simulated air-gap facilities (`offline` profile).

> [!CAUTION]
> **Prototype Assurance Boundary**:
> Module 6 is **NOT** a hardened, zero-trust, multi-tenant enterprise system. In accordance with project assurance guidelines:
> - The integration bus operates unauthenticated and unencrypted over local loopback (`127.0.0.1`) or a local Docker bridge.
> - Message envelopes do not contain asymmetric cryptographic signatures or sender attestation.
> - Trust is established via local process confinement, frozen schema contract validation, and offline cryptographic artifact verification.
> - No claim is made that the prototype is immune to local host compromise or unauthorized local network access.

---

## 2. Architecture & Trust Boundaries

### 2.1 System Architecture & Data Flow

```mermaid
flowchart TB
    subgraph TB1["Trust Boundary 1: Local Host / Container Network Boundary"]
        subgraph PRODUCERS["Message Producers (Modules 1-5)"]
            M1["Module 1: Acquisition (SourceFrame)"]
            M2["Module 2: Unit AI (UnitEvent)"]
            M3["Module 3: Fusion (DomainAlert)"]
            M4["Module 4: Decision (ApprovalDecision)"]
            M5["Module 5: Operations (ServiceHealth)"]
        end

        subgraph BUS_SUBSYSTEM["Module 6 Integration Bus Core"]
            VAL["Schema Validation Engine\n(Draft-07, AdditionalProps=False)"]
            NATS["NATS JetStream Broker\n(Port 4222 Plaintext TCP)"]
            MON["HTTP Monitoring\n(Port 8222 /healthz, /varz)"]
            HEALTH["Service Health Aggregator\n(In-Memory Snapshot & Timeout)"]
        end

        subgraph STORAGE["Local Storage & Persistent Media"]
            JSONL["JSONL Capture / Replay Logs"]
            JS_STORE["JetStream File Storage\n(.nats_data_native / Volume)"]
            DATASETS["Dataset Archives & Synthetic Fixtures"]
            RELEASE["Signed Release Manifest & Detached Sig"]
        end
    end

    subgraph TB2["Trust Boundary 2: External / LAN (Team Profile Only)"]
        LAN_CLIENT["Sibling Module Containers / LAN Clients (0.0.0.0:4222)"]
    end

    M1 -->|build_envelope + validate| VAL
    M2 -->|build_envelope + validate| VAL
    M3 -->|build_envelope + validate| VAL
    M4 -->|build_envelope + validate| VAL
    M5 -->|build_envelope + validate| VAL

    VAL -->|Publish| NATS
    NATS -->|Deliver to Subscribers| PRODUCERS
    NATS -->|Record Messages| JS_STORE
    NATS -->|Record Stream| JSONL
    JSONL -->|Replay Engine| VAL

    NATS -->|hev.v1.service.health| HEALTH
    NATS --- MON

    LAN_CLIENT -.->|Unauthenticated TCP (Team)| NATS
```

### 2.2 Trust Boundary Identification

| Boundary ID | Name | Description | Threat Exposure |
|---|---|---|---|
| **TB-1** | **Host Process Boundary** | Memory space and IPC among Python processes on the host workstation. | High trust: Assumes host operating system kernel and local user account are uncompromised. |
| **TB-2** | **Inter-Process / Local Network Boundary** | TCP sockets connecting clients to `127.0.0.1:4222` and `127.0.0.1:8222`. | Medium trust: Any local process running under any user account can connect to port 4222. |
| **TB-3** | **LAN / Docker Bridge Boundary (Team Profile)** | External network exposure when NATS listens on `0.0.0.0:4222`. | Low trust: Any device or container on the subnet/bridge can publish or sniff traffic. |
| **TB-4** | **Filesystem Storage Boundary** | Local disk storage containing schemas, manifests, datasets, and release artifacts. | Medium trust: Subject to local file tampering if permissions are unmanaged. |

---

## 3. Component Inventory & Asset Characterization

The threat model evaluates the nine primary architectural components of Module 6:

1. **NATS Integration Bus**: Core message router and JetStream persistent event store (`HEV_EVENTS`).
2. **Message Publishers and Subscribers**: Component adapters and client libraries emitting and consuming v1 contracts.
3. **Schema Validation Engine**: Strict JSON Schema validator enforcing envelope and payload compliance.
4. **Dataset Ingestion & Checksum Verification**: Offline dataset readers, synthetic fallback fixtures, and SHA-256 verifiers.
5. **Capture and Replay Subsystem**: JSONL disk serialization, deserialization, and deterministic replay engine.
6. **Service Health Aggregator**: In-memory health tracker monitoring heartbeat timeouts and failure states.
7. **Deployment Configuration**: Docker Compose profiles (`laptop`, `team`, `offline`) and native process managers.
8. **Release Artifacts and Signing**: Canonical 47-artifact release manifest and ECDSA P-256 detached signature.
9. **Operator-Facing Integration Boundaries**: CLI commands (`module6-bus`, `module6-capture`, etc.) and HTTP monitoring.

---

## 4. Comprehensive STRIDE Threat Catalog

### 4.1 Spoofing (Impersonating something or someone else)

| Threat ID | Asset / Component | Threat Scenario | Potential Impact | Existing Mitigation (Implemented) | Remaining Gap | Recommended Mitigation (Proposed) | Verification Evidence / Test Needed |
|---|---|---|---|---|---|---|---|
| **S-01** | **NATS Integration Bus** | Unauthorized rogue process connects to `nats://127.0.0.1:4222` without credentials. | Rogue client can inject arbitrary events or subscribe to sensitive message streams. | Port bound to loopback `127.0.0.1` in `laptop` and `offline` profiles; not exposed to external WAN. | NATS server is configured with unauthenticated client access (`no_auth_user` or no `accounts/users` block). | Configure NATS user credentials / NKey / token authentication in production deployments. | `tests/test_nats_config.py` verifies port bindings; `test_offline_recovery.py` verifies local bus connectivity. |
| **S-02** | **Message Publishers** | Malicious publisher generates message with forged `producer="module-1"` or false `run_id`. | Downstream decision models accept falsified sensor inputs or decisions believing they originated from Module 1. | Envelope schema enforces UUIDv4 `message_id`, UTC ISO-8601 timestamp, and non-empty string `producer`. | Envelope does **not** contain cryptographic signature or asymmetric public key of sender. | Add sender public key and Ed25519 signature to message envelope metadata in future contract revision. | `tests/test_envelope_schema.py` tests envelope structure validation; unit tests verify producer field presence. |
| **S-03** | **Service Health Aggregator** | Defective or malicious process publishes `ServiceHealth` claiming another module (`service_id="module-2"`) is healthy when it is down. | Aggregator displays false nominal health; operators fail to detect critical component crash. | Aggregator checks `payload.service_id` and rejects out-of-order older timestamps (`observed_at`). | Any connected publisher can submit health records for any arbitrary `service_id`. | Implement publisher identity to `service_id` binding via NATS subject permissions or client certs. | `tests/test_health.py` and `test_offline_recovery.py` test health state updates and timestamp monotonicity. |
| **S-04** | **Release Artifact Signing** | Attacker substitutes modified release manifest along with a freshly generated public key. | Consumer verifies release against attacker's key, accepting malicious binaries or schemas. | Detached ECDSA P-256 signature is verified against `release/release_public_key.pem`; all 47 files verified. | Public key is stored in the repository root without a signed X.509 certificate chain or pinned CA trust root. | Pin public key out-of-band in consumer deployment configurations or use Sigstore/Cosign with transparency log. | `tests/test_release_signing.py::test_reject_verification_with_wrong_public_key` tests rejection of untrusted keys. |

---

### 4.2 Tampering (Modifying data or code)

| Threat ID | Asset / Component | Threat Scenario | Potential Impact | Existing Mitigation (Implemented) | Remaining Gap | Recommended Mitigation (Proposed) | Verification Evidence / Test Needed |
|---|---|---|---|---|---|---|---|
| **T-01** | **Schema Validation Engine** | Publisher sends malformed, truncated, or schema-violating payload over NATS. | Receiver crashes, deserializer throws unhandled exceptions, or undefined model state occurs. | Validation engine validates envelope and payload against frozen JSON schemas with `additionalProperties: false`. | If `validate=False` is passed to publisher or subscriber, malformed data can bypass local checks. | Enforce server-side schema validation (NATS JetStream JSON schema validation or API gateway filter). | `tests/test_validation_engine.py` (30 tests) and `tests/test_payload_schemas.py` (37 tests) prove rejection. |
| **T-02** | **Dataset Ingestion Workflow** | Local dataset archive is modified or corrupted on disk prior to benchmark ingestion. | Model trains or evaluates on manipulated, poisoned, or corrupt ground truth data. | `DatasetManifest.verify_dataset_checksum()` computes SHA-256 in 64KB chunks against `manifest.json`. | The local `datasets/manifest.json` file could itself be modified if local filesystem write access is compromised. | Verify `datasets/manifest.json` against `release/release_manifest.json` before initiating dataset runs. | `tests/test_dataset_foundation.py` and `tests/test_mot17_adapter.py` test checksum calculation and validation. |
| **T-03** | **JSONL Capture Files** | Attacker edits saved `.jsonl` audit file on disk to alter recorded event payloads or timestamps. | Replay produces falsified test execution; audit trails cannot be verified for forensic integrity. | `MessageReplayer` strictly validates schema contract and envelope integrity on every line during replay. | Valid schema syntax does not prevent semantic alterations or record deletion from `.jsonl` files. | Implement cryptographic hash-chaining (Merkle tree / RFC 6962) or HMAC per line in capture files. | `tests/test_capture_replay.py` verifies rejection of invalid lines and schema non-compliance during replay. |
| **T-04** | **Release Artifacts** | Malicious change introduced to Python code, schemas, or configs prior to deployment. | Backdoor or vulnerability introduced into air-gapped deployment environment. | `verify_release.py` validates SHA-256 digests and byte counts of all 47 release files against signed manifest. | Unsigned files outside the 47 tracked release artifacts are not validated by `verify_release.py`. | Include automated directory traversal integrity checking to alert on unexpected untracked files. | `tests/test_release_signing.py::test_reject_modified_artifact_content` verifies checksum failure detection. |

---

### 4.3 Repudiation (Claiming you didn't do something)

| Threat ID | Asset / Component | Threat Scenario | Potential Impact | Existing Mitigation (Implemented) | Remaining Gap | Recommended Mitigation (Proposed) | Verification Evidence / Test Needed |
|---|---|---|---|---|---|---|---|
| **R-01** | **Approval Decisions & Commands** | Operator or Module 4 issues critical `ApprovalDecision`, then denies authorizing the action. | Lack of accountability for high-consequence autonomous actions (weapons release, actuation). | Envelope captures `producer`, `run_id`, `message_id`, and `produced_at` timestamp. JetStream records stream seq. | Envelope has no asymmetric digital signature; any module could have forged the `producer` field. | Implement mandatory digital signing on high-consequence messages (`ApprovalDecision`, `DecisionStatus`). | `tests/test_payload_schemas.py` tests `ApprovalDecision` schema compliance; no signature field in v1 schema. |
| **R-02** | **NATS JetStream Audit History** | Disputed event publication where producer claims message was lost or never transmitted. | Unable to determine whether message failure occurred at producer, bus, or consumer layer. | JetStream provides persistent, append-only message logging with monotonically increasing sequence numbers (`seq`). | Stream retention policy can purge older messages (`limits` retention); in-memory streams lose history on restart. | Configure file-backed stream storage with explicit retention quotas (`max_age` / `max_bytes`) for auditability. | `tests/test_nats_integration.py` verifies JetStream sequence acknowledgement and persistence. |
| **R-03** | **Service Health Logging** | Service crashes intermittently but denies failure history after restarting and publishing `healthy`. | Root cause analysis cannot identify intermittent faults or cascading system instability. | `HealthAggregator` maintains timestamped history of last observed report and detects missed intervals (`stale`). | Health history is maintained in-memory only; history is lost if the aggregator process restarts. | Persist health state transitions to a durable append-only log or dedicated JetStream audit subject. | `tests/test_health.py` tests in-memory record tracking and transition detection; `test_offline_recovery.py` tests staleness. |

---

### 4.4 Information Disclosure (Exposing information to unauthorized individuals)

| Threat ID | Asset / Component | Threat Scenario | Potential Impact | Existing Mitigation (Implemented) | Remaining Gap | Recommended Mitigation (Proposed) | Verification Evidence / Test Needed |
|---|---|---|---|---|---|---|---|
| **I-01** | **NATS Integration Bus** | Passive eavesdropper on the local host or team subnet sniffs TCP packets on port 4222. | Unauthorized visibility into sensitive mission data, operational coordinates, or alerts. | In `laptop` and `offline` profiles, NATS is strictly bound to `127.0.0.1` loopback or isolated internal bridge. | In `team` profile, NATS listens on `0.0.0.0:4222` using unencrypted plaintext TCP (no TLS). | Enable TLS encryption (`tls` block in `nats.conf`) with mutual authentication (mTLS) for multi-host setups. | `tests/test_nats_config.py` verifies loopback binding in offline and laptop configurations. |
| **I-02** | **HTTP Monitoring Endpoint** | Unauthenticated user queries `http://127.0.0.1:8222/varz` or `/connz`. | Leakage of operational metadata: connected clients, message counts, rates, and internal topology. | Port 8222 is bound to `127.0.0.1` (loopback only) across all profiles; no external internet route. | Anyone with local host access or container bridge access can query monitoring endpoints without credentials. | Add HTTP basic auth or token authentication to NATS monitoring port or disable monitoring in sensitive runs. | `scripts/manage_native_nats.py` tests `/healthz` accessibility; no authentication required. |
| **I-03** | **Data at Rest (JSONL & JetStream)** | Unauthorized user accesses workstation filesystem to read `.jsonl` capture files or JetStream storage. | Exposure of historical mission feeds, track data, synthetic datasets, and operational telemetry. | Sensitive private keys are excluded via `.gitignore` (`.release_keys/`, `*.pem`, `*.key`). | Raw JSONL captures and JetStream data files (`.nats_data_native/`) are stored as unencrypted plaintext on disk. | Utilize OS-level volume encryption (BitLocker / LUKS) or application-level payload encryption. | `tests/test_release_signing.py::test_private_keys_are_gitignored_and_not_in_release` confirms key isolation. |
| **I-04** | **Air-Gap Data Exfiltration** | Software running in `offline` mode inadvertently establishes outbound cloud connections. | Breach of PS-1 air-gap compliance; classified or proprietary operational telemetry leaked. | `deployments/offline/docker-compose.yml` specifies `internal: true` bridge (no gateway); adapters load local files only. | Software container controls do not prevent host-level exfiltration if host has physical network connection. | Enforce physical network cable disconnection and hardware wireless radio disablement (physical air-gap). | `scripts/demo_offline_dataset.py` and `tests/test_offline_recovery.py` test poisoned socket connection blocking. |

---

### 4.5 Denial of Service (Denying service to valid users)

| Threat ID | Asset / Component | Threat Scenario | Potential Impact | Existing Mitigation (Implemented) | Remaining Gap | Recommended Mitigation (Proposed) | Verification Evidence / Test Needed |
|---|---|---|---|---|---|---|---|
| **D-01** | **NATS Integration Bus** | High-rate publisher floods JetStream with millions of messages or huge payloads. | Server memory exhaustion, message drops, broker crash, or starvation of legitimate modules. | JetStream stream has configured storage limits (`max_bytes`, `max_msgs`, `discard: old`); Team profile caps payloads at 8MB. | Default local NATS configuration does not enforce per-client publishing rate limits or connection quotas. | Implement client-level rate limits via NATS account limits or traffic-shaping sidecars. | `tests/test_nats_config.py` verifies `max_payload` settings in `deployments/team/nats.conf`. |
| **D-02** | **Schema Validation Engine** | Adversary submits deeply nested or oversized JSON payloads to exhaust validation CPU/memory. | High CPU consumption, event loop blocking in async Python bus, degraded throughput. | Schemas enforce maximum string lengths, value ranges, and `additionalProperties: false`. Maximum payload capped by NATS. | JSON parsing (`json.loads`) occurs before schema validation; extremely large payloads consume parsing memory. | Implement pre-parse byte-length guards on incoming raw message buffers before calling `json.loads`. | `tests/test_serializer.py` and `tests/test_validation_engine.py` test serialization and schema validation performance. |
| **D-03** | **Service Health Aggregator** | Defective service ceases sending heartbeats, or floods aggregator with rapid state flips. | Aggregator queue backlog, inaccurate system health picture, or resource starvation. | Aggregator processes reports asynchronously, tracks staleness via timestamps, and throttles stale checks. | Aggregator does not rate-limit incoming health reports from individual services. | Implement per-service token bucket rate limiting within `HealthAggregator`. | `tests/test_health.py` and `tests/test_offline_recovery.py` test heartbeat expiration and state transitions. |
| **D-04** | **NATS Broker Crash / Outage** | NATS server process crashes unexpectedly due to host resource limits or power interruption. | Total loss of inter-module communications; in-flight messages lost if stored only in memory. | JetStream supports file-backed persistence; durable consumers recover unacknowledged messages upon restart. | In `memory` storage mode, all stream state is lost on crash; automatic failover requires multi-node cluster. | Use `storage="file"` in high-assurance profiles; configure multi-node NATS JetStream clustering (Raft quorum). | `tests/test_offline_recovery.py::test_nats_interruption_and_durable_recovery` verifies durable recovery. |

---

### 4.6 Elevation of Privilege (Gaining unauthorized capabilities)

| Threat ID | Asset / Component | Threat Scenario | Potential Impact | Existing Mitigation (Implemented) | Remaining Gap | Recommended Mitigation (Proposed) | Verification Evidence / Test Needed |
|---|---|---|---|---|---|---|---|
| **E-01** | **Operator Integration Boundaries** | Non-privileged module publishes to high-privilege subject `hev.v1.approval.decision`. | Unprivileged component triggers weapons release, autonomous vehicle actuation, or mission abort. | Topic registry defines authorized producers (`module-4` for approval decisions). | Enforced only client-side in `build_envelope(producer=...)`; NATS broker does not enforce subject ACLs. | Configure NATS subject-level authorization rules (`publish: { allow: ["hev.v1.approval.decision"] }` per user). | `tests/test_topic_registry.py` verifies registry permissions metadata; server-side ACLs currently unconfigured. |
| **E-02** | **Container / Host Execution** | Exploited dependency in Module 6 container attempts container breakout to host system. | Compromise of host operating system, access to raw host devices, or host filesystem corruption. | Pinned dependencies (`requirements.txt`) and pinned base image (`nats:2.10.22-alpine`). Vulnerability scans conducted. | Compose profiles do not run as rootless user or drop specific Linux capabilities (`cap_drop: [ALL]`). | Add `user: "1000:1000"`, `read_only: true`, `cap_drop: [ALL]`, and `security_opt: [no-new-privileges:true]`. | `tests/test_pinned_dependencies.py` and `tests/test_vulnerability_scanner.py` verify pin and scan status. |
| **E-03** | **Script Execution Context** | Malicious YAML/JSON or pickle injection during capture replay or dataset ingestion. | Arbitrary remote code execution (RCE) on operator workstation during replay or ingestion. | Replay engine uses `json.loads` exclusively (zero `pickle`, zero `eval`, zero unsafe deserialization). | Command-line arguments (`--input`, `--output`) accept arbitrary filesystem paths without path traversal validation. | Implement strict path sanitization ensuring all input/output files remain within authorized workspace subdirectories. | `tests/test_serializer.py` and `tests/test_capture_replay.py` verify safe JSONL deserialization. |

---

## 5. Implemented Controls vs. Proposed Improvements

To maintain strict assurance integrity, the following matrix distinguishes security controls that are **actually implemented and verified** in the codebase from **proposed architectural recommendations**:

| Security Domain | Implemented Controls (Verified in Code & Tests) | Proposed Improvements (Future Production Hardening) |
|---|---|---|
| **Authentication** | - Pinned dependencies & locked versions<br>- Gitignored private release signing keys | - NATS client username/password or NKey authentication<br>- Subject-based publishing/subscribing authorization ACLs |
| **Integrity & Contracts** | - Frozen Draft-07 JSON Schemas (`additionalProperties: false`)<br>- Deterministic envelope builder with UUIDv4 and UTC timestamps<br>- Release artifact signing (ECDSA P-256 SHA-256 detached signature)<br>- SHA-256 composite dataset checksum verification | - Per-message asymmetric cryptographic signatures (Ed25519)<br>- Cryptographic hash-chaining (Merkle tree) for JSONL audit files<br>- Server-side schema validation enforcement at broker level |
| **Confidentiality** | - Loopback IP binding (`127.0.0.1`) across laptop and offline profiles<br>- Software-enforced Docker network isolation (`internal: true`) | - Transport Layer Security (mTLS) for all client-broker TCP connections<br>- Payload encryption for sensitive telemetry and decision messages<br>- Application-level data-at-rest encryption for JSONL capture logs |
| **Availability & Recovery** | - JetStream file-backed stream persistence across broker restarts<br>- Durable consumer recovery for unacknowledged messages<br>- Service health degradation (`degraded`, `unhealthy`) and staleness tracking<br>- Verified JetStream storage volume backup and restoration procedures | - Multi-node NATS JetStream Raft cluster for high availability<br>- Per-client message publication rate limiting and connection quotas<br>- Pre-parse byte length guards to prevent JSON memory exhaustion |
| **Boundary Controls** | - Local-only dataset ingestion (zero external network mirrors)<br>- Socket-poisoning test harnesses ensuring zero outbound HTTP calls | - Host-level physical air-gap enforcement (cable disconnection, radio kill)<br>- Hardened rootless container configurations (`cap_drop: [ALL]`, read-only root) |

---

## 6. Tabletop Prototype Assumptions & Boundaries

1. **Controlled Environment Assumption**: Module 6 is assumed to execute in an isolated, controlled research lab or on dedicated developer hardware. Physical access to workstations and local user account security are assumed to be managed out-of-band.
2. **Cooperative Inter-Module Ecosystem**: In the current prototype phase, Modules 1 through 5 are assumed to be cooperative components participating in tabletop integration experiments. Hostile insider attacks within the same host network are not mitigated by the unauthenticated NATS broker.
3. **Software Configuration vs. Hardware Air-Gap**: The `offline` Compose deployment profile enforces software-level boundary rules (no default gateway). Operational air-gap deployments (PS-1) require physical severance of all network interfaces and BIOS/hardware disablement of wireless transceivers.
4. **Contract Invariance**: All security recommendations are designed to respect the frozen Version 1 message contracts and schemas. No fields were added or modified in `schemas/v1/*` during this assessment.

---

## 7. Verification Evidence & Automated Test Coverage

The mitigations documented in this threat model are validated by the following test suites:

- **Release Signing & Integrity**: `tests/test_release_signing.py` (9 tests)
  - Signature verification, untrusted key rejection, tampered manifest rejection, tampered artifact rejection, gitignore verification.
- **Offline Operation & Failure Recovery**: `tests/test_offline_recovery.py` (8 tests)
  - Zero external downloads, broker interruption recovery, durable message recovery, health degradation tracking, backup/restore.
- **Contract & Schema Validation**: `tests/test_validation_engine.py` (30 tests) & `tests/test_payload_schemas.py` (37 tests)
  - Schema contract enforcement, type validation, range checking, unknown property rejection.
- **Capture & Replay Integrity**: `tests/test_capture_replay.py` (19 tests)
  - Message order preservation, ID preservation, payload fidelity, dry-run safety.
- **Dataset Checksum Verification**: `tests/test_dataset_foundation.py` (12 tests) & `tests/test_mot17_adapter.py` (17 tests)
  - SHA-256 calculation, manifest structural validation, local synthetic fixture parsing without network.
