"""Module 6 Release Manifest & Artifact Signing Tool.

Creates the release manifest cataloging all Module 6 release artifacts,
computes deterministic SHA-256 digests, and cryptographically signs the manifest
using OpenSSL ECDSA P-256 (prime256v1) with SHA-256.

Adheres strictly to project assurance rules:
- Private keys are NEVER hardcoded or committed to git.
- Explicitly discloses that upstream container base images are not signed.
- Operates 100% offline without remote network access.
"""

import argparse
from datetime import datetime, timezone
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


def collect_release_artifacts(repo_root: Path) -> list[dict]:
    """Collect all official Module 6 release artifacts with relative paths, sizes, and SHA-256."""
    artifact_paths = []

    # 1. Schemas & Registry
    artifact_paths.append(repo_root / "schemas" / "registry.json")
    for p in sorted((repo_root / "schemas" / "v1").glob("*.json")):
        artifact_paths.append(p)

    # 2. Source Code
    for p in sorted((repo_root / "src" / "module6").glob("*.py")):
        artifact_paths.append(p)

    # 3. Project Configuration & Lockfiles
    for name in ("pyproject.toml", "requirements.txt", "requirements-dev.txt", "docker-compose.yml"):
        p = repo_root / name
        if p.exists():
            artifact_paths.append(p)

    # 4. Deployment Profiles
    for p in sorted((repo_root / "deployments").rglob("*")):
        if p.is_file() and p.name != ".gitkeep":
            artifact_paths.append(p)

    # 5. SBOM Artifacts
    for p in sorted((repo_root / "sbom").glob("*")):
        if p.is_file():
            artifact_paths.append(p)

    # 6. Security Reports
    for p in sorted((repo_root / "security").glob("*")):
        if p.is_file():
            artifact_paths.append(p)

    # 7. Dataset Manifest
    p_manifest = repo_root / "datasets" / "manifest.json"
    if p_manifest.exists():
        artifact_paths.append(p_manifest)

    # Remove duplicates and ensure existence
    artifact_paths = sorted(list(set(p for p in artifact_paths if p.exists())))

    artifacts = []
    for p in artifact_paths:
        rel_posix = p.relative_to(repo_root).as_posix()
        size_bytes = p.stat().st_size
        sha256_hash = calculate_sha256(p)
        artifacts.append({
            "path": rel_posix,
            "size_bytes": size_bytes,
            "sha256": sha256_hash,
        })

    return artifacts


def build_release_manifest(repo_root: Path, version: str = "0.1.0") -> dict:
    """Build canonical release manifest dictionary."""
    timestamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    artifacts = collect_release_artifacts(repo_root)

    return {
        "manifest_version": "1.0.0",
        "project": "module6-integration-bus",
        "release_version": version,
        "created_at": timestamp,
        "hash_algorithm": "SHA-256",
        "signature_algorithm": "ECDSA-P256-SHA256",
        "total_artifacts": len(artifacts),
        "artifacts": artifacts,
        "disclosures": {
            "container_image_signing": (
                "NOT_PERFORMED (Upstream base image nats:2.10.22-alpine is referenced; "
                "no custom container image was built or signed in Module 6)"
            ),
            "key_management": (
                "Private signing keys are held strictly in secure offline custody and "
                "are never committed to version control. The release public key is "
                "provided for independent signature verification."
            ),
        },
    }


