"""Authoritative Topic Registry and Schema Contract Interface for Module 6.

Derived dynamically from schemas/registry.json. Provides a single source of truth
for discovering frozen v1 message types, NATS subjects, schema locations,
and producer/consumer metadata.
"""

from dataclasses import dataclass
from enum import StrEnum
import json
from pathlib import Path
from typing import Any, Optional, Sequence

# Canonical paths
SCHEMA_DIR = Path(__file__).resolve().parent.parent.parent / "schemas"
REGISTRY_METADATA_FILE = SCHEMA_DIR / "registry.json"
ENVELOPE_SCHEMA_FILE = "v1/envelope.json"

SUPPORTED_SCHEMA_VERSIONS: frozenset[str] = frozenset({"1.0.0", "v1"})


class MessageType(StrEnum):
    """The nine frozen Version 1 message types."""

    SOURCE_FRAME = "SourceFrame"
    SOURCE_HEALTH = "SourceHealth"
    UNIT_EVENT = "UnitEvent"
    DOMAIN_ALERT = "DomainAlert"
    RECOMMENDATION = "Recommendation"
    APPROVAL_DECISION = "ApprovalDecision"
    DECISION_STATUS = "DecisionStatus"
    STATE_UPDATE = "StateUpdate"
    SERVICE_HEALTH = "ServiceHealth"


@dataclass(frozen=True)
class MessageDefinition:
    """Immutable metadata definition for a frozen message contract."""

    message_type: str
    subject: str
    schema_version: str
    schema_file: str
    schema_path: Path
    producer: str
    consumers: tuple[str, ...]

    def to_dict(self) -> dict[str, Any]:
        return {
            "message_type": self.message_type,
            "subject": self.subject,
            "schema_version": self.schema_version,
            "schema_file": self.schema_file,
            "schema_path": str(self.schema_path),
            "producer": self.producer,
            "consumers": list(self.consumers),
        }


class TopicRegistry:
    """Authoritative registry derived from schemas/registry.json."""

    def __init__(self, metadata_path: Path = REGISTRY_METADATA_FILE):
        self._metadata_path = metadata_path
        self._version: str = "v1"
        self._definitions: dict[str, MessageDefinition] = {}
        self._subject_to_type: dict[str, str] = {}
        self._load()

    def _load(self) -> None:
        if not self._metadata_path.exists():
            raise FileNotFoundError(f"Registry metadata file not found at: {self._metadata_path}")

        with open(self._metadata_path, "r", encoding="utf-8") as f:
            data = json.load(f)

        self._version = data.get("version", "v1")
        messages = data.get("messages", {})

        for msg_type_name, meta in messages.items():
            schema_file = meta["schema_file"]
            schema_abs_path = SCHEMA_DIR / schema_file
            subject = meta["subject"]
            producer = meta["producer"]
            consumers = tuple(meta["consumers"])

            defn = MessageDefinition(
                message_type=msg_type_name,
                subject=subject,
                schema_version=self._version,
                schema_file=schema_file,
                schema_path=schema_abs_path,
                producer=producer,
                consumers=consumers,
            )
            self._definitions[msg_type_name] = defn
            self._subject_to_type[subject] = msg_type_name

    def get_message_definition(self, message_type: str | MessageType) -> MessageDefinition:
        """Get the full message contract definition for a given message type."""
        key = message_type.value if isinstance(message_type, MessageType) else str(message_type)
        if key not in self._definitions:
            available = sorted(list(self._definitions.keys()))
            raise KeyError(f"Unknown message type '{key}'. Authorized frozen types: {available}")
        return self._definitions[key]

    def get_topic(self, message_type: str | MessageType) -> str:
        """Return the frozen NATS subject for a message type."""
        return self.get_message_definition(message_type).subject

    def get_subject(self, message_type: str | MessageType) -> str:
        """Alias for get_topic."""
        return self.get_topic(message_type)

    def get_schema_path(self, message_type: str | MessageType) -> Path:
        """Return the absolute path to the payload JSON Schema for a message type."""
        return self.get_message_definition(message_type).schema_path

    def get_producer(self, message_type: str | MessageType) -> str:
        """Return the authorized producing module for a message type."""
        return self.get_message_definition(message_type).producer

    def get_consumers(self, message_type: str | MessageType) -> list[str]:
        """Return the authorized consuming modules for a message type."""
        return list(self.get_message_definition(message_type).consumers)

    def get_message_type_for_subject(self, subject: str) -> str:
        """Reverse-resolve a frozen NATS subject to its message type."""
        if subject not in self._subject_to_type:
            available = sorted(list(self._subject_to_type.keys()))
            raise KeyError(f"Unknown NATS subject '{subject}'. Authorized frozen subjects: {available}")
        return self._subject_to_type[subject]

    def is_valid_subject(self, subject: str) -> bool:
        """Check if a NATS subject is an authorized frozen v1 subject."""
        return subject in self._subject_to_type

    def is_valid_message_type(self, message_type: str | MessageType) -> bool:
        """Check if a message type is an authorized frozen v1 type."""
        key = message_type.value if isinstance(message_type, MessageType) else str(message_type)
        return key in self._definitions

    def list_message_types(self) -> list[str]:
        """Return deterministic sorted list of all authorized frozen message types."""
        return sorted(list(self._definitions.keys()))

    def list_topics(self) -> list[str]:
        """Return deterministic sorted list of all authorized frozen NATS subjects."""
        return sorted(list(self._subject_to_type.keys()))


