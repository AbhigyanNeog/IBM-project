"""Tests for the Authoritative Module 6 Topic Registry and Contract Integrity."""

import json
from pathlib import Path
import pytest

from module6 import (
    FROZEN_STREAM_SUBJECTS,
    MessageDefinition,
    MessageType,
    NatsBus,
    TopicRegistry,
    get_consumers,
    get_message_definition,
    get_message_type_for_subject,
    get_producer,
    get_schema_path,
    get_subject,
    get_topic,
    is_valid_message_type,
    is_valid_subject,
    list_message_types,
    list_topics,
)

REGISTRY_JSON_PATH = Path(__file__).resolve().parent.parent / "schemas" / "registry.json"

EXPECTED_MAPPINGS = {
    "SourceFrame": {
        "subject": "hev.v1.source.frame",
        "producer": "Module 1",
        "consumers": ["Module 2", "Module 6"],
        "schema_file": "v1/source_frame.json",
    },
    "SourceHealth": {
        "subject": "hev.v1.source.health",
        "producer": "Module 1",
        "consumers": ["Module 3", "Module 5", "Module 6"],
        "schema_file": "v1/source_health.json",
    },
    "UnitEvent": {
        "subject": "hev.v1.unit.event",
        "producer": "Module 2",
        "consumers": ["Module 3", "Module 5", "Module 6"],
        "schema_file": "v1/unit_event.json",
    },
    "DomainAlert": {
        "subject": "hev.v1.domain.alert",
        "producer": "Module 3",
        "consumers": ["Module 4", "Module 5", "Module 6"],
        "schema_file": "v1/domain_alert.json",
    },
    "Recommendation": {
        "subject": "hev.v1.recommendation",
        "producer": "Module 4",
        "consumers": ["Module 5", "Module 6"],
        "schema_file": "v1/recommendation.json",
    },
    "ApprovalDecision": {
        "subject": "hev.v1.approval.decision",
        "producer": "Module 5",
        "consumers": ["Module 4", "Module 6"],
        "schema_file": "v1/approval_decision.json",
    },
    "DecisionStatus": {
        "subject": "hev.v1.decision.status",
        "producer": "Module 4",
        "consumers": ["Module 5", "Module 6"],
        "schema_file": "v1/decision_status.json",
    },
    "StateUpdate": {
        "subject": "hev.v1.state.update",
        "producer": "Module 5 projector",
        "consumers": ["Operator API", "God's Eye View clients"],
        "schema_file": "v1/state_update.json",
    },
    "ServiceHealth": {
        "subject": "hev.v1.service.health",
        "producer": "every module",
        "consumers": ["Module 6 health aggregator", "Module 5 status view"],
        "schema_file": "v1/service_health.json",
    },
}


def test_exactly_nine_frozen_message_types_registered():
    """Verify that exactly the 9 frozen v1 message types are registered."""
    msg_types = list_message_types()
    assert len(msg_types) == 9
    assert sorted(msg_types) == sorted(list(EXPECTED_MAPPINGS.keys()))


@pytest.mark.parametrize("msg_type, expected", EXPECTED_MAPPINGS.items())
def test_message_type_resolves_to_correct_subject(msg_type, expected):
    """Verify each message type resolves to its exact frozen NATS subject."""
    assert get_topic(msg_type) == expected["subject"]
    assert get_subject(msg_type) == expected["subject"]
    assert is_valid_message_type(msg_type) is True


@pytest.mark.parametrize("msg_type, expected", EXPECTED_MAPPINGS.items())
def test_subject_resolves_back_to_correct_message_type(msg_type, expected):
    """Verify each frozen NATS subject reverse-resolves to its message type."""
    subject = expected["subject"]
    assert get_message_type_for_subject(subject) == msg_type
    assert is_valid_subject(subject) is True


@pytest.mark.parametrize("msg_type, expected", EXPECTED_MAPPINGS.items())
def test_producer_and_consumer_metadata_correct(msg_type, expected):
    """Verify producer and consumers metadata match frozen contract."""
    assert get_producer(msg_type) == expected["producer"]
    assert get_consumers(msg_type) == expected["consumers"]


