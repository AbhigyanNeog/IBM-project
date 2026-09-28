"""
End-to-end integration and contract test for Module 2.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

import pytest
from mock_domain_fusion_consumer import verify_unit_event_contract
import unit_ai_service


def test_end_to_end_replay_and_consumer_contract():
    # Run unit AI over the pre-generated tabletop photo stream
    source_id = "cam-tabletop-photo"
    summary = unit_ai_service.run(
        source_id=source_id,
        run_id="test-run-integration",
        conf_threshold=0.35,
        device="cpu",
    )

    assert summary["processed_frames"] > 0
    assert summary["published_unit_events"] > 0

    # Verify using the mock downstream consumer
    cert = verify_unit_event_contract(source_id)
    assert cert["contract_verified"] is True
    assert cert["violations_count"] == 0
    assert cert["valid_unit_events"] == cert["total_events_consumed"]
    assert cert["valid_lineage_links"] == cert["total_events_consumed"]
