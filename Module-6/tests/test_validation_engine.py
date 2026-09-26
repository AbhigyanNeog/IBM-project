"""Tests for Module 6 Validation Engine, Envelope Builder, and Structured Errors."""

import json
from pathlib import Path
import pytest

from module6 import (
    ContractValidationError,
    MessageType,
    ValidationErrorDetail,
    build_envelope,
    validate_envelope,
    validate_message,
    validate_payload,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "v1"

ALL_MESSAGE_TYPES = [
    MessageType.SOURCE_FRAME,
    MessageType.SOURCE_HEALTH,
    MessageType.UNIT_EVENT,
    MessageType.DOMAIN_ALERT,
    MessageType.RECOMMENDATION,
    MessageType.APPROVAL_DECISION,
    MessageType.DECISION_STATUS,
    MessageType.STATE_UPDATE,
    MessageType.SERVICE_HEALTH,
]


def load_fixture(subdir: str, filename: str) -> dict:
    with open(FIXTURES_DIR / subdir / filename, "r", encoding="utf-8") as f:
        return json.load(f)


# --- 1. Envelope Builder Tests ---

def test_build_envelope_defaults():
    """Verify build_envelope generates valid defaults for UUIDs and timestamps."""
    payload = load_fixture("valid", "source_health_valid.json")
    msg = build_envelope(
        message_type=MessageType.SOURCE_HEALTH,
        payload=payload,
        producer="module-1",
        run_id="run-test-101",
    )

    assert msg["message_type"] == "SourceHealth"
    assert msg["producer"] == "module-1"
    assert msg["run_id"] == "run-test-101"
    assert msg["schema_version"] == "1.0.0"
    assert len(msg["message_id"]) > 0
    assert len(msg["produced_at"]) > 0
    assert len(msg["correlation_id"]) > 0
    # Causation ID defaults to message_id for root events
    assert msg["causation_id"] == msg["message_id"]
    assert msg["payload"] == payload


def test_build_envelope_preserves_custom_ids():
    """Verify build_envelope preserves explicit correlation_id, causation_id, and message_id."""
    payload = load_fixture("valid", "source_health_valid.json")
    custom_msg_id = "custom-msg-999"
    custom_corr_id = "custom-corr-111"
    custom_cause_id = "custom-cause-000"
    custom_ts = "2026-09-23T12:00:00Z"

    msg = build_envelope(
        message_type="SourceHealth",
        payload=payload,
        producer="module-1",
        run_id="run-test-101",
        message_id=custom_msg_id,
        correlation_id=custom_corr_id,
        causation_id=custom_cause_id,
        produced_at=custom_ts,
    )

    assert msg["message_id"] == custom_msg_id
    assert msg["correlation_id"] == custom_corr_id
    assert msg["causation_id"] == custom_cause_id
    assert msg["produced_at"] == custom_ts


def test_build_envelope_rejects_unsupported_version():
    """Verify build_envelope fails on unsupported schema versions."""
    payload = load_fixture("valid", "source_health_valid.json")
    with pytest.raises(ContractValidationError) as exc_info:
        build_envelope(
            message_type="SourceHealth",
            payload=payload,
            producer="module-1",
            run_id="run-test-101",
            schema_version="99.0.0",
        )
    assert "unsupported schema version" in str(exc_info.value).lower()


def test_build_envelope_rejects_invalid_payload_by_default():
    """Verify build_envelope validates the payload immediately and raises on failure."""
    invalid_payload = load_fixture("invalid", "source_health_invalid_rate.json")
    with pytest.raises(ContractValidationError) as exc_info:
        build_envelope(
            message_type="SourceHealth",
            payload=invalid_payload,
            producer="module-1",
            run_id="run-test-101",
        )
    err = exc_info.value.errors[0]
    assert err.location == "payload"
    assert "frame_rate" in err.field_path


# --- 2. Envelope Validator Tests ---

def test_validate_envelope_valid():
    """Verify validate_envelope succeeds on a valid envelope fixture."""
    valid_env = load_fixture("valid", "envelope_valid.json")
    errors = validate_envelope(valid_env)
    assert errors == []


def test_validate_envelope_missing_field():
    """Verify validate_envelope flags missing fields with location='envelope'."""
    invalid_env = load_fixture("invalid", "envelope_missing_required.json")
    errors = validate_envelope(invalid_env, raise_on_error=False)
    assert len(errors) > 0
    assert all(e.location == "envelope" for e in errors)
    assert any("message_id" in e.field_path for e in errors)


def test_validate_envelope_unknown_message_type():
    """Verify validate_envelope flags unrecognized message types."""
    invalid_env = load_fixture("invalid", "envelope_invalid_type.json")
    errors = validate_envelope(invalid_env, raise_on_error=False)
    assert len(errors) > 0
    assert any(e.location == "envelope" and "message_type" in e.field_path for e in errors)


def test_validate_envelope_non_dict():
    """Verify validate_envelope raises if passed a non-dict."""
    with pytest.raises(ContractValidationError) as exc_info:
        validate_envelope(["not", "a", "dict"])
    assert exc_info.value.errors[0].location == "envelope"


# --- 3. Strict Payload Validator Tests ---

@pytest.mark.parametrize("msg_type", ALL_MESSAGE_TYPES)
def test_validate_payload_valid_all_types(msg_type):
    """Verify validate_payload accepts valid payloads for every frozen type."""
    type_to_fixture = {
        MessageType.SOURCE_FRAME: "source_frame_valid.json",
        MessageType.SOURCE_HEALTH: "source_health_valid.json",
        MessageType.UNIT_EVENT: "unit_event_valid.json",
        MessageType.DOMAIN_ALERT: "domain_alert_valid.json",
        MessageType.RECOMMENDATION: "recommendation_valid.json",
        MessageType.APPROVAL_DECISION: "approval_decision_valid.json",
        MessageType.DECISION_STATUS: "decision_status_valid.json",
        MessageType.STATE_UPDATE: "state_update_valid.json",
        MessageType.SERVICE_HEALTH: "service_health_valid.json",
    }
    payload = load_fixture("valid", type_to_fixture[msg_type])
    errors = validate_payload(msg_type, payload)
    assert errors == []


def test_validate_payload_rejects_unsupported_version():
    """Verify validate_payload rejects unsupported schema version."""
    payload = load_fixture("valid", "unit_event_valid.json")
    with pytest.raises(ContractValidationError) as exc_info:
        validate_payload("UnitEvent", payload, schema_version="2.0.0")
    assert "unsupported schema version '2.0.0'" in str(exc_info.value).lower()


def test_validate_payload_rejects_unknown_message_type():
    """Verify validate_payload rejects unknown message types."""
    payload = {"some": "data"}
    with pytest.raises(ContractValidationError) as exc_info:
        validate_payload("BogusMessage", payload)
    assert "unknown message type 'bogusmessage'" in str(exc_info.value).lower()


def test_validate_payload_rejects_non_dict():
    """Verify validate_payload rejects non-dict payload objects."""
    with pytest.raises(ContractValidationError) as exc_info:
        validate_payload("SourceHealth", "not a dict")
    assert exc_info.value.errors[0].location == "payload"


# --- 4. Complete Message Validator Tests ---

@pytest.mark.parametrize("msg_type", ALL_MESSAGE_TYPES)
def test_validate_message_roundtrip_all_valid_types(msg_type):
    """Verify build_envelope and validate_message work end-to-end for all 9 types."""
    type_to_fixture = {
        MessageType.SOURCE_FRAME: "source_frame_valid.json",
        MessageType.SOURCE_HEALTH: "source_health_valid.json",
        MessageType.UNIT_EVENT: "unit_event_valid.json",
        MessageType.DOMAIN_ALERT: "domain_alert_valid.json",
        MessageType.RECOMMENDATION: "recommendation_valid.json",
        MessageType.APPROVAL_DECISION: "approval_decision_valid.json",
        MessageType.DECISION_STATUS: "decision_status_valid.json",
        MessageType.STATE_UPDATE: "state_update_valid.json",
        MessageType.SERVICE_HEALTH: "service_health_valid.json",
    }
    payload = load_fixture("valid", type_to_fixture[msg_type])
    msg = build_envelope(
        message_type=msg_type,
        payload=payload,
        producer=f"test-producer-{msg_type.value}",
        run_id="run-all-valid",
    )
    is_valid, errors = validate_message(msg)
    assert is_valid is True
    assert errors == []


def test_validate_message_distinguishes_envelope_and_payload_errors():
    """Verify that validate_message clearly attributes errors to envelope vs payload."""
    # Create a message with both envelope flaw (missing run_id) and payload flaw (invalid frame_rate)
    bad_payload = load_fixture("invalid", "source_health_invalid_rate.json")
    message = {
        "message_id": "msg-001",
        "message_type": "SourceHealth",
        "schema_version": "1.0.0",
        # missing "run_id"
        "producer": "module-1",
        "produced_at": "2026-09-23T12:00:00Z",
        "correlation_id": "corr-001",
        "causation_id": "cause-001",
        "payload": bad_payload,
    }

    is_valid, errors = validate_message(message, raise_on_error=False)
    assert is_valid is False
    locations = {e.location for e in errors}
    assert "envelope" in locations
    assert "payload" in locations

    # Check field paths
    envelope_err = next(e for e in errors if e.location == "envelope")
    payload_err = next(e for e in errors if e.location == "payload")
    assert "run_id" in envelope_err.field_path
    assert "frame_rate" in payload_err.field_path