@pytest.mark.parametrize("msg_type, expected", EXPECTED_MAPPINGS.items())
def test_schema_path_metadata_correct_and_exists(msg_type, expected):
    """Verify schema path resolves to an existing file on disk."""
    schema_path = get_schema_path(msg_type)
    assert schema_path.exists(), f"Schema file not found: {schema_path}"
    assert schema_path.name == Path(expected["schema_file"]).name


def test_unknown_message_type_fails_clearly():
    """Verify querying an unknown message type raises a clear KeyError."""
    with pytest.raises(KeyError) as exc_info:
        get_topic("NonExistentEvent")
    assert "Unknown message type 'NonExistentEvent'" in str(exc_info.value)
    assert is_valid_message_type("NonExistentEvent") is False


def test_unknown_subject_fails_clearly():
    """Verify querying an unknown NATS subject raises a clear KeyError."""
    with pytest.raises(KeyError) as exc_info:
        get_message_type_for_subject("hev.v1.bogus.subject")
    assert "Unknown NATS subject 'hev.v1.bogus.subject'" in str(exc_info.value)
    assert is_valid_subject("hev.v1.bogus.subject") is False


def test_no_duplicate_subjects_or_types():
    """Verify that there are no duplicate subjects or duplicate types."""
    topics = list_topics()
    assert len(topics) == 9
    assert len(set(topics)) == 9

    types = list_message_types()
    assert len(types) == 9
    assert len(set(types)) == 9


def test_registry_output_is_deterministic():
    """Verify list_message_types and list_topics always return identical sorted orders."""
    assert list_message_types() == sorted(list_message_types())
    assert list_topics() == sorted(list_topics())


def test_get_message_definition_returns_dataclass():
    """Verify get_message_definition returns a complete immutable MessageDefinition."""
    defn = get_message_definition("SourceFrame")
    assert isinstance(defn, MessageDefinition)
    assert defn.message_type == "SourceFrame"
    assert defn.subject == "hev.v1.source.frame"
    assert defn.producer == "Module 1"
    assert "Module 2" in defn.consumers
    assert "Module 6" in defn.consumers
    assert defn.schema_path.exists()

    d = defn.to_dict()
    assert d["message_type"] == "SourceFrame"
    assert d["subject"] == "hev.v1.source.frame"


def test_nats_bus_uses_registry_topics():
    """Verify NatsBus uses the authoritative list_topics() from TopicRegistry."""
    assert FROZEN_STREAM_SUBJECTS == list_topics()
    assert len(FROZEN_STREAM_SUBJECTS) == 9


# --- 9. Contract Integrity Drift Detection Test ---

def test_contract_integrity_against_registry_json():
    """Verify Python TopicRegistry is in 100% lockstep with schemas/registry.json.

    Detects any accidental drift:
    - Missing message types
    - Extra message types
    - Subject discrepancies
    - Producer discrepancies
    - Consumer discrepancies
    - Schema path discrepancies
    """
    with open(REGISTRY_JSON_PATH, "r", encoding="utf-8") as f:
        json_catalog = json.load(f)

    json_messages = json_catalog.get("messages", {})
    registered_types = list_message_types()

    # 1. Exact message type set match
    assert set(registered_types) == set(json_messages.keys()), (
        f"Drift detected in message types! Registry has {registered_types}, JSON has {list(json_messages.keys())}"
    )

    # 2. Field-by-field integrity check
    for msg_type, json_meta in json_messages.items():
        defn = get_message_definition(msg_type)
        assert defn.subject == json_meta["subject"], (
            f"Subject drift in {msg_type}: {defn.subject} != {json_meta['subject']}"
        )
        assert defn.producer == json_meta["producer"], (
            f"Producer drift in {msg_type}: {defn.producer} != {json_meta['producer']}"
        )
        assert list(defn.consumers) == json_meta["consumers"], (
            f"Consumer drift in {msg_type}: {list(defn.consumers)} != {json_meta['consumers']}"
        )
        assert defn.schema_file == json_meta["schema_file"], (
            f"Schema file drift in {msg_type}: {defn.schema_file} != {json_meta['schema_file']}"
        )
