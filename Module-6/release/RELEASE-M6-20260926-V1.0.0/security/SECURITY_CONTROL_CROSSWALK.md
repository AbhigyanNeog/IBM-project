# Module 6: Security Control Crosswalk & Gap Analysis

**Project:** Module 6 Integration Bus, Common Data Contracts, Deployment and Assurance  
**Target Architecture:** Hierarchical AI Research Prototype / PS-1 Air-Gapped Tabletop System  
**Primary Reference Frameworks:**
- **NIST SP 800-53 Revision 5**: *Security and Privacy Controls for Information Systems and Organizations* (Sept 2020 / Updated Dec 2020)
- **NIST SP 800-171 Revision 2 / Revision 3**: *Protecting Controlled Unclassified Information in Nonfederal Systems and Organizations* (Rev 2: Feb 2020; Rev 3: May 2024)
**Candidate Framework Reference (Subject to Qualified Review):**
- **CERT-In Cyber Security Directions (No. 20(3)/2022-CERT-In)**
- **Bureau of Indian Standards (BIS) IS/ISO/IEC 27001:2022**

---

## 1. Important Legal, Assurance, and Non-Conformance Disclaimers

> [!CAUTION]
> **FORMAL DISCLAIMER OF CERTIFICATION AND CONFORMANCE**:
> 1. **No Claim of Formal Certification or Compliance**: This document is an architectural engineering crosswalk and gap analysis for an experimental, controlled tabletop prototype. **It does NOT constitute, claim, or imply formal certification, authorization, accreditation, or third-party compliance** with NIST SP 800-53, NIST SP 800-171, ISO/IEC 27001, CERT-In directions, or any other government or industry cybersecurity standard.
> 2. **Mapping Does Not Equal Compliance**: A mapping between architectural features and control objectives demonstrates structural alignment only; **a mapping alone does not prove compliance or operational effectiveness**.
> 3. **Candidate Mappings**: Any mapping to Indian regulatory frameworks (e.g., CERT-In directions, BIS standards) is strictly an initial **candidate mapping requiring qualified review by certified independent security assessors**.
> 4. **Prototype Boundary**: All assessments are strictly limited to the Module 6 software library, schema contracts, deployment configs, and automated test fixtures. External host operating system controls, physical facility security, hypervisor management, and hardware radio isolation are external dependencies.

---

## 2. Status Categorization Methodology

Each evaluated security control is categorized into one of four unambiguous implementation statuses:

1. **Implemented and Verified**: The control mechanism is fully integrated into the Module 6 codebase and verified by automated regression test suites (`pytest`) or deterministic execution scripts.
2. **Partially Implemented**: The control is active in a limited capacity (e.g., client-side software validation, local loopback restriction), but lacks enterprise-grade server-side enforcement, encryption, or mutual authentication.
3. **Planned**: The control objective is acknowledged as an architectural roadmap requirement for future operational hardening, but is not currently implemented in the research prototype.
4. **Not Applicable (with Justification)**: The control pertains to operational domains outside the prototype boundary (e.g., physical facility access, personnel vetting, hardware manufacturing) and is explicitly documented with justification.

---

## 3. Security Control Crosswalk Matrix

### 3.1 System and Information Integrity (SI)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Objective / Requirement Summary | Relevant Module 6 Component | Existing Implementation & Verifiable Evidence | Status | Prototype Gap & Remaining Limitation |
|---|---|---|---|---|---|---|
| **SI-7** | **3.14.1** | **Software, Firmware, and Information Integrity**: Detect unauthorized changes to software, firmware, and information using cryptographic mechanisms. | Release Signing & Dataset Foundation | `scripts/sign_release.py`, `scripts/verify_release.py`, `DatasetManifest.verify_dataset_checksum()`. Tested in `tests/test_release_signing.py` (9 tests) & `tests/test_dataset_foundation.py`. | **Implemented and Verified** | Detached ECDSA P-256 signature validates all 47 release files. Local dataset files verified via SHA-256 in 64KB chunks. *Limitation*: Public key is distributed in-repo; no CA/PKI chain. |
| **SI-10** | **3.14.2** | **Information Input Validation**: Check the validity of information inputs to prevent syntax errors, buffer overflows, and contract violations. | Schema Validation Engine | `src/module6/validator.py`, `schemas/v1/*.json`, `schemas/v1/envelope.json`. Tested in `tests/test_validation_engine.py` (30 tests) & `tests/test_payload_schemas.py` (37 tests). | **Implemented and Verified** | Enforces Draft-07 JSON Schema validation on all envelopes and payloads with `additionalProperties: false`. Validates UUIDv4, UTC ISO timestamps, and ranges. |
| **SI-2** | **3.14.1** | **Flaw Remediation**: Identify, report, and correct information system flaws; test security updates before installation. | Pinned Dependencies & Scanner | `requirements.txt`, `pyproject.toml`, `scripts/scan_vulnerabilities.py`. Tested in `tests/test_pinned_dependencies.py` & `tests/test_vulnerability_scanner.py`. | **Implemented and Verified** | 100% of runtime and dev dependencies pinned to exact versions. Vulnerability scanner evaluates local SBOM against offline advisory database. |
| **SI-4** | **3.14.6, 3.14.7** | **Information System Monitoring**: Monitor the information system to detect attacks, indicators of compromise, and anomalous service behavior. | Service Health Aggregator | `src/module6/health_aggregator.py`, `src/module6/health.py`. Tested in `tests/test_health.py` (15 tests) & `tests/test_offline_recovery.py`. | **Partially Implemented** | Collects operational health reports from modules on `hev.v1.service.health`. Detects heartbeat expiration (`stale`) and tracks state (`degraded`, `unhealthy`). *Gap*: In-memory only; no intrusion detection. |

