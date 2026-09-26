# Module 6: Deployment Profiles Guide

Module 6 provides three standardized, reproducible deployment profiles for the hierarchical AI research prototype integration bus:

1. **Laptop Development Profile (`laptop`)**: Ultra-lightweight local environment for single-developer iterative testing and feature development. Can run either via Docker Compose or natively with zero container overhead.
2. **Team Integration Profile (`team`)**: Multi-module integration test bench allowing Modules 1 through 5 to connect simultaneously over a shared Docker bridge network (`module6_team_net`) or local subnet, supported by the continuous Module 6 Service Health Aggregator.
3. **Offline Operation Profile (`offline`)**: Deterministic, zero-external-network deployment supporting the **PS-1: Air-Gapped Hierarchical AI System** specification. Employs software-enforced network isolation (`internal: true`), loopback port binding, local dataset adapters, and cryptographic checksum verification.

---

## 1. Profile Comparison Matrix

| Dimension | Laptop Development (`laptop`) | Team Integration (`team`) | Offline Operation (`offline`) |
|---|---|---|---|
| **Target User** | Individual developer | Multi-module engineering teams (Modules 1–5) | Air-gapped validation engineers / PS-1 test bench |
| **Primary Workflow** | Unit/integration testing, schema validation, mock publishers | End-to-end integration, inter-module pipelines, health monitoring | Deterministic replay, benchmark validation, air-gapped demo |
| **NATS Image** | `nats:2.10.22-alpine` (pinned) | `nats:2.10.22-alpine` (pinned) | `nats:2.10.22-alpine` (pinned) |
| **Client Port** | `127.0.0.1:4222` (loopback) | `0.0.0.0:4222` (host & bridge) | `127.0.0.1:4222` (loopback only) |
| **Monitoring Port** | `127.0.0.1:8222` | `0.0.0.0:8222` | `127.0.0.1:8222` |
| **Network Topology** | Default bridge or host loopback | Custom bridge (`module6_team_net`) with DNS alias `nats` | Isolated bridge (`internal: true`) with NO default gateway |
| **Max Payload Size** | Default (1 MB) | Tuned (8 MB) via `nats.conf` | Default (1 MB) |
| **Max Connections** | Default | Tuned (500) via `nats.conf` | Default |
| **JetStream Storage** | Volume `module6_nats_data` | Volume `module6_team_nats_data` | Volume `module6_offline_nats_data` |
| **Native Execution** | Supported (`nats-server.exe`) | Docker recommended | Native supported (`127.0.0.1`) |
| **External Egress** | Host-dependent | Host-dependent | **Strictly blocked** via `internal: true` |
| **Cloud Dependency** | **None** (zero Azure/AWS/GCP) | **None** (zero Azure/AWS/GCP) | **None** (zero Azure/AWS/GCP) |
| **Secrets / Auth** | **None** (unauthenticated local bus) | **None** (unauthenticated local bus) | **None** (unauthenticated local bus) |

---

## 2. Profile 1: Laptop Development

### 2.1 Overview
Designed for rapid inner-loop development on local workstations. Developers can run either using Docker Compose or completely natively without Docker.

### 2.2 Option A: Docker Compose Workflow
```bash
# From workspace root using profile flag:
docker compose --profile laptop up -d

# Or using the default profile configured in .env:
docker compose up -d

# Or from the deployment directory:
docker compose -f deployments/laptop/docker-compose.yml up -d

# Check service health
docker compose ps

# Inspect logs
docker compose logs -f nats

# Stop the laptop profile
docker compose --profile laptop down
# Or: docker compose -f deployments/laptop/docker-compose.yml down
```

### 2.3 Option B: Native NATS Workflow (Zero Docker Requirement)
If Docker is not installed or when running in lightweight virtual environments:
```powershell
# Start local native NATS server (Windows)
.venv\Scripts\nats-server.exe -js -p 4222 -m 8222

# Or use the cross-platform Python management script:
python scripts/manage_native_nats.py start

# Check status
python scripts/manage_native_nats.py status

# Stop native server
python scripts/manage_native_nats.py stop
```

### 2.4 Laptop Development Verification
```powershell
# 1. Run the entire test suite (241+ tests)
pytest -v

# 2. Run end-to-end bus verification script
python scripts/verify_nats_bus.py

# 3. Test synthetic mock publisher
python -m module6.mock_publisher --type SourceFrame
```

---

## 3. Profile 2: Team Integration

### 3.1 Overview
Designed for collaborative multi-module integration testing. Modules 1 through 5 run either on the host workstation, across the local area network, or as sibling Docker containers on the shared bridge network `module6_team_net`.

### 3.2 Features
- **DNS Resolution**: Containers on `module6_team_net` connect to `nats://nats:4222`.
- **Tuned Capacity**: `deployments/team/nats.conf` increases payload limits to 8 MB to accommodate high-resolution `SourceFrame` references and large multi-unit aggregations without payload fragmentation.
- **Continuous Health Aggregator**: Collects and validates heartbeats on `hev.v1.service.health` from all module teams.

### 3.3 Starting and Stopping
```bash
# Start Team Integration profile from workspace root:
docker compose --profile team up -d

# Or from deployment directory:
docker compose -f deployments/team/docker-compose.yml up -d

# Check service status and health:
docker compose ps

# Stop Team Integration profile:
docker compose --profile team down
# Or: docker compose -f deployments/team/docker-compose.yml down
```

### 3.4 Connecting External Module Containers
When running Module 1, 2, 3, 4, or 5 in Docker containers, attach them to the existing network:
```yaml
services:
  module2-unit-ai:
    image: module2:1.0.0
    environment:
      - NATS_URL=nats://nats:4222
    networks:
      - module6_team_net

networks:
  module6_team_net:
    external: true
```

