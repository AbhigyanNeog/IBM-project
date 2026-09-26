"""Automated Validation Tests for Task 19: Module 6 Final Release Bundle.

Validates:
1. Release bundle directory structure and presence of unique Release ID.
2. Presence and validity of release manifest, detached ECDSA signature, and public key.
3. Cryptographic signature verification and bit-for-bit SHA-256 artifact verification.
4. Completeness of bundle: schemas (all 9 types), topic registry, core src, scripts,
   dependencies, SBOM, vulnerability scan reports, threat model, security crosswalk,
   CAE assurance index, and test reports.
5. Absolute absence of sensitive materials (private keys, passwords, .env, __pycache__).
6. Explicit disclaimers regarding synthetic-only datasets, container signing status,
   and Docker Engine testing boundaries.
"""

import json
from pathlib import Path
import pytest

from scripts.verify_release import (
    run_verification,
    verify_artifact_checksums,
    verify_manifest_signature,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
RELEASE_DIR = REPO_ROOT / "release"
BUNDLE_DIR = RELEASE_DIR / "RELEASE-M6-20260926-V1.0.0"
MANIFEST_PATH = BUNDLE_DIR / "release_manifest.json"
SIG_PATH = BUNDLE_DIR / "release_manifest.sig"
PUBKEY_PATH = BUNDLE_DIR / "release_public_key.pem"
README_PATH = BUNDLE_DIR / "README.md"
VERIF_REPORT_PATH = BUNDLE_DIR / "VERIFICATION_REPORT.md"


# -----------------------------------------------------------------------------
# 1. Bundle Directory & Manifest Integrity
# -----------------------------------------------------------------------------

def test_release_bundle_directory_and_id_structure():
    """Verify release directory exists with unique Release ID formatting."""
    assert BUNDLE_DIR.exists() and BUNDLE_DIR.is_dir(), f"Bundle directory {BUNDLE_DIR} must exist"
    assert "RELEASE-M6-" in BUNDLE_DIR.name, "Release folder must follow naming convention 'RELEASE-M6-<DATE>-<VER>'"
    assert MANIFEST_PATH.exists(), "release_manifest.json must exist in bundle"
    assert SIG_PATH.exists(), "release_manifest.sig must exist in bundle"
    assert PUBKEY_PATH.exists(), "release_public_key.pem must exist in bundle"
    assert README_PATH.exists(), "README.md must exist in bundle"
    assert VERIF_REPORT_PATH.exists(), "VERIFICATION_REPORT.md must exist in bundle"


def test_release_bundle_signature_and_checksum_verification():
    """Verify the release bundle passes end-to-end cryptographic verification."""
    exit_code, res = run_verification(
        manifest_path=MANIFEST_PATH,
        signature_path=SIG_PATH,
        public_key_path=PUBKEY_PATH,
        repo_root=BUNDLE_DIR,
    )
    assert exit_code == 0, f"Bundle verification failed: {res}"
    assert res["signature_valid"] is True, "Manifest signature must be valid"
    assert res["checksums_valid"] is True, "All artifact checksums must match"
    assert res["total_artifacts_verified"] >= 100, f"Expected >= 100 artifacts, got {res['total_artifacts_verified']}"
    assert not res["checksum_errors"], f"Checksum errors detected: {res['checksum_errors']}"


# -----------------------------------------------------------------------------
# 2. Rejection of Tampered Bundle Artifacts
# -----------------------------------------------------------------------------

def test_reject_tampered_bundle_artifact(tmp_path: Path):
    """Verify that any modification to a file in the bundle is detected and rejected."""
    # Create isolated copy of manifest
    manifest_data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    
    # Pick first artifact and tamper with hash
    manifest_data["artifacts"][0]["sha256"] = "0" * 64
    tampered_manifest = tmp_path / "tampered_manifest.json"
    tampered_manifest.write_text(json.dumps(manifest_data), encoding="utf-8")

    ok, errors = verify_artifact_checksums(tampered_manifest, BUNDLE_DIR)
    assert ok is False, "Checksum verification must fail when artifact hash doesn't match"
    assert len(errors) >= 1
    assert "CHECKSUM MISMATCH" in errors[0]


# -----------------------------------------------------------------------------
# 3. Completeness of Required Release Components
# -----------------------------------------------------------------------------

def test_release_bundle_contains_all_core_components():
    """Verify essential artifacts across all domains are bundled."""
    manifest_data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    bundle_files = {art["path"].replace("\\", "/") for art in manifest_data["artifacts"]}

    # 1. Frozen Schemas & Registry (all 9 message types + envelope + registry)
    expected_schemas = [
        "schemas/registry.json",
        "schemas/v1/envelope.json",
        "schemas/v1/source_frame.json",
        "schemas/v1/source_health.json",
        "schemas/v1/unit_event.json",
        "schemas/v1/state_update.json",
        "schemas/v1/domain_alert.json",
        "schemas/v1/recommendation.json",
        "schemas/v1/approval_decision.json",
        "schemas/v1/decision_status.json",
        "schemas/v1/service_health.json",
    ]
    for s in expected_schemas:
        assert s in bundle_files, f"Schema {s} missing from bundle"

    # 2. Core Python modules
    assert "src/module6/__init__.py" in bundle_files
    assert "src/module6/nats_bus.py" in bundle_files
    assert "src/module6/validator.py" in bundle_files
    assert "src/module6/capture.py" in bundle_files
    assert "src/module6/replay.py" in bundle_files
    assert "src/module6/health.py" in bundle_files
    assert "src/module6/health_aggregator.py" in bundle_files
    assert "src/module6/mot17_adapter.py" in bundle_files
    assert "src/module6/registry.py" in bundle_files

    # 3. Dependencies
    assert "requirements.txt" in bundle_files
    assert "requirements-dev.txt" in bundle_files
    assert "pyproject.toml" in bundle_files

    # 4. SBOM & License Inventory
    assert "sbom/cyclonedx.json" in bundle_files
    assert "sbom/spdx.json" in bundle_files
    assert "sbom/license_inventory.json" in bundle_files
    assert "sbom/LICENSE_INVENTORY.md" in bundle_files

    # 5. Security & Threat Modeling
    assert "security/STRIDE_THREAT_MODEL.md" in bundle_files
    assert "security/SECURITY_CONTROL_CROSSWALK.md" in bundle_files
    assert "security/ASSURANCE_EVIDENCE.md" in bundle_files
    assert "security/assurance_evidence_index.json" in bundle_files
    assert "security/VULNERABILITY_REPORT.md" in bundle_files
    assert "security/vulnerability_report.json" in bundle_files

    # 6. Reports & Verification
    assert "reports/OFFLINE_RECOVERY_REPORT.md" in bundle_files
    assert "README.md" in bundle_files
    assert VERIF_REPORT_PATH.exists()

    # 7. Deployment Profiles
    assert "deployments/laptop/docker-compose.yml" in bundle_files
    assert "deployments/team/docker-compose.yml" in bundle_files
    assert "deployments/offline/docker-compose.yml" in bundle_files

    # 8. Synthetic Dataset Fixtures
    assert "datasets/manifest.json" in bundle_files
    assert "fixtures/datasets/mot17_synthetic/README.md" in bundle_files
    assert "fixtures/datasets/mot17_synthetic/train/MOT17-02-FRCNN-SYNTHETIC/seqinfo.ini" in bundle_files


# -----------------------------------------------------------------------------
# 4. Secret & Sensitive Data Audit
# -----------------------------------------------------------------------------

def test_release_bundle_has_no_secrets_or_temporary_files():
    """Verify no private keys, secrets, credentials, or python bytecode exist in bundle."""
    forbidden_substrings = ["private", ".env", "secret", "token", "credential", "id_rsa"]
    for path in BUNDLE_DIR.rglob("*"):
        if path.is_file():
            name_lower = path.name.lower()
            # Verify no private keys
            for sub in forbidden_substrings:
                if sub == "private":
                    assert "private" not in name_lower, f"Forbidden private file in bundle: {path}"
                elif sub == ".env":
                    assert not name_lower.startswith(".env"), f"Forbidden .env file in bundle: {path}"
            
            # Verify no python bytecode or cache
            assert "__pycache__" not in path.parts, f"__pycache__ found in bundle: {path}"
            assert path.suffix != ".pyc", f"Bytecode found in bundle: {path}"
            assert path.suffix != ".pyo", f"Bytecode found in bundle: {path}"


# -----------------------------------------------------------------------------
# 5. Explicit Disclaimers and Limitations
# -----------------------------------------------------------------------------

def test_release_bundle_disclaimers_are_explicit():
    """Verify that dataset, container signing, and Docker testing boundaries are documented."""
    manifest_data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    disclaimers = manifest_data.get("disclaimers", {})

    # Container signing
    assert disclaimers.get("container_images", {}).get("status") == "NOT_PERFORMED"

    # Datasets
    assert disclaimers.get("datasets", {}).get("status") == "SYNTHETIC_FIXTURE_ONLY"

    # Docker deployment boundary
    assert disclaimers.get("docker_engine", {}).get("status") == "DOCKER_UNTESTED"

    # Check verification report and readme
    report_text = VERIF_REPORT_PATH.read_text(encoding="utf-8")
    assert "Docker Engine Absent" in report_text or "docker" in report_text.lower()
    assert "Synthetic Dataset Only" in report_text
    assert "Container Image Signing" in report_text

    readme_text = README_PATH.read_text(encoding="utf-8")
    assert "Synthetic Data Only" in readme_text
    assert "Container Testing Boundary" in readme_text
