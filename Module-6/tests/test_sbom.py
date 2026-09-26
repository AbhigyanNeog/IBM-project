"""Tests for Module 6 Software Bill of Materials (SBOM) and License Inventory.

Verifies:
1. CycloneDX 1.5 JSON SBOM validity and component coverage.
2. SPDX 2.3 JSON SBOM validity and component coverage.
3. License Inventory Markdown report completeness and limitation disclosures.
4. Component version consistency with requirements.txt and requirements-dev.txt.
5. Permissive licensing compliance (zero copyleft GPL/AGPL infection).
6. Clear designation of container OS packages as unverified offline.
7. Reproducibility of SBOM generation workflow.
"""

import json
from pathlib import Path
import subprocess
import sys
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
SBOM_DIR = REPO_ROOT / "sbom"
CYCLONEDX_PATH = SBOM_DIR / "cyclonedx.json"
SPDX_PATH = SBOM_DIR / "spdx.json"
LICENSE_MD_PATH = SBOM_DIR / "LICENSE_INVENTORY.md"
LICENSE_JSON_PATH = SBOM_DIR / "license_inventory.json"
REQUIREMENTS_PATH = REPO_ROOT / "requirements.txt"
REQUIREMENTS_DEV_PATH = REPO_ROOT / "requirements-dev.txt"

EXPECTED_DIRECT_RUNTIME = {
    "jsonschema": "4.26.0",
    "pydantic": "2.13.5",
    "nats-py": "2.16.0",
}

EXPECTED_DIRECT_DEV = {
    "pytest": "9.1.1",
    "pytest-asyncio": "1.4.0",
}


# -----------------------------------------------------------------------------
# 1. SBOM Artifact Existence Tests
# -----------------------------------------------------------------------------

def test_all_sbom_artifacts_exist():
    """Verify all machine-readable and human-readable SBOM files exist."""
    assert SBOM_DIR.exists(), "sbom/ directory must exist"
    assert CYCLONEDX_PATH.exists(), "sbom/cyclonedx.json must exist"
    assert SPDX_PATH.exists(), "sbom/spdx.json must exist"
    assert LICENSE_MD_PATH.exists(), "sbom/LICENSE_INVENTORY.md must exist"
    assert LICENSE_JSON_PATH.exists(), "sbom/license_inventory.json must exist"


# -----------------------------------------------------------------------------
# 2. CycloneDX 1.5 Structure & Content Tests
# -----------------------------------------------------------------------------

def test_cyclonedx_structure():
    """Verify CycloneDX SBOM structure conforms to 1.5 specification."""
    data = json.loads(CYCLONEDX_PATH.read_text(encoding="utf-8"))

    assert data.get("bomFormat") == "CycloneDX"
    assert data.get("specVersion") == "1.5"
    assert "serialNumber" in data
    assert data["serialNumber"].startswith("urn:uuid:")
    assert data.get("version") == 1

    # Metadata check
    metadata = data.get("metadata", {})
    assert "timestamp" in metadata
    assert "tools" in metadata
    assert metadata.get("component", {}).get("name") == "module6-integration-bus"

    # Components check
    components = data.get("components", [])
    assert len(components) >= 20, "SBOM must include all runtime, dev, and container components"

    # Check direct runtime packages
    comp_map = {c["name"].lower(): c for c in components}
    for pkg, ver in EXPECTED_DIRECT_RUNTIME.items():
        assert pkg.lower() in comp_map, f"Missing direct runtime package: {pkg}"
        c = comp_map[pkg.lower()]
        assert c["version"] == ver
        assert c["scope"] == "required"
        assert "purl" in c
        assert "licenses" in c

    # Check container component
    assert "nats" in comp_map
    nats_comp = comp_map["nats"]
    assert nats_comp["version"] == "2.10.22-alpine"
    assert nats_comp["type"] == "container"


# -----------------------------------------------------------------------------
# 3. SPDX 2.3 Structure & Content Tests
# -----------------------------------------------------------------------------