---

### 3.2 Configuration Management (CM)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Objective / Requirement Summary | Relevant Module 6 Component | Existing Implementation & Verifiable Evidence | Status | Prototype Gap & Remaining Limitation |
|---|---|---|---|---|---|---|
| **CM-8** | **3.4.1** | **Information System Component Inventory**: Develop and document an inventory of information system components that accurately reflects the current system. | SBOM & License Inventory | `scripts/generate_sbom.py`, `sbom/cyclonedx.json`, `sbom/spdx.json`, `sbom/LICENSE_INVENTORY.md`. Tested in `tests/test_sbom.py` (7 tests). | **Implemented and Verified** | Generates CycloneDX 1.5 and SPDX 2.3 machine-readable SBOMs from pinned dependencies and local metadata. Tracks component versions, licenses, and hashes. |
| **CM-2** | **3.4.1** | **Baseline Configuration**: Establish and maintain baseline configurations for software, dependencies, and environment parameters. | Pinned Dependency & Release Base | `pyproject.toml`, `requirements.txt`, `deployments/*/docker-compose.yml`, `release/release_manifest.json`. Tested in `tests/test_pinned_dependencies.py`. | **Implemented and Verified** | Strict dependency pinning (`==`), pinned container base image `nats:2.10.22-alpine`, frozen Version 1 schema contracts, and signed release baseline manifest. |
| **CM-7** | **3.4.6** | **Least Functionality**: Configure information systems to provide only essential capabilities and prohibit or restrict unneeded ports and services. | Deployment Profiles | `deployments/offline/docker-compose.yml`, `deployments/laptop/docker-compose.yml`. Tested in `tests/test_deployments.py` (16 tests). | **Implemented and Verified** | NATS binds strictly to port 4222 (client) and 8222 (healthz); routing, clustering, and administrative ports disabled. Offline profile enforces `internal: true` bridge without gateway. |

---

### 3.3 System and Communications Protection (SC)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Objective / Requirement Summary | Relevant Module 6 Component | Existing Implementation & Verifiable Evidence | Status | Prototype Gap & Remaining Limitation |
|---|---|---|---|---|---|---|
| **SC-7** | **3.13.1** | **Boundary Protection**: Monitor and control communications at external and internal system boundaries; connect only through managed interfaces. | Deployment Configurations & Socket Guard | `deployments/offline/docker-compose.yml`, `deployments/laptop/`, `tests/test_offline_recovery.py` (socket-poisoning test). | **Implemented and Verified** | Loopback binding (`127.0.0.1`), Docker internal non-routing bridge (`internal: true`), and test harnesses enforcing 0 outbound network calls via poisoned socket guards. |
| **SC-13** | **3.13.11** | **Cryptographic Protection**: Implement cryptographic mechanisms to prevent unauthorized disclosure and modification of sensitive information. | Release Signing & Hash Verification | `scripts/sign_release.py`, `src/module6/dataset_checksum.py`. Tested in `tests/test_release_signing.py` & `tests/test_dataset_foundation.py`. | **Implemented and Verified** | ECDSA P-256 (`prime256v1`) with SHA-256 for release authenticity. SHA-256 composite block hashing for dataset archives. SHA-256 checksums in `SourceFrame`. |
| **SC-8** | **3.13.8** | **Transmission Confidentiality and Integrity**: Protect the confidentiality and integrity of transmitted information across communication networks. | NATS Bus Transport | `src/module6/nats_bus.py`, `deployments/*/nats-server.conf`. | **Partially Implemented** | Integrity verified via application-level schema contract validation upon receipt. *Gap*: Transport Layer Security (TLS/mTLS) is not enabled; traffic is plaintext on loopback/bridge. |
| **SC-28** | **3.13.16** | **Protection of Information at Rest**: Protect the confidentiality and integrity of information stored on persistent storage media. | JSONL Captures & JetStream Storage | `src/module6/capture.py`, `src/module6/replay.py`. | **Partially Implemented** | Integrity verified via schema validation on replay; file safety guards prevent accidental overwrites. *Gap*: Audit files and JetStream logs are stored unencrypted on disk. |

