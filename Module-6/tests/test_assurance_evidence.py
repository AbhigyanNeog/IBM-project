"""Automated Verification Suite for Module 6 Assurance Evidence Framework.

Validates:
1. Existence and completeness of security/ASSURANCE_EVIDENCE.md.
2. Structure, validity, and completeness of security/assurance_evidence_index.json.
3. 100% of referenced evidence files exist on disk.
4. All 13 mandatory functional areas are represented by claims.
5. Implementation statuses are valid and gaps are transparently flagged.
6. Formal non-production / non-certification disclaimers are present.
7. scripts/generate_assurance_index.py executes successfully with exit code 0.
"""

import json
from pathlib import Path
import subprocess
import sys
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
EVIDENCE_MD_PATH = REPO_ROOT / "security" / "ASSURANCE_EVIDENCE.md"
INDEX_JSON_PATH = REPO_ROOT / "security" / "assurance_evidence_index.json"
GENERATOR_SCRIPT = REPO_ROOT / "scripts" / "generate_assurance_index.py"


def test_assurance_evidence_document_exists():
    """Verify that the markdown assurance document exists and is substantial."""
    assert EVIDENCE_MD_PATH.exists(), f"Missing assurance doc at {EVIDENCE_MD_PATH}"
    content = EVIDENCE_MD_PATH.read_text(encoding="utf-8")
    assert len(content) > 5000, "Assurance evidence document is incomplete."


def test_assurance_evidence_index_json_validity():
    """Verify machine-readable index exists, is valid JSON, and has required structure."""
    assert INDEX_JSON_PATH.exists(), f"Missing index JSON at {INDEX_JSON_PATH}"
    data = json.loads(INDEX_JSON_PATH.read_text(encoding="utf-8"))

    assert "metadata" in data
    assert "claims" in data
    meta = data["metadata"]
    assert meta["total_claims"] >= 19
    assert meta["missing_evidence_count"] == 0


def test_every_claim_has_mandatory_fields():
    """Verify every claim contains all required attributes."""
    data = json.loads(INDEX_JSON_PATH.read_text(encoding="utf-8"))
    claims = data["claims"]

    mandatory_keys = [
        "claim_id",
        "category",
        "statement",
        "argument",
        "required_evidence",
        "evidence_locations",
        "verification_method",
        "status",
        "limitations",
    ]

    for c in claims:
        for k in mandatory_keys:
            assert k in c and c[k], f"Claim {c.get('claim_id')} missing attribute '{k}'"

        assert c["status"] in ("VERIFIED", "PARTIALLY_VERIFIED", "KNOWN_GAP", "KNOWN_LIMITATION"), (
            f"Invalid status '{c['status']}' in claim {c['claim_id']}"
        )


def test_all_referenced_evidence_files_exist_on_disk():
    """Verify 100% of files referenced in evidence_locations exist on disk."""
    data = json.loads(INDEX_JSON_PATH.read_text(encoding="utf-8"))
    missing = []

    for c in data["claims"]:
        for loc in c.get("evidence_locations", []):
            rel_path = loc.get("path")
            if rel_path:
                disk_path = REPO_ROOT / rel_path
                if not disk_path.exists():
                    missing.append((c["claim_id"], rel_path))

    assert not missing, f"Missing evidence files detected: {missing}"


def test_all_thirteen_required_areas_are_covered():
    """Verify all 13 specified areas from the prompt are represented by claims."""
    data = json.loads(INDEX_JSON_PATH.read_text(encoding="utf-8"))
    categories = [c["category"].lower() for c in data["claims"]]
    full_text = " ".join(categories)

    required_keywords = [
        "schema validation",
        "frozen message contracts",
        "nats message routing",
        "mock publisher",
        "capture and replay",
        "dataset integrity",
        "service health",
        "offline operation",
        "dependency pinning",
        "sbom generation",
        "vulnerability scanning",
        "artifact signing",
        "recovery testing",
    ]

    for kw in required_keywords:
        assert kw in full_text, f"Missing required assurance area: '{kw}'"


def test_assurance_document_disclaims_production_and_certification():
    """Verify presence of explicit disclaimers regarding production readiness and certification."""
    content = EVIDENCE_MD_PATH.read_text(encoding="utf-8").lower()
    assert "disclaimer" in content
    assert "research prototype" in content
    assert "not" in content and "certified" in content
    assert "known limitations" in content or "known_gap" in content


def test_evidence_index_generator_script_runs_cleanly():
    """Verify that python scripts/generate_assurance_index.py executes with exit code 0."""
    res = subprocess.run(
        [sys.executable, str(GENERATOR_SCRIPT)],
        capture_output=True,
        text=True,
        timeout=10,
    )
    assert res.returncode == 0, f"Generator script failed: {res.stderr}"
    assert "Missing Evidence Files: 0" in res.stdout
