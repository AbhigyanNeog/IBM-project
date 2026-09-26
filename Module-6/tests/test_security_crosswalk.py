"""Automated Verification Suite for Module 6 Security Control Crosswalk.

Validates that security/SECURITY_CONTROL_CROSSWALK.md:
1. Exists and contains comprehensive control crosswalk mappings.
2. References NIST SP 800-53 Rev. 5 and NIST SP 800-171.
3. Distinguishes all 4 implementation statuses:
   - Implemented and Verified
   - Partially Implemented
   - Planned
   - Not Applicable
4. Explicitly disclaims formal certification, compliance, and claims of absolute security.
5. Explicitly treats Indian regulatory mappings (CERT-In, BIS) as candidate mappings requiring qualified review.
6. Summarizes the prototype's most significant security gaps.
"""

from pathlib import Path
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
CROSSWALK_PATH = REPO_ROOT / "security" / "SECURITY_CONTROL_CROSSWALK.md"


def test_crosswalk_file_exists():
    """Verify that the security control crosswalk document exists and is substantial."""
    assert CROSSWALK_PATH.exists(), f"Missing crosswalk at {CROSSWALK_PATH}"
    content = CROSSWALK_PATH.read_text(encoding="utf-8")
    assert len(content) > 3000, "Security crosswalk document is too short or incomplete."


def test_crosswalk_references_nist_frameworks():
    """Verify official reference to NIST SP 800-53 and NIST SP 800-171."""
    content = CROSSWALK_PATH.read_text(encoding="utf-8")
    assert "NIST SP 800-53" in content
    assert "NIST SP 800-171" in content


def test_crosswalk_includes_all_four_implementation_statuses():
    """Verify all four implementation statuses are explicitly distinguished."""
    content = CROSSWALK_PATH.read_text(encoding="utf-8")
    assert "Implemented and Verified" in content
    assert "Partially Implemented" in content
    assert "Planned" in content
    assert "Not Applicable" in content


def test_crosswalk_contains_formal_non_conformance_disclaimers():
    """Verify crosswalk disclaims formal certification, compliance, and mapping equivalence."""
    content = CROSSWALK_PATH.read_text(encoding="utf-8").lower()
    assert "disclaimer" in content
    assert "not constitute" in content or "no claim" in content
    assert "mapping alone does not prove compliance" in content or "mapping does not equal compliance" in content


def test_crosswalk_treats_indian_standards_as_candidate_mappings():
    """Verify Indian frameworks are explicitly marked as candidate mappings requiring qualified review."""
    content = CROSSWALK_PATH.read_text(encoding="utf-8")
    assert "CERT-In" in content
    assert "IS/ISO/IEC 27001" in content or "27001" in content
    assert "candidate mapping" in content.lower() or "candidate alignments" in content.lower()
    assert "qualified review" in content.lower()


def test_crosswalk_documents_significant_prototype_gaps():
    """Verify crosswalk enumerates significant prototype gaps and limitations."""
    content = CROSSWALK_PATH.read_text(encoding="utf-8")
    assert "Summary of Significant Security Gaps" in content
    assert "Unauthenticated NATS Broker" in content
    assert "Plaintext In-Transit Transport" in content or "Plaintext" in content
