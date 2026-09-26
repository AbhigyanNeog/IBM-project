"""Module 6 Release Artifact Verification Tool.

Cryptographically verifies:
1. Manifest signature authenticity using OpenSSL ECDSA P-256 public key.
2. Complete artifact bundle integrity against manifest SHA-256 digests.

Enforces strict assurance rules:
- Unsigned releases are rejected immediately.
- Tampered or modified manifest contents are rejected.
- Modified or corrupted artifact payload files are rejected.
"""

import argparse
import hashlib
import json
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Optional


REPO_ROOT = Path(__file__).resolve().parent.parent
DEFAULT_RELEASE_DIR = REPO_ROOT / "release"
DEFAULT_MANIFEST_PATH = DEFAULT_RELEASE_DIR / "release_manifest.json"
DEFAULT_SIG_PATH = DEFAULT_RELEASE_DIR / "release_manifest.sig"
DEFAULT_PUBKEY_PATH = DEFAULT_RELEASE_DIR / "release_public_key.pem"


def calculate_sha256(path: Path) -> str:
    """Calculate SHA-256 digest of a file in 64KB chunks."""
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(65536):
            h.update(chunk)
    return h.hexdigest()


def find_openssl() -> Path | None:
    """Locate OpenSSL binary on PATH."""
    loc = shutil.which("openssl")
    return Path(loc) if loc else None


def verify_manifest_signature(
    manifest_path: Path,
    signature_path: Path,
    public_key_path: Path,
) -> tuple[bool, str]:
    """Cryptographically verify the manifest signature using OpenSSL."""
    if not manifest_path.exists():
        return False, f"Manifest file missing: '{manifest_path}'"

    if not signature_path.exists():
        return False, f"Unsigned release rejected: signature file missing ('{signature_path}')"

    if not public_key_path.exists():
        return False, f"Verification public key missing: '{public_key_path}'"

    openssl = find_openssl()
    if not openssl:
        return False, "OpenSSL executable not found on PATH. Cryptographic signature verification cannot proceed."

    try:
        res = subprocess.run(
            [
                str(openssl),
                "dgst",
                "-sha256",
                "-verify",
                str(public_key_path),
                "-signature",
                str(signature_path),
                str(manifest_path),
            ],
            capture_output=True,
            text=True,
        )
        if res.returncode == 0 and "verified ok" in res.stdout.lower():
            return True, "Digital signature verified successfully (ECDSA P-256 SHA-256)."
        else:
            err = res.stderr.strip() or res.stdout.strip()
            return False, f"Signature verification FAILED (manifest was modified or signature is invalid): {err}"
    except Exception as e:
        return False, f"Error invoking OpenSSL verification: {e}"


def verify_artifact_checksums(
    manifest_path: Path,
    repo_root: Path,
) -> tuple[bool, list[str]]:
    """Verify that every file listed in the manifest exists and matches its SHA-256 digest."""
    if not manifest_path.exists():
        return False, [f"Manifest file missing: '{manifest_path}'"]

    try:
        data = json.loads(manifest_path.read_text(encoding="utf-8"))
    except Exception as e:
        return False, [f"Failed to parse manifest JSON: {e}"]

    artifacts = data.get("artifacts", [])
    if not artifacts:
        return False, ["Manifest contains 0 artifacts."]

    errors = []
    for item in artifacts:
        rel_path = item.get("path")
        expected_sha = item.get("sha256", "").lower()
        expected_size = item.get("size_bytes")

        disk_path = repo_root / rel_path
        if not disk_path.exists():
            errors.append(f"MISSING: Artifact '{rel_path}' does not exist on disk.")
            continue

        actual_size = disk_path.stat().st_size
        if expected_size is not None and actual_size != expected_size:
            errors.append(f"SIZE MISMATCH: '{rel_path}' expected {expected_size} bytes, got {actual_size} bytes.")
            continue

        actual_sha = calculate_sha256(disk_path).lower()
        if actual_sha != expected_sha:
            errors.append(
                f"CHECKSUM MISMATCH: Artifact '{rel_path}' has been modified!\n"
                f"  Expected: {expected_sha}\n"
                f"  Actual:   {actual_sha}"
            )

    return len(errors) == 0, errors


def run_verification(
    manifest_path: Path = DEFAULT_MANIFEST_PATH,
    signature_path: Path = DEFAULT_SIG_PATH,
    public_key_path: Path = DEFAULT_PUBKEY_PATH,
    repo_root: Path = REPO_ROOT,
) -> tuple[int, dict]:
    """Execute complete release verification workflow."""
    results = {
        "manifest_path": str(manifest_path),
        "signature_valid": False,
        "signature_message": "",
        "checksums_valid": False,
        "checksum_errors": [],
        "total_artifacts_verified": 0,
    }

    # 1. Verify digital signature
    sig_ok, sig_msg = verify_manifest_signature(manifest_path, signature_path, public_key_path)
    results["signature_valid"] = sig_ok
    results["signature_message"] = sig_msg

    if not sig_ok:
        return 1, results

    # 2. Verify artifact checksums
    chk_ok, chk_errs = verify_artifact_checksums(manifest_path, repo_root)
    results["checksums_valid"] = chk_ok
    results["checksum_errors"] = chk_errs

    if manifest_path.exists():
        try:
            m_data = json.loads(manifest_path.read_text(encoding="utf-8"))
            results["total_artifacts_verified"] = len(m_data.get("artifacts", []))
        except Exception:
            pass

    exit_code = 0 if (sig_ok and chk_ok) else 1
    return exit_code, results


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="verify_release",
        description="Module 6 Release Manifest & Artifact Verification Tool.",
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=DEFAULT_MANIFEST_PATH,
        help="Path to release manifest JSON (default: %(default)s)",
    )
    parser.add_argument(
        "--signature",
        type=Path,
        default=DEFAULT_SIG_PATH,
        help="Path to detached signature file (default: %(default)s)",
    )
    parser.add_argument(
        "--public-key",
        type=Path,
        default=DEFAULT_PUBKEY_PATH,
        help="Path to verification public key (default: %(default)s)",
    )
    parser.add_argument(
        "--root",
        type=Path,
        default=REPO_ROOT,
        help="Workspace root directory (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    print("=" * 70)
    print("MODULE 6: RELEASE ARTIFACT & SIGNATURE VERIFICATION")
    print("=" * 70)

    exit_code, res = run_verification(
        manifest_path=args.manifest,
        signature_path=args.signature,
        public_key_path=args.public_key,
        repo_root=args.root,
    )

    print(f"[1] Manifest Signature Check:")
    if res["signature_valid"]:
        print(f"    -> [VERIFIED OK] {res['signature_message']}")
    else:
        print(f"    -> [REJECTED] {res['signature_message']}", file=sys.stderr)

    print(f"\n[2] Artifact Checksums Check ({res['total_artifacts_verified']} artifacts):")
    if res["checksums_valid"]:
        print(f"    -> [VERIFIED OK] All {res['total_artifacts_verified']} artifacts match manifest SHA-256 digests.")
    else:
        print(f"    -> [REJECTED] Found {len(res['checksum_errors'])} checksum mismatch(es):", file=sys.stderr)
        for err in res["checksum_errors"]:
            print(f"       - {err}", file=sys.stderr)

    print("\n" + "=" * 70)
    if exit_code == 0:
        print("VERIFICATION SUCCESS: Release integrity and authenticity confirmed.")
    else:
        print("VERIFICATION FAILED: Artifact bundle is unsigned, invalid, or tampered.")
    print("=" * 70)

    return exit_code


if __name__ == "__main__":
    sys.exit(main())