### 3.5 Running Continuous Health Monitoring
Launch the Module 6 Health Aggregator daemon in a monitoring terminal:
```powershell
# Run health aggregator daemon against the team bus
python -m module6.health_aggregator --server nats://127.0.0.1:4222 --interval 5.0

# Or via installed console script
module6-health --server nats://127.0.0.1:4222 --interval 5.0
```

---

## 4. Profile 3: Offline Operation (PS-1 Air-Gapped Simulation)

### 4.1 Overview
The Offline Operation profile enforces strict zero-external-network constraints for the **PS-1: Air-Gapped Hierarchical AI System**. All inter-module communication is isolated to local loopback or a non-routing internal Docker bridge.

### 4.2 Features
- **Network Isolation**: Docker network `module6_offline_net` is created with `internal: true`. Docker assigns no default gateway to this bridge, preventing container processes from routing any packets to external subnets or the public internet.
- **Loopback Host Binding**: Ports are bound strictly to `127.0.0.1:4222` and `127.0.0.1:8222`.
- **Local-Only Ingestion**: All dataset adapters read from local disk (`datasets/raw` or `fixtures/datasets/mot17_synthetic`). Zero external download mirrors are contacted.
- **Cryptographic Verification**: SHA-256 digests are verified locally against `datasets/manifest.json` before ingestion.

### 4.3 Starting and Stopping
```bash
# Start Offline profile from workspace root:
docker compose --profile offline up -d

# Or from deployment directory:
docker compose -f deployments/offline/docker-compose.yml up -d

# Check service status:
docker compose ps

# Stop Offline profile:
docker compose --profile offline down
# Or: docker compose -f deployments/offline/docker-compose.yml down
```

### 4.4 Offline Execution and Verification
```powershell
# 1. Verify offline dataset ingestion and SHA-256 checksums
python scripts/demo_offline_dataset.py

# 2. Run MOT17 offline adapter demonstration (with synthetic fixture fallback)
python scripts/demo_mot17_adapter.py

# 3. Dry-run replay of captured audit streams (no external network required)
python -m module6.replay --input fixtures/audit_sample.jsonl --dry-run
```

---

## 5. Critical Distinction: Offline Software Configuration vs. Actual Network Isolation (Physical Air-Gap)

> [!IMPORTANT]
> **Operational Assurance Notice**: A software configuration is **not** equivalent to a physical air gap.

### 5.1 What Offline Software Configuration Provides
The `offline` deployment profile enforces software-level boundary controls:
1. **Docker `internal: true` Bridge**: Drops the default gateway, preventing container kernel network stacks from routing packets outside the Docker bridge network.
2. **Loopback Binding (`127.0.0.1`)**: Restricts TCP sockets to the local host operating system, preventing inbound connections from external LAN nodes.
3. **Application-Level Socket Poisoning & Local Adapters**: Test harnesses and dataset adapters explicitly forbid outbound socket connections, loading strictly from local disk paths.

While these controls prevent accidental network calls and validate air-gapped software behavior on developer workstations, **they depend on host operating system integrity, hypervisor configurations, and container engine rules**.

### 5.2 What Actual Physical Network Isolation (Air-Gap) Requires
For true operational deployment in high-assurance or classified air-gapped environments:
1. **Physical Severance**: Physical disconnection of all Ethernet cables from network interface cards (NICs).
2. **Hardware Radio Disablement**: Complete hardware or BIOS/UEFI disablement of wireless transceivers, including Wi-Fi, Bluetooth, Cellular (LTE/5G), and near-field communication (NFC) modules.
3. **Dedicated Standalone Hardware**: Isolated computing hardware located in secure physical facilities with strictly controlled physical access.
4. **Offline Data Ingestion via Controlled Media**: Datasets and software updates must be ingested exclusively via write-once optical media (CD/DVD/BD-R) or cryptographically verified hardware tokens following multi-person authorization.
5. **Pre-Ingestion Checksum Verification**: Every archive must have its SHA-256 digest computed and verified against an offline cryptographic manifest prior to mounting or processing.
6. **No Cloud Dependencies**: Complete absence of cloud identity providers, telemetry daemons, package managers, or remote licensing services.

---

## 6. Quick Command Reference

| Profile | Start Command | Stop Command | Primary Verification Command |
|---|---|---|---|
| **Laptop (Native)** | `python scripts/manage_native_nats.py start` | `python scripts/manage_native_nats.py stop` | `python scripts/verify_nats_bus.py` |
| **Laptop (Compose)** | `docker compose --profile laptop up -d` | `docker compose --profile laptop down` | `pytest -v` |
| **Team Integration** | `docker compose --profile team up -d` | `docker compose --profile team down` | `python scripts/verify_health_aggregation.py` |
| **Offline Operation** | `docker compose --profile offline up -d` | `docker compose --profile offline down` | `python scripts/demo_offline_dataset.py` |

---

## 7. Assurance & Security Invariants

All three deployment profiles strictly maintain the following invariants:
- **Frozen Contracts**: All 9 frozen message schemas (`schemas/v1/*.json`) and envelope definitions (`schemas/v1/envelope.json`) remain unaltered.
- **Subject Integrity**: All streams are configured exclusively with the 9 frozen v1 subjects (`hev.v1.*`).
- **Zero Secrets / Credentials**: No usernames, passwords, API keys, tokens, or private certificates are embedded or required.
- **Pinned Docker Images**: NATS is pinned strictly to `nats:2.10.22-alpine` (no unpinned `latest` tags).
- **Cloud Independence**: All profiles operate 100% locally without requiring Azure, AWS, GCP, or any external SaaS platform.