---

### 3.4 Audit and Accountability (AU)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Objective / Requirement Summary | Relevant Module 6 Component | Existing Implementation & Verifiable Evidence | Status | Prototype Gap & Remaining Limitation |
|---|---|---|---|---|---|---|
| **AU-2** | **3.3.1** | **Event Logging**: Identify the types of events that the system will log; record security-relevant and operational events. | JSONL Capture & JetStream Log | `src/module6/capture.py`, `src/module6/nats_bus.py`. Tested in `tests/test_capture_replay.py` (19 tests) & `tests/test_nats_integration.py`. | **Implemented and Verified** | Records complete stream of frozen v1 events to local `.jsonl` audit log. NATS JetStream records append-only event stream with monotonic sequence numbers (`seq`). |
| **AU-3** | **3.3.2** | **Content of Audit Records**: Ensure audit records contain information to establish what happened, when, where, and the identity of involved components. | Common Message Envelope | `schemas/v1/envelope.json`, `src/module6/builder.py`. Tested in `tests/test_envelope_schema.py` (13 tests). | **Implemented and Verified** | Mandatory envelope fields: `message_id` (UUIDv4), `producer`, `run_id`, `produced_at` (UTC ISO-8601 'Z'), `schema_version`, and optional `correlation_id`. |
| **AU-9** | **3.3.8** | **Protection of Audit Information**: Protect audit records and tools from unauthorized access, modification, and deletion. | File Safety in Capture Engine | `src/module6/capture.py::MessageCapture`. Tested in `tests/test_capture_replay.py::test_capture_file_safety`. | **Partially Implemented** | File safety check rejects overwriting existing audit files unless `overwrite=True` or `append=True` explicitly passed. *Gap*: No cryptographic append-only chaining or tamper-evident seals. |

---

### 3.5 Access Control (AC) & Identification and Authentication (IA)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Objective / Requirement Summary | Relevant Module 6 Component | Existing Implementation & Verifiable Evidence | Status | Prototype Gap & Remaining Limitation |
|---|---|---|---|---|---|---|
| **AC-4** | **3.1.3** | **Information Flow Enforcement**: Enforce approved authorizations for controlling the flow of information within the system based on policy. | Topic Registry & Stream Subjects | `src/module6/registry.py`, `schemas/registry.json`. Tested in `tests/test_topic_registry.py` (44 tests). | **Implemented and Verified** | Topic registry enforces 9 frozen Version 1 subjects (`hev.v1.*`). JetStream stream configured strictly with frozen subjects; non-frozen subjects rejected at client layer. |
| **AC-3** | **3.1.1** | **Access Enforcement**: Enforce approved authorizations for logical access to information and system resources in accordance with policies. | Topic Registry Metadata | `src/module6/registry.py::get_producer()`, `get_consumers()`. Tested in `tests/test_topic_registry.py`. | **Partially Implemented** | Topic registry specifies designated authorized producer and consumer module IDs for each subject. *Gap*: Enforced client-side only; NATS broker does not enforce subject-level ACLs. |
| **IA-2** | **3.5.1, 3.5.2** | **Identification and Authentication**: Uniquely identify and authenticate organizational users and processes before granting system access. | Integration Bus Client Layer | `src/module6/nats_bus.py`. | **Planned** | *Prototype State*: NATS broker operates unauthenticated on local loopback. *Planned*: Add NATS NKey / token-based credentials or mTLS client certificate authentication. |

---

