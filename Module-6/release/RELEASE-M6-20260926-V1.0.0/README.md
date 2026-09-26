# Module 6: Integration Bus and Common Data Contracts
## Final Release Bundle: `RELEASE-M6-20260926-V1.0.0`

**Project:** Hierarchical AI Research Prototype (PS-1 Air-Gapped System)  
**Contract Version:** Frozen Version 1 (`schemas/v1/*`, `schemas/registry.json`)  
**Release Date:** `2026-09-26 04:51:57Z`  
**Architecture:** Python 3.13+, NATS JetStream 2.10.22+ (Native v2.15.0 verified)  

---

### 1. Overview

Module 6 provides the foundational inter-module messaging bus, strict schema validation engine,
deterministic capture/replay audit logging, service health aggregation, and offline dataset ingestion
for the Hierarchical AI system.

### 2. Prerequisites & Installation

```powershell
# 1. Create a clean virtual environment (Python 3.11 - 3.13)
python -m venv .venv
.venv\Scripts\activate

# 2. Install pinned dependencies offline from local wheels or requirements:
pip install -r requirements.txt
pip install -r requirements-dev.txt

# 3. Verify installation
python -c "import module6; print('Module 6 Version:', module6.__version__)"
```

### 3. Startup and Operation

#### Option A: Native NATS Workflow (Zero Container Overhead)
```powershell
# Start local native NATS server on loopback (127.0.0.1:4222)
python scripts/manage_native_nats.py start

# Check status and health endpoint
python scripts/manage_native_nats.py status

# Run live end-to-end bus verification
python scripts/verify_nats_bus.py

# Stop native server
python scripts/manage_native_nats.py stop
```

#### Option B: Docker Compose (When Docker Engine is Available)
```bash
# Laptop Profile:
docker compose -f deployments/laptop/docker-compose.yml up -d

# Team Integration Profile:
docker compose -f deployments/team/docker-compose.yml up -d

# Offline Air-Gapped Simulation Profile:
docker compose -f deployments/offline/docker-compose.yml up -d
```

### 4. Offline Demonstrations & Verification

```powershell
# 1. JSONL Capture & Replay Demonstration (Dry-Run & Live)
python scripts/demo_capture_replay.py

# 2. MOT17 Offline Dataset Ingestion Demonstration (Synthetic Fixture)
python scripts/demo_mot17_adapter.py

# 3. Service Health Aggregator Live Demonstration
python scripts/verify_health_aggregation.py

# 4. Offline Recovery & Broker Crash Resilience Verification
python scripts/verify_offline_recovery.py
```

### 5. Cryptographic Release Verification

To verify that this release bundle has not been tampered with:

```powershell
# Verify manifest signature and all artifact digests:
python scripts/verify_release.py --manifest release_manifest.json --signature release_manifest.sig --public-key release_public_key.pem --root .
```

### 6. Critical Disclaimers & Operational Boundaries

1. **Controlled Tabletop Prototype**: Designed for cooperative research integration; operates unauthenticated on loopback (`127.0.0.1`).
2. **Synthetic Data Only**: Bundles synthetic mock fixtures (`fixtures/datasets/mot17_synthetic/`). Real MOT17 benchmark data is **not** bundled and must be transferred manually via offline media.
3. **Container Testing Boundary**: Native NATS JetStream execution was verified; container bridge isolation was not tested directly due to Docker Engine's absence on the host.
4. **Container Image Signing**: No proprietary container image is built; container image signing is explicitly disclaimed as `NOT_PERFORMED`.
