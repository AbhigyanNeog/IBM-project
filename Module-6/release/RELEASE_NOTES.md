# Module 6: Release v0.1.0 Notes & Verification Guide

## 1. Release Overview

Module 6 (`module6-integration-bus`) v0.1.0 is the integration bus, deployment, and assurance middle connector for the hierarchical AI research prototype.

This release bundle encapsulates:
- The authoritative 9 frozen JSON message schemas and registry.
- Core Python client library (`NatsBus`, serializer, validation engine, capture/replay, health aggregator, dataset adapters).
- Three standardized deployment profiles (Laptop Development, Team Integration, Offline Operation).
- Full supply chain assurance artifacts (CycloneDX 1.5 JSON SBOM, SPDX 2.3 JSON SBOM, License Inventory, and Vulnerability Assessment).
- Cryptographic SHA-256 release manifest with an OpenSSL ECDSA P-256 digital signature.

---

## 2. Release Artifacts & Integrity Manifest

The release manifest [`release/release_manifest.json`](release_manifest.json) catalogs all 47 official release files, their sizes, and their cryptographic SHA-256 digests.

### Key Manifest Files
- **Manifest**: `release/release_manifest.json` (SHA-256 digests of all 47 release files)
- **Detached Signature**: `release/release_manifest.sig` (ECDSA P-256 ASN.1 DER signature)
- **Public Verification Key**: `release/release_public_key.pem` (Public key for signature verification)

---

## 3. Cryptographic Verification Instructions

To independently verify the authenticity and integrity of this release:

```powershell
python scripts/verify_release.py
```

The verification tool performs two levels of validation:
1. **Cryptographic Signature Verification**: Validates the detached digital signature against `release/release_manifest.json` using the public key `release/release_public_key.pem`.
2. **Artifact Content Verification**: Reads every file listed in the manifest and validates that its SHA-256 digest on disk matches the signed manifest entry.

### Verification Rejection Rules
- **Unsigned Artifacts**: If `release_manifest.sig` is missing, verification halts with exit code 1.
- **Tampered Manifest**: If even 1 character in `release_manifest.json` is altered, signature verification fails with exit code 1.
- **Tampered Files**: If any schema, code, or configuration file has been modified after signing, verification reports a checksum mismatch and halts with exit code 1.

---

## 4. Key Management & Custody Policy

In accordance with strict security assurance guidelines:
- **Algorithm**: ECDSA over NIST P-256 (`prime256v1`) using SHA-256 (FIPS 186-4).
- **Private Key Custody**:
  - The private signing key (`release_private_key.pem`) is confidential and must **NEVER** be committed to version control.
  - In automated CI/CD and production environments, the private key must be managed inside a Hardware Security Module (HSM), secure Key Management Service (KMS), or offline air-gapped machine.
  - `.gitignore` explicitly excludes all private key extensions and directories (`*.key`, `*private*.pem`, `keys/`, `.release_keys/`).
- **Public Key Distribution**: The public key `release_public_key.pem` is distributed publicly with the release so downstream module teams (Modules 1–5) and auditors can verify release authenticity.

---

## 5. Container Image Signing Disclosure

> [!IMPORTANT]
> **Container Base Image Disclaimer**:
> Module 6 references the upstream container base image `nats:2.10.22-alpine` in its Compose deployment profiles. No proprietary container image was built or pushed to a container registry.
> Consequently, **container image digital signing was NOT performed for this release**.
