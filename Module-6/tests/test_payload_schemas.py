"""Unit tests for the 9 Frozen Version 1 Payload JSON Schemas."""

import json
from pathlib import Path
import pytest
import jsonschema
from jsonschema.exceptions import ValidationError

from module6.registry import (
    MessageType,
    FROZEN_SUBJECTS,
    SCHEMA_FILES,
    get_payload_schema,
    get_subject_for_type,
    get_type_for_subject,
)

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "v1"
SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas" / "v1"

# Mapping each message type to its valid fixture filename and invalid fixture filename
TYPE_FIXTURES = [
    (MessageType.SOURCE_FRAME, "source_frame_valid.json", "source_frame_missing_checksum.json"),
    (MessageType.SOURCE_HEALTH, "source_health_valid.json", "source_health_invalid_rate.json"),
    (MessageType.UNIT_EVENT, "unit_event_valid.json", "unit_event_invalid_confidence.json"),
    (MessageType.DOMAIN_ALERT, "domain_alert_valid.json", "domain_alert_missing_risk.json"),
    (MessageType.RECOMMENDATION, "recommendation_valid.json", "recommendation_missing_alert_ids.json"),
    (MessageType.APPROVAL_DECISION, "approval_decision_valid.json", "approval_decision_missing_decision.json"),
    (MessageType.DECISION_STATUS, "decision_status_valid.json", "decision_status_missing_audit_ref.json"),
    (MessageType.STATE_UPDATE, "state_update_valid.json", "state_update_invalid_stream_version.json"),
    (MessageType.SERVICE_HEALTH, "service_health_valid.json", "service_health_missing_service_id.json"),
]

EXPECTED_FROZEN_SUBJECTS = {
    MessageType.SOURCE_FRAME: "hev.v1.source.frame",
    MessageType.SOURCE_HEALTH: "hev.v1.source.health",
    MessageType.UNIT_EVENT: "hev.v1.unit.event",
    MessageType.DOMAIN_ALERT: "hev.v1.domain.alert",
    MessageType.RECOMMENDATION: "hev.v1.recommendation",
    MessageType.APPROVAL_DECISION: "hev.v1.approval.decision",
    MessageType.DECISION_STATUS: "hev.v1.decision.status",
    MessageType.STATE_UPDATE: "hev.v1.state.update",
    MessageType.SERVICE_HEALTH: "hev.v1.service.health",
}


def test_frozen_subjects_registry_exact_match():
    """Verify that all 9 frozen subjects match the specification exactly."""
    assert len(FROZEN_SUBJECTS) == 9
    for msg_type, expected_subject in EXPECTED_FROZEN_SUBJECTS.items():
        assert FROZEN_SUBJECTS[msg_type] == expected_subject
        assert get_subject_for_type(msg_type) == expected_subject
        assert get_type_for_subject(expected_subject) == msg_type


@pytest.mark.parametrize("msg_type", list(MessageType))
def test_schema_files_exist_and_are_valid_json_schema(msg_type):
    """Verify that each payload schema file exists and is valid JSON schema."""
    schema = get_payload_schema(msg_type)
    validator_cls = jsonschema.validators.validator_for(schema)
    validator_cls.check_schema(schema)


@pytest.mark.parametrize("msg_type, valid_fixture_name, _", TYPE_FIXTURES)
def test_valid_payload_fixtures_pass_validation(msg_type, valid_fixture_name, _):
    """Verify that all valid fixtures pass schema validation."""
    schema = get_payload_schema(msg_type)
    fixture_path = FIXTURES_DIR / "valid" / valid_fixture_name
    with open(fixture_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    # Should validate without raising
    jsonschema.validate(
        instance=payload,
        schema=schema,
        format_checker=jsonschema.FormatChecker(),
    )


@pytest.mark.parametrize("msg_type, _, invalid_fixture_name", TYPE_FIXTURES)
def test_invalid_payload_fixtures_are_rejected(msg_type, _, invalid_fixture_name):
    """Verify that intentionally invalid fixtures fail schema validation."""
    schema = get_payload_schema(msg_type)
    fixture_path = FIXTURES_DIR / "invalid" / invalid_fixture_name
    with open(fixture_path, "r", encoding="utf-8") as f:
        payload = json.load(f)

    with pytest.raises(ValidationError):
        jsonschema.validate(
            instance=payload,
            schema=schema,
            format_checker=jsonschema.FormatChecker(),
        )


@pytest.mark.parametrize("msg_type, valid_fixture_name, _", TYPE_FIXTURES)
def test_required_payload_fields_enforced(msg_type, valid_fixture_name, _):
    """Verify that omitting each required field causes a validation failure."""
    schema = get_payload_schema(msg_type)
    fixture_path = FIXTURES_DIR / "valid" / valid_fixture_name
    with open(fixture_path, "r", encoding="utf-8") as f:
        base_payload = json.load(f)

    required_fields = schema.get("required", [])
    assert len(required_fields) > 0, f"Schema for {msg_type} has no required fields defined!"

    for field in required_fields:
        modified_payload = dict(base_payload)
        del modified_payload[field]
        with pytest.raises(ValidationError) as exc_info:
            jsonschema.validate(
                instance=modified_payload,
                schema=schema,
                format_checker=jsonschema.FormatChecker(),
            )
        assert field in exc_info.value.message