### 3.6 Contingency Planning (CP)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Objective / Requirement Summary | Relevant Module 6 Component | Existing Implementation & Verifiable Evidence | Status | Prototype Gap & Remaining Limitation |
|---|---|---|---|---|---|---|
| **CP-9** | **3.8.9** | **Information System Backup**: Conduct backups of user-level information, system-level information, and security-related documentation. | JetStream Volume Backup | `scripts/verify_offline_recovery.py`, `deployments/README.md`. Tested in `tests/test_offline_recovery.py::test_nats_jetstream_backup_and_restore`. | **Implemented and Verified** | Verified procedure for backing up JetStream storage directory, wiping active directory to simulate disaster, and restoring 100% of stream configuration and messages. |
| **CP-10** | **3.8.9** | **Information System Recovery and Reconstitution**: Provide for the recovery and reconstitution of the information system to a known state after a disruption. | Durable JetStream Consumers | `src/module6/nats_bus.py`. Tested in `tests/test_offline_recovery.py::test_nats_interruption_and_durable_recovery` & `tests/test_nats_integration.py`. | **Implemented and Verified** | Native NATS broker crash and restart simulation proves durable consumers recover unacknowledged messages without data loss. Replay engine recovers offline streams. |

---

### 3.7 Supply Chain Risk Management (SR) & Development Testing (SA)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Objective / Requirement Summary | Relevant Module 6 Component | Existing Implementation & Verifiable Evidence | Status | Prototype Gap & Remaining Limitation |
|---|---|---|---|---|---|---|
| **SR-3** | **3.14.1** | **Supply Chain Controls and Processes**: Establish supply chain risk management processes; identify and manage components across system lifecycle. | Pinned Dependencies & SBOM | `requirements.txt`, `sbom/cyclonedx.json`, `sbom/spdx.json`. Tested in `tests/test_sbom.py` & `tests/test_pinned_dependencies.py`. | **Implemented and Verified** | Pinned dependencies with verified SPDX license inventory. Automated generation of CycloneDX and SPDX SBOMs. Zero dynamic downloading during runtime. |
| **SA-11** | **3.14.1** | **Developer Testing and Evaluation**: Require developer to perform unit, integration, and security testing; verify results and fix flaws. | Comprehensive Pytest Suite | `tests/` (18 test modules, 308 tests). Executed via `pytest` with 100% pass rate. | **Implemented and Verified** | Automated test suite covering schema contracts, serializer, bus integration, health aggregation, capture/replay, dataset foundation, SBOM, scanner, and release signing. |

---

### 3.8 Not Applicable Controls (Out of Scope for Tabletop Prototype)

| Control ID (NIST 800-53 r5) | NIST 800-171 Mapping | Control Name | Scope Justification (Why Not Applicable to Prototype) |
|---|---|---|---|
| **PE-2 to PE-6** | **3.10.1 - 3.10.5** | **Physical and Environmental Protection** | Physical data center facilities, perimeter boundaries, visitor badges, and physical locks are responsibilities of the hosting laboratory facility, not the Module 6 software library. |
| **PS-2 to PS-8** | **3.2.1 - 3.2.3** | **Personnel Security** | Background screening, personnel onboarding, termination procedures, and sanction policies apply to organizational HR operations, outside software component scope. |
| **MP-2 to MP-5** | **3.8.1 - 3.8.5** | **Media Protection (Sanitization/Destruction)** | Physical degaussing, shredding, and media sanitization of workstation drives are facility maintenance procedures outside the Module 6 codebase. |

---

## 4. Candidate Indian Regulatory and Standards Mappings (Informational / Candidate Only)

> [!IMPORTANT]
> **Advisory Notice on Indian Cybersecurity Frameworks**:
> The mappings below represent preliminary **candidate alignments** with Indian standards and regulations. In accordance with Indian cybersecurity compliance norms, **these mappings do not constitute formal conformity assessments and require review by a CERT-In empanelled auditing organization or certified ISMS lead auditor**.

### 4.1 CERT-In Cyber Security Directions (No. 20(3)/2022-CERT-In)

| CERT-In Directive Provision | Focus Area | Module 6 Alignment Status | Existing Evidence & Limitations |
|---|---|---|---|
| **Section 2(v) - Log Retention** | Mandates maintenance of ICT system logs for a rolling period of 180 days within Indian jurisdiction. | **Candidate Alignment (Partial)** | `MessageCapture` records deterministic `.jsonl` audit files and JetStream persists message histories. *Limitation*: Rolling 180-day automated log rotation and secure NTP time synchronization across modules must be configured at the host operating system level. |
| **Section 2(vi) - Time Synchronization** | Mandates synchronization of system clocks with National Physical Laboratory (NPL) or NIC NTP servers. | **Candidate Alignment (Partial)** | All envelopes mandate UTC ISO-8601 timestamps formatted with trailing 'Z' (`produced_at`). *Limitation*: Clock synchronization depends on the host OS NTP client; offline air-gap systems require an isolated master clock. |
| **Section 2(i) - Incident Reporting** | Reporting cybersecurity incidents to CERT-In within 6 hours of identification. | **Operational Responsibility** | Incident response and external communication are human organizational procedures outside the scope of the Module 6 prototype codebase. |

