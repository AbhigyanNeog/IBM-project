"""Tests for Module 6 Release Artifact Signing and Verification.

Verifies:
1. Valid signed release passes verification cleanly.
2. Unsigned release is rejected immediately.
3. Tampered manifest content is rejected by signature verification.
4. Modified artifact content is rejected by checksum verification.
5. Corrupted signature bytes are rejected.
6. Verification with an untrusted public key is rejected.
7. Private keys are never stored in the release folder and are strictly gitignored.
8. Upstream container image signing disclaimer is explicitly recorded.
9. Reproducibility of signing and verification scripts.
"""

import json
from pathlib import Path
import shutil
import subprocess
import sys
import pytest

from scripts.sign_release import (
    build_release_manifest,
    find_openssl,
    generate_keypair,
    sign_manifest,
)
from scripts.verify_release import (
    run_verification,
    verify_artifact_checksums,
    verify_manifest_signature,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
RELEASE_DIR = REPO_ROOT / "release"
MANIFEST_PATH = RELEASE_DIR / "release_manifest.json"
SIG_PATH = RELEASE_DIR / "release_manifest.sig"
PUBKEY_PATH = RELEASE_DIR / "release_public_key.pem"
GITIGNORE_PATH = REPO_ROOT / ".gitignore"


# -----------------------------------------------------------------------------
# 1. Official Release Bundle Verification
# -----------------------------------------------------------------------------

def test_official_signed_release_verifies_successfully():
    """Verify that the official Module 6 release bundle passes signature and checksum checks."""
    assert MANIFEST_PATH.exists(), "release/release_manifest.json must exist"
    assert SIG_PATH.exists(), "release/release_manifest.sig must exist"
    assert PUBKEY_PATH.exists(), "release/release_public_key.pem must exist"

    exit_code, res = run_verification(
        manifest_path=MANIFEST_PATH,
        signature_path=SIG_PATH,
        public_key_path=PUBKEY_PATH,
        repo_root=REPO_ROOT,
    )

    assert exit_code == 0, f"Verification failed: {res}"
    assert res["signature_valid"] is True
    assert res["checksums_valid"] is True
    assert res["total_artifacts_verified"] >= 40
    assert not res["checksum_errors"]


# -----------------------------------------------------------------------------
# 2. Rejection of Unsigned Releases
# -----------------------------------------------------------------------------

def test_reject_unsigned_release_when_signature_missing(tmp_path: Path):
    """Verify that an unsigned release (missing .sig file) is rejected."""
    fake_sig = tmp_path / "nonexistent.sig"
    sig_ok, msg = verify_manifest_signature(MANIFEST_PATH, fake_sig, PUBKEY_PATH)

    assert sig_ok is False
    assert "missing" in msg.lower() or "unsigned" in msg.lower()

    exit_code, res = run_verification(
        manifest_path=MANIFEST_PATH,
        signature_path=fake_sig,
        public_key_path=PUBKEY_PATH,
        repo_root=REPO_ROOT,
    )
    assert exit_code == 1
    assert res["signature_valid"] is False


# -----------------------------------------------------------------------------
# 3. Rejection of Tampered Manifest Content
# -----------------------------------------------------------------------------

def test_reject_tampered_manifest_content(tmp_path: Path):
    """Verify that altering even a single character in the manifest invalidates the signature."""
    tampered_manifest = tmp_path / "tampered_manifest.json"
    content = MANIFEST_PATH.read_text(encoding="utf-8")
    # Tamper with the project name
    tampered_content = content.replace("module6-integration-bus", "module6-malicious-bus")
    tampered_manifest.write_text(tampered_content, encoding="utf-8")

    sig_ok, msg = verify_manifest_signature(tampered_manifest, SIG_PATH, PUBKEY_PATH)
    assert sig_ok is False, "Signature verification must fail on modified manifest content"
    assert "failed" in msg.lower() or "invalid" in msg.lower()


# -----------------------------------------------------------------------------
# 4. Rejection of Modified Artifact Payload
# -----------------------------------------------------------------------------

def test_reject_modified_artifact_content(tmp_path: Path):
    """Verify that if an artifact referenced in the manifest is modified, verification rejects it."""
    # Create isolated sandbox directory replicating the repo
    sandbox_root = tmp_path / "sandbox"
    sandbox_root.mkdir()

    # Create dummy artifact file and a manifest matching it
    test_file = sandbox_root / "schemas" / "v1" / "test.json"
    test_file.parent.mkdir(parents=True)
    test_file.write_text('{"valid": true}', encoding="utf-8")

    import hashlib
    h = hashlib.sha256(test_file.read_bytes()).hexdigest()

    manifest_file = sandbox_root / "release_manifest.json"
    manifest_data = {
        "manifest_version": "1.0.0",
        "artifacts": [
            {
                "path": "schemas/v1/test.json",
                "size_bytes": len('{"valid": true}'),
                "sha256": h,
            }
        ]
    }
    manifest_file.write_text(json.dumps(manifest_data), encoding="utf-8")

    # Initial check passes
    ok, errs = verify_artifact_checksums(manifest_file, sandbox_root)
    assert ok is True
    assert not errs

    # Modify the artifact content (tampering with size change)
    test_file.write_text('{"valid": "tampered_payload"}', encoding="utf-8")

    ok_tampered, errs_tampered = verify_artifact_checksums(manifest_file, sandbox_root)
    assert ok_tampered is False, "Checksum verification must fail when artifact content is modified"
    assert len(errs_tampered) == 1
    assert "SIZE MISMATCH" in errs_tampered[0]

    # Tamper with same-length content (triggers cryptographic checksum mismatch)
    test_file.write_text('{"valid": fals}', encoding="utf-8")  # same 15 bytes as '{"valid": true}'
    ok_tampered_sha, errs_tampered_sha = verify_artifact_checksums(manifest_file, sandbox_root)
    assert ok_tampered_sha is False
    assert len(errs_tampered_sha) == 1
    assert "CHECKSUM MISMATCH" in errs_tampered_sha[0]


# -----------------------------------------------------------------------------
# 5. Rejection of Corrupted Signature or Wrong Key
# -----------------------------------------------------------------------------

def test_reject_corrupted_signature(tmp_path: Path):
    """Verify that corrupted signature bytes are rejected."""
    corrupted_sig = tmp_path / "corrupted.sig"
    corrupted_sig.write_bytes(b"invalid_signature_bytes_not_der_asn1")

    sig_ok, msg = verify_manifest_signature(MANIFEST_PATH, corrupted_sig, PUBKEY_PATH)
    assert sig_ok is False
    assert "failed" in msg.lower() or "invalid" in msg.lower()


def test_reject_verification_with_wrong_public_key(tmp_path: Path):
    """Verify that verifying with a different/untrusted public key is rejected."""
    fake_priv = tmp_path / "fake_priv.pem"
    fake_pub = tmp_path / "fake_pub.pem"
    assert generate_keypair(fake_priv, fake_pub) is True

    sig_ok, msg = verify_manifest_signature(MANIFEST_PATH, SIG_PATH, fake_pub)
    assert sig_ok is False, "Verification with an untrusted public key must fail"


# -----------------------------------------------------------------------------
# 6. Key Safety & Git Exclusions
# -----------------------------------------------------------------------------

def test_private_keys_are_gitignored_and_not_in_release():
    """Verify private keys are strictly gitignored and not present in the release folder."""
    assert GITIGNORE_PATH.exists()
    gitignore_text = GITIGNORE_PATH.read_text(encoding="utf-8")

    assert "*private*.pem" in gitignore_text
    assert "*.key" in gitignore_text
    assert ".release_keys/" in gitignore_text

    # Verify no private key file is in release/
    for p in RELEASE_DIR.iterdir():
        assert "private" not in p.name.lower()
        if p.suffix == ".pem":
            assert p.name == "release_public_key.pem"


# -----------------------------------------------------------------------------
# 7. Container Signing Disclaimer
# -----------------------------------------------------------------------------

def test_container_signing_disclaimer_is_explicit():
    """Verify container base image disclaimer is documented in manifest and notes."""
    manifest_data = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    disclosures = manifest_data.get("disclosures", {})

    container_disclosure = disclosures.get("container_image_signing", "")
    assert "NOT_PERFORMED" in container_disclosure
    assert "nats:2.10.22-alpine" in container_disclosure

    release_notes = (RELEASE_DIR / "RELEASE_NOTES.md").read_text(encoding="utf-8")
    assert "Container Base Image Disclaimer" in release_notes
    assert "NOT performed" in release_notes or "not performed" in release_notes.lower()


# -----------------------------------------------------------------------------
# 8. Script Execution Verification
# -----------------------------------------------------------------------------

def test_verify_release_cli_execution():
    """Verify verify_release.py CLI command executes cleanly with exit code 0."""
    script_path = REPO_ROOT / "scripts" / "verify_release.py"
    assert script_path.exists()

    res = subprocess.run(
        [sys.executable, str(script_path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert res.returncode == 0, f"verify_release.py failed: {res.stderr}"
    assert "VERIFICATION SUCCESS" in res.stdout
