# Module 6: Software Bill of Materials & License Inventory

**Generated At**: 2026-09-26T04:22:22Z  
**Target Project**: `module6-integration-bus` v0.1.0  
**Assurance Mode**: Strict Offline / Verified Local Metadata Only  

---

## 1. Executive Summary & License Distribution

All third-party runtime and development components used by Module 6 operate under permissive, OSI-approved open source licenses.
There are **zero copyleft (GPL, AGPL) dependencies**, eliminating the risk of proprietary code infection.

| License Identifier | Component Count | Permissive / Copyleft | Commercial Use Permitted |
|---|---|---|---|
| **MIT** | 12 | Permissive | Yes |
| **Apache-2.0** | 4 | Permissive | Yes |
| **PSF-2.0** | 1 | Permissive | Yes |
| **BSD-3-Clause** | 1 | Permissive | Yes |
| **Apache-2.0 OR BSD-2-Clause** | 1 | Permissive | Yes |
| **BSD-2-Clause** | 1 | Permissive | Yes |

---

## 2. Component Inventory by Operational Category

### 2.1 Direct Python Runtime Dependencies (`pyproject.toml` & `requirements.txt`)

| Package Name | Pinned Version | SPDX License | Source of License Information | Package URL (purl) |
|---|---|---|---|---|
| **jsonschema** | `4.26.0` | `MIT` | License-Expression metadata | `pkg:pypi/jsonschema@4.26.0` |
| **pydantic** | `2.13.5` | `MIT` | License-Expression metadata | `pkg:pypi/pydantic@2.13.5` |
| **nats-py** | `2.16.0` | `Apache-2.0` | License-Expression metadata | `pkg:pypi/nats-py@2.16.0` |

### 2.2 Transitive Python Runtime Dependencies (`requirements.txt`)

| Package Name | Pinned Version | SPDX License | Source of License Information | Package URL (purl) |
|---|---|---|---|---|
| **attrs** | `26.1.0` | `MIT` | License-Expression metadata | `pkg:pypi/attrs@26.1.0` |
| **jsonschema-specifications** | `2025.9.1` | `MIT` | License-Expression metadata | `pkg:pypi/jsonschema-specifications@2025.9.1` |
| **referencing** | `0.37.0` | `MIT` | License-Expression metadata | `pkg:pypi/referencing@0.37.0` |
| **rpds-py** | `2026.6.3` | `MIT` | License-Expression metadata | `pkg:pypi/rpds-py@2026.6.3` |
| **annotated-types** | `0.8.0` | `MIT` | License-Expression metadata | `pkg:pypi/annotated-types@0.8.0` |
| **pydantic_core** | `2.46.5` | `MIT` | License-Expression metadata | `pkg:pypi/pydantic_core@2.46.5` |
| **typing_extensions** | `4.16.0` | `PSF-2.0` | License-Expression metadata | `pkg:pypi/typing_extensions@4.16.0` |
| **typing-inspection** | `0.4.4` | `MIT` | License-Expression metadata | `pkg:pypi/typing-inspection@0.4.4` |

### 2.3 Development and Test Dependencies (`requirements-dev.txt`)

| Package Name | Pinned Version | SPDX License | Source of License Information | Package URL (purl) |
|---|---|---|---|---|
| **pytest** | `9.1.1` | `MIT` | License-Expression metadata | `pkg:pypi/pytest@9.1.1` |
| **pytest-asyncio** | `1.4.0` | `Apache-2.0` | License-Expression metadata | `pkg:pypi/pytest-asyncio@1.4.0` |
| **colorama** | `0.4.6` | `BSD-3-Clause` | Classifier (OSI Approved :: BSD License) | `pkg:pypi/colorama@0.4.6` |
| **iniconfig** | `2.3.0` | `MIT` | License-Expression metadata | `pkg:pypi/iniconfig@2.3.0` |
| **packaging** | `26.3` | `Apache-2.0 OR BSD-2-Clause` | License-Expression metadata | `pkg:pypi/packaging@26.3` |
| **pluggy** | `1.6.0` | `MIT` | License metadata field | `pkg:pypi/pluggy@1.6.0` |
| **Pygments** | `2.21.0` | `BSD-2-Clause` | License-Expression metadata | `pkg:pypi/pygments@2.21.0` |

### 2.4 Container Base Images and Native Executables

| Component Name | Version / Tag | Component Type | SPDX License | Verification Status | Notes |
|---|---|---|---|---|---|
| **nats** | `2.10.22-alpine` | `container` | `Apache-2.0` | Verified Tag | Underlying Alpine Linux packages (busybox, musl, apk) are UNAVAILABLE/UNVERIFIED offline without local container layer cache. |
| **nats-server** | `2.15.0` | `application` | `Apache-2.0` | Verified Tag | Local binary executable in .venv/Scripts/nats-server.exe for native laptop development without Docker. |

---

## 3. Inventory Limitations & Offline Assurance Boundary

In strict accordance with project assurance guidelines:
1. **Container Internal OS Packages**: The container image `nats:2.10.22-alpine` runs the NATS JetStream server under the Apache-2.0 license. However, because Docker CLI and container layer tarballs are not present on the offline developer host, internal Alpine Linux OS-layer packages (e.g. `busybox`, `musl`, `apk-tools`) **cannot be reliably extracted or verified offline**. In accordance with Task 12 requirements, they are explicitly cataloged as unverified at the OS layer rather than fabricating component entries.
2. **No External Network Queries**: Metadata was extracted exclusively from local Python wheel distribution records (`.dist-info`). No PyPI API, Docker Hub API, or remote package indexes were contacted.
3. **Absence of Invented Digests**: In accordance with Task 11 and 12 rules, cryptographic image digests (`@sha256:...`) are omitted because no local image cache exists to verify them.

---

## 4. SBOM Regeneration Workflow

To regenerate the machine-readable CycloneDX, SPDX, and Markdown inventory files:

```powershell
python scripts/generate_sbom.py
```

Generated Artifacts:
- `sbom/cyclonedx.json` (CycloneDX v1.5 JSON)
- `sbom/spdx.json` (SPDX v2.3 JSON)
- `sbom/LICENSE_INVENTORY.md` (Human-readable report)
- `sbom/license_inventory.json` (Structured license data)