### 4.2 Bureau of Indian Standards (BIS) IS/ISO/IEC 27001:2022

| BIS IS/ISO/IEC 27001:2022 Control | Control Name | Module 6 Alignment Status | Implementation Evidence |
|---|---|---|---|
| **Control 8.8** | Management of Technical Vulnerabilities | **Implemented & Verified** | Automated offline vulnerability scanner (`scripts/scan_vulnerabilities.py`) and pinned dependency baseline. |
| **Control 8.9** | Configuration Management | **Implemented & Verified** | Version-pinned requirements, locked container digests, and signed release manifest baseline. |
| **Control 8.24** | Use of Cryptography | **Implemented & Verified** | ECDSA P-256 release signing (`scripts/sign_release.py`), SHA-256 dataset integrity, and envelope checksums. |
| **Control 8.28** | Secure Coding | **Implemented & Verified** | Strict input validation, zero unsafe deserialization (`eval`/`pickle` banned), and comprehensive automated test suite (308 tests). |
| **Control 8.30** | Outsourced Development & Supply Chain | **Implemented & Verified** | CycloneDX & SPDX Software Bill of Materials (SBOM) and verified license inventory (`sbom/`). |

---

## 5. Summary of Significant Security Gaps in the Prototype

While Module 6 implements robust contract validation, release signing, dataset checksumming, and offline failure recovery, the crosswalk identifies **six significant architectural gaps** that must be addressed before production deployment:

1. **Unauthenticated NATS Broker (IA-2, AC-3)**:
   - *Current State*: The NATS JetStream server runs without client authentication; any local process can connect and publish/subscribe to any subject.
   - *Required Hardening*: Configure NATS NKey authentication, user tokens, or client TLS certificate authentication with subject-based publishing permissions.
2. **Plaintext In-Transit Transport (SC-8)**:
   - *Current State*: Traffic between publishers, subscribers, and the broker travels over plaintext TCP on loopback (`127.0.0.1`) or the Docker bridge.
   - *Required Hardening*: Implement mutual TLS (mTLS) with pinned client and server certificates.
3. **Absence of Per-Message Digital Signatures (SI-7, AU-3)**:
   - *Current State*: Common message envelopes identify the `producer` via an unauthenticated string field without asymmetric cryptographic signing.
   - *Required Hardening*: Introduce an optional/mandatory detached signature field (Ed25519) within high-consequence envelopes (`ApprovalDecision`, `DecisionStatus`).
4. **Unencrypted Data at Rest (SC-28)**:
   - *Current State*: JSONL capture files and JetStream persistent message store (`.nats_data_native`) are written as plaintext files on the local filesystem.
   - *Required Hardening*: Mandate operating-system level storage encryption (BitLocker / LUKS) or implement application-layer envelope payload encryption.
5. **In-Memory Service Health State (SI-4, AU-2)**:
   - *Current State*: The `HealthAggregator` maintains service health snapshots and transition histories in volatile process memory, resetting upon aggregator restart.
   - *Required Hardening*: Persist health transitions to a durable, append-only JetStream audit subject or encrypted SQLite database.
6. **Software Air-Gap vs. Physical Isolation (SC-7)**:
   - *Current State*: The `offline` deployment profile enforces software-level boundary rules (Docker `internal: true` bridge without default gateway).
   - *Required Hardening*: For true operational air-gapped environments (PS-1), physical cable disconnection, hardware radio disablement, and optical-only ingestion must be physically enforced.

---

## 6. Verification and Audit Traceability

All statements regarding implemented controls are supported by reproducible test fixtures and scripts within the workspace:

- **Full Automated Test Suite**: `pytest` executes **308 tests** across 18 test modules with a 100% pass rate.
- **Offline Operation & Failure Recovery**: `scripts/verify_offline_recovery.py` validates offline broker recovery, durable consumers, and health transitions.
- **Cryptographic Release Verification**: `scripts/verify_release.py` validates the ECDSA P-256 digital signature and SHA-256 digests of all 47 release artifacts.
- **Automated Threat Model & Crosswalk Tests**: `tests/test_threat_model.py` and `tests/test_security_crosswalk.py` continuously verify that security documentation remains complete and strictly accurate.