# Default singleton instance derived from schemas/registry.json
_GLOBAL_REGISTRY = TopicRegistry()


# --- Top-Level Public API Functions ---

def get_message_definition(message_type: str | MessageType) -> MessageDefinition:
    return _GLOBAL_REGISTRY.get_message_definition(message_type)


def get_topic(message_type: str | MessageType) -> str:
    return _GLOBAL_REGISTRY.get_topic(message_type)


def get_subject(message_type: str | MessageType) -> str:
    return _GLOBAL_REGISTRY.get_subject(message_type)


def get_schema_path(message_type: str | MessageType) -> Path:
    return _GLOBAL_REGISTRY.get_schema_path(message_type)


def get_producer(message_type: str | MessageType) -> str:
    return _GLOBAL_REGISTRY.get_producer(message_type)


def get_consumers(message_type: str | MessageType) -> list[str]:
    return _GLOBAL_REGISTRY.get_consumers(message_type)


def get_message_type_for_subject(subject: str) -> str:
    return _GLOBAL_REGISTRY.get_message_type_for_subject(subject)


def is_valid_subject(subject: str) -> bool:
    return _GLOBAL_REGISTRY.is_valid_subject(subject)


def is_valid_message_type(message_type: str | MessageType) -> bool:
    return _GLOBAL_REGISTRY.is_valid_message_type(message_type)


def list_message_types() -> list[str]:
    return _GLOBAL_REGISTRY.list_message_types()


def list_topics() -> list[str]:
    return _GLOBAL_REGISTRY.list_topics()


# --- Backward Compatibility Mappings & Functions ---

def load_json(path: Path) -> dict[str, Any]:
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)


def get_envelope_schema() -> dict[str, Any]:
    """Load the frozen v1 Common Message Envelope JSON Schema."""
    return load_json(SCHEMA_DIR / ENVELOPE_SCHEMA_FILE)


def get_payload_schema(message_type: MessageType | str) -> dict[str, Any]:
    """Load the payload JSON Schema for a specific frozen message type."""
    schema_path = get_schema_path(message_type)
    return load_json(schema_path)


def get_subject_for_type(message_type: MessageType | str) -> str:
    """Return the frozen NATS subject for a given message type."""
    return get_topic(message_type)


def get_type_for_subject(subject: str) -> MessageType:
    """Return the message type associated with a frozen NATS subject."""
    return MessageType(get_message_type_for_subject(subject))


def is_supported_version(version: str) -> bool:
    return version in SUPPORTED_SCHEMA_VERSIONS


# Dynamic dictionaries exposing frozen mappings for callers expecting dict interfaces
FROZEN_SUBJECTS: dict[MessageType, str] = {
    MessageType(msg): get_topic(msg) for msg in list_message_types()
}

SUBJECT_TO_MESSAGE_TYPE: dict[str, MessageType] = {
    subj: MessageType(msg) for subj, msg in _GLOBAL_REGISTRY._subject_to_type.items()
}

SCHEMA_FILES: dict[MessageType, str] = {
    MessageType(msg): str(_GLOBAL_REGISTRY.get_message_definition(msg).schema_file)
    for msg in list_message_types()
}
