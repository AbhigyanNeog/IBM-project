"""Unit tests for the Common Message Envelope JSON Schema."""

import json
from pathlib import Path
import pytest
import jsonschema
from jsonschema.exceptions import ValidationError

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "v1"
SCHEMAS_DIR = Path(__file__).resolve().parent.parent / "schemas" / "v1"


@pytest.fixture
def envelope_schema():
    with open(SCHEMAS_DIR / "envelope.json", "r", encoding="utf-8") as f:
        return json.load(f)


def test_envelope_schema_is_valid_json_schema(envelope_schema):
    """Verify that the envelope schema itself is a valid JSON schema."""
    validator_cls = jsonschema.validators.validator_for(envelope_schema)
    validator_cls.check_schema(envelope_schema)


def test_envelope_valid_fixture(envelope_schema):
    """Verify that a well-formed envelope passes schema validation."""
    with open(FIXTURES_DIR / "valid" / "envelope_valid.json", "r", encoding="utf-8") as f:
        valid_envelope = json.load(f)

    # Should not raise
    jsonschema.validate(
        instance=valid_envelope,
        schema=envelope_schema,
        format_checker=jsonschema.FormatChecker(),
    )


def test_envelope_missing_required_field_fails(envelope_schema):
    """Verify that missing a required envelope field raises ValidationError."""
    with open(FIXTURES_DIR / "invalid" / "envelope_missing_required.json", "r", encoding="utf-8") as f:
        invalid_envelope = json.load(f)

    with pytest.raises(ValidationError) as exc_info:
        jsonschema.validate(
            instance=invalid_envelope,
            schema=envelope_schema,
            format_checker=jsonschema.FormatChecker(),
        )
    assert "message_id" in exc_info.value.message


def test_envelope_invalid_message_type_fails(envelope_schema):
    """Verify that an unrecognized/unfrozen message_type raises ValidationError."""
    with open(FIXTURES_DIR / "invalid" / "envelope_invalid_type.json", "r", encoding="utf-8") as f:
        invalid_envelope = json.load(f)

    with pytest.raises(ValidationError) as exc_info:
        jsonschema.validate(
            instance=invalid_envelope,
            schema=envelope_schema,
            format_checker=jsonschema.FormatChecker(),
        )
    assert "is not one of" in exc_info.value.message


@pytest.mark.parametrize(
    "missing_field",
    [
        "message_id",
        "message_type",
        "schema_version",
        "run_id",
        "producer",
        "produced_at",
        "correlation_id",
        "causation_id",
        "payload",
    ],
)
def test_all_envelope_required_fields_strictly_enforced(envelope_schema, missing_field):
    """Verify that removing ANY required field from the envelope fails validation."""
    with open(FIXTURES_DIR / "valid" / "envelope_valid.json", "r", encoding="utf-8") as f:
        envelope = json.load(f)

    del envelope[missing_field]
    with pytest.raises(ValidationError) as exc_info:
        jsonschema.validate(instance=envelope, schema=envelope_schema)
    assert missing_field in exc_info.value.message