def generate_keypair(private_key_path: Path, public_key_path: Path) -> bool:
    """Generate OpenSSL ECDSA P-256 keypair."""
    openssl = find_openssl()
    if not openssl:
        print("[!] Error: OpenSSL executable not found on PATH.", file=sys.stderr)
        return False

    private_key_path.parent.mkdir(parents=True, exist_ok=True)
    public_key_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        # Generate private key (prime256v1)
        subprocess.run(
            [str(openssl), "ecparam", "-name", "prime256v1", "-genkey", "-noout", "-out", str(private_key_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        # Extract public key
        subprocess.run(
            [str(openssl), "ec", "-in", str(private_key_path), "-pubout", "-out", str(public_key_path)],
            check=True,
            capture_output=True,
            text=True,
        )
        return True
    except subprocess.CalledProcessError as e:
        print(f"[!] Key generation failed: {e.stderr}", file=sys.stderr)
        return False


def sign_manifest(
    manifest_path: Path,
    private_key_path: Path,
    signature_path: Path,
) -> bool:
    """Sign manifest file using OpenSSL ECDSA P-256 with SHA-256."""
    openssl = find_openssl()
    if not openssl:
        print("[!] Error: OpenSSL executable not found on PATH.", file=sys.stderr)
        return False

    if not manifest_path.exists():
        print(f"[!] Error: Manifest '{manifest_path}' does not exist.", file=sys.stderr)
        return False

    if not private_key_path.exists():
        print(f"[!] Error: Private key '{private_key_path}' does not exist.", file=sys.stderr)
        return False

    signature_path.parent.mkdir(parents=True, exist_ok=True)

    try:
        # Sign manifest
        subprocess.run(
            [
                str(openssl),
                "dgst",
                "-sha256",
                "-sign",
                str(private_key_path),
                "-out",
                str(signature_path),
                str(manifest_path),
            ],
            check=True,
            capture_output=True,
            text=True,
        )
        return True
    except subprocess.CalledProcessError as e:
        print(f"[!] Signing failed: {e.stderr}", file=sys.stderr)
        return False


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        prog="sign_release",
        description="Module 6 Release Manifest & Artifact Signing Tool.",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=DEFAULT_RELEASE_DIR,
        help="Directory to write release artifacts (default: %(default)s)",
    )
    parser.add_argument(
        "--private-key",
        type=Path,
        default=None,
        help="Path to ECDSA P-256 private key for signing",
    )
    parser.add_argument(
        "--generate-keys",
        action="store_true",
        help="Generate a new ECDSA keypair if private key is not specified",
    )
    parser.add_argument(
        "--manifest-only",
        action="store_true",
        help="Generate release manifest without signing",
    )
    parser.add_argument(
        "--version",
        default="0.1.0",
        help="Release version string (default: %(default)s)",
    )
    args = parser.parse_args(argv)

    print("=" * 70)
    print("MODULE 6: RELEASE MANIFEST & ARTIFACT SIGNING")
    print("=" * 70)

    out_dir: Path = args.output_dir
    out_dir.mkdir(parents=True, exist_ok=True)
    manifest_path = out_dir / "release_manifest.json"
    sig_path = out_dir / "release_manifest.sig"
    pubkey_path = out_dir / "release_public_key.pem"

    # 1. Build Manifest
    print("[1] Collecting release artifacts and computing SHA-256 digests...")
    manifest_data = build_release_manifest(REPO_ROOT, version=args.version)
    manifest_path.write_text(json.dumps(manifest_data, indent=2, sort_keys=True), encoding="utf-8")
    print(f"[+] Wrote release manifest: {manifest_path.relative_to(REPO_ROOT)} ({manifest_data['total_artifacts']} artifacts)")

    if args.manifest_only:
        print("[*] Completed manifest generation (--manifest-only requested).")
        return 0

    # 2. Key Handling
    priv_key: Optional[Path] = args.private_key
    if priv_key is None and args.generate_keys:
        ephemeral_key_dir = REPO_ROOT / ".release_keys"
        ephemeral_key_dir.mkdir(parents=True, exist_ok=True)
        priv_key = ephemeral_key_dir / "release_private_key.pem"
        print(f"[2] Generating new ECDSA P-256 keypair in {ephemeral_key_dir.relative_to(REPO_ROOT)}...")
        if not generate_keypair(priv_key, pubkey_path):
            return 1
        print(f"[+] Generated private key: {priv_key.relative_to(REPO_ROOT)} (DO NOT COMMIT)")
        print(f"[+] Exported public key : {pubkey_path.relative_to(REPO_ROOT)}")
    elif priv_key is None:
        print("[!] No private key specified. Use --private-key <path> or --generate-keys.", file=sys.stderr)
        return 1
    else:
        # Extract public key from existing private key if not present
        if not pubkey_path.exists():
            openssl = find_openssl()
            if openssl:
                subprocess.run(
                    [str(openssl), "ec", "-in", str(priv_key), "-pubout", "-out", str(pubkey_path)],
                    check=True,
                    capture_output=True,
                )
                print(f"[+] Exported public key : {pubkey_path.relative_to(REPO_ROOT)}")

    # 3. Sign Manifest
    print(f"[3] Signing manifest using OpenSSL ECDSA P-256...")
    if not sign_manifest(manifest_path, priv_key, sig_path):
        return 1

    print(f"[+] Detached signature created: {sig_path.relative_to(REPO_ROOT)}")
    print("=" * 70)
    print("RELEASE SIGNING COMPLETED SUCCESSFULLY.")
    print("=" * 70)
    return 0


if __name__ == "__main__":
    sys.exit(main())
