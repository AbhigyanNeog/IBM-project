"""Automated Verification Suite for Module 6 STRIDE Threat Model.

Validates that security/STRIDE_THREAT_MODEL.md:
1. Exists and is populated with comprehensive architectural threat analysis.
2. Covers all 6 STRIDE threat categories (Spoofing, Tampering, Repudiation,
   Information Disclosure, Denial of Service, Elevation of Privilege).
3. Evaluates all 9 specified architectural components.
4. Includes mandatory attributes for each threat: Asset/Component, Threat Scenario,
   Potential Impact, Existing Mitigation, Remaining Gap, Recommended Mitigation,
   and Verification Evidence / Test Needed.
5. Strictly distinguishes implemented controls from proposed improvements.
6. Explicitly documents tabletop prototype assumptions without claiming absolute security.
"""

from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
THREAT_MODEL_PATH = REPO_ROOT / "security" / "STRIDE_THREAT_MODEL.md"


def test_threat_model_file_exists():
    """Verify that the STRIDE threat model document exists and is non-empty."""
    assert THREAT_MODEL_PATH.exists(), f"Missing threat model at {THREAT_MODEL_PATH}"
    content = THREAT_MODEL_PATH.read_text(encoding="utf-8")
    assert len(content) > 3000, "Threat model document is too short or incomplete."


def test_threat_model_covers_all_stride_categories():
    """Verify all 6 STRIDE pillars are formally documented."""
    content = THREAT_MODEL_PATH.read_text(encoding="utf-8").lower()
    stride_categories = [
        "spoofing",
        "tampering",
        "repudiation",
        "information disclosure",
        "denial of service",
        "elevation of privilege",
    ]
    for category in stride_categories:
        assert category in content, f"Missing STRIDE category: '{category}'"


def test_threat_model_covers_all_nine_components():
    """Verify all 9 architectural components are analyzed in the threat model."""
    content = THREAT_MODEL_PATH.read_text(encoding="utf-8").lower()
    required_components = [
        "nats integration bus",
        "message publishers",
        "schema validation",
        "dataset ingestion",
        "capture and replay",
        "service health",
        "deployment configuration",
        "release artifacts and signing",
        "operator-facing",
    ]
    for comp in required_components:
        assert comp in content, f"Missing architectural component analysis: '{comp}'"


def test_threat_model_contains_mandatory_threat_attributes():
    """Verify each threat includes all required analysis attributes."""
    content = THREAT_MODEL_PATH.read_text(encoding="utf-8")
    mandatory_fields = [
        "Asset / Component",
        "Threat Scenario",
        "Potential Impact",
        "Existing Mitigation",
        "Remaining Gap",
        "Recommended Mitigation",
        "Verification Evidence / Test Needed",
    ]
    for field in mandatory_fields:
        assert field in content, f"Missing threat attribute header: '{field}'"


def test_threat_model_distinguishes_implemented_vs_proposed():
    """Verify clear distinction between implemented controls and proposed improvements."""
    content = THREAT_MODEL_PATH.read_text(encoding="utf-8")
    assert "Implemented Controls vs. Proposed Improvements" in content
    assert "Implemented Controls (Verified in Code & Tests)" in content
    assert "Proposed Improvements (Future Production Hardening)" in content


def test_threat_model_explicitly_avoids_claiming_absolute_security():
    """Verify threat model adheres to prototype limits and avoids claiming full security."""
    content = THREAT_MODEL_PATH.read_text(encoding="utf-8").lower()
    assert "prototype" in content
    assert "controlled tabletop research prototype" in content
    assert "hardened" in content
    assert "zero-trust" in content
    assert "remaining gap" in content