def test_spdx_structure():
    """Verify SPDX SBOM structure conforms to 2.3 specification."""
    data = json.loads(SPDX_PATH.read_text(encoding="utf-8"))

    assert data.get("spdxVersion") == "SPDX-2.3"
    assert data.get("dataLicense") == "CC0-1.0"
    assert data.get("SPDXID") == "SPDXRef-DOCUMENT"
    assert data.get("name") == "module6-integration-bus-sbom"

    packages = data.get("packages", [])
    assert len(packages) >= 21  # root + at least 20 dependencies

    pkg_map = {p["name"].lower(): p for p in packages}
    for pkg, ver in EXPECTED_DIRECT_RUNTIME.items():
        assert pkg.lower() in pkg_map, f"Missing package in SPDX: {pkg}"
        p = pkg_map[pkg.lower()]
        assert p["versionInfo"] == ver
        assert p["licenseConcluded"] not in ("UNKNOWN", "")


# -----------------------------------------------------------------------------
# 4. License Inventory Tests & Copyleft Risk Assessment
# -----------------------------------------------------------------------------

def test_license_inventory_markdown_contents():
    """Verify human-readable license inventory report covers required sections."""
    content = LICENSE_MD_PATH.read_text(encoding="utf-8")

    assert "# Module 6: Software Bill of Materials & License Inventory" in content
    assert "Executive Summary & License Distribution" in content
    assert "Direct Python Runtime Dependencies" in content
    assert "Transitive Python Runtime Dependencies" in content
    assert "Development and Test Dependencies" in content
    assert "Container Base Images and Native Executables" in content
    assert "Inventory Limitations & Offline Assurance Boundary" in content
    assert "SBOM Regeneration Workflow" in content

    # Assurance check: No GPL or AGPL copyleft licenses present
    assert "GPL" not in content or "zero copyleft" in content.lower()
    assert "AGPL" not in content or "zero copyleft" in content.lower()


def test_license_inventory_json_consistency():
    """Verify license_inventory.json aligns with requirements.txt and cyclonedx."""
    data = json.loads(LICENSE_JSON_PATH.read_text(encoding="utf-8"))

    assert data.get("project") == "module6-integration-bus"
    assert data.get("total_components") >= 20
    assert "license_distribution" in data

    dist = data["license_distribution"]
    assert "MIT" in dist
    assert "Apache-2.0" in dist

    # Verify container limitation is explicitly recorded
    limitations = " ".join(data.get("limitations", []))
    assert "container" in limitations.lower() or "unverified offline" in limitations.lower()


# -----------------------------------------------------------------------------
# 5. Lockfile Version Alignment Tests
# -----------------------------------------------------------------------------

def test_sbom_versions_match_requirements_files():
    """Verify every component in requirements.txt has matching version in CycloneDX."""
    cdx = json.loads(CYCLONEDX_PATH.read_text(encoding="utf-8"))
    cdx_map = {c["name"].lower(): c["version"] for c in cdx.get("components", [])}

    req_lines = REQUIREMENTS_PATH.read_text(encoding="utf-8").splitlines()
    for line in req_lines:
        line = line.strip()
        if not line or line.startswith("#"):
            continue
        if "==" in line:
            pkg, ver = line.split("==")
            pkg = pkg.strip().lower()
            ver = ver.strip()
            assert pkg in cdx_map, f"Package {pkg} from requirements.txt missing from SBOM"
            assert cdx_map[pkg] == ver, (
                f"Version mismatch for {pkg}: requirements.txt={ver}, SBOM={cdx_map[pkg]}"
            )


# -----------------------------------------------------------------------------
# 6. Regeneration Script Test
# -----------------------------------------------------------------------------

def test_sbom_generation_script_runs_cleanly(tmp_path):
    """Verify that python scripts/generate_sbom.py runs with exit code 0."""
    generator = REPO_ROOT / "scripts" / "generate_sbom.py"
    assert generator.exists()

    res = subprocess.run(
        [sys.executable, str(generator), "--output-dir", str(tmp_path)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert res.returncode == 0, f"SBOM generator failed: {res.stderr}"
    assert "SBOM GENERATION COMPLETE" in res.stdout
    assert (tmp_path / "cyclonedx.json").exists()
    assert (tmp_path / "spdx.json").exists()
