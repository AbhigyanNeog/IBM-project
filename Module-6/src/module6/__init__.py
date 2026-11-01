"""Module 6 - Integration Bus, Deployment and Assurance.

Core infrastructure and contract validation package for the hierarchical AI research prototype.
"""

from module6.builder import build_envelope
from module6.errors import ContractValidationError, ValidationErrorDetail, ValidationLocation
from module6.capture import MessageCapture
from module6.dataset_adapter import (
    DatasetAdapter,
    JsonlDatasetAdapter,
    VisDroneDatasetAdapter,
    create_dataset_adapter,
)
from module6.mot17_adapter import MOT17DatasetAdapter, Mot17DatasetAdapter
from module6.dataset_checksum import (
    calculate_asset_metadata,
    calculate_dataset_checksums,
    calculate_file_metadata,
    calculate_sha256,
    verify_file_checksum,
    verify_zip_archive_integrity,
)
from module6.dataset_manifest import (
    DatasetManifest,
    bind_dataset_provenance,
    generate_dataset_manifest_entry,
    validate_manifest_structure,
)
from module6.health import HealthReporter, HealthState, normalize_health_state
from module6.health_aggregator import HealthAggregator, ServiceHealthRecord
from module6.mock_data import generate_synthetic_payload
from module6.mock_publisher import MockPublisher
from module6.mock_subscriber import MockSubscriber
from module6.nats_bus import (
    DEFAULT_NATS_URL,
    DEFAULT_STREAM_NAME,
    FROZEN_STREAM_SUBJECTS,
    NatsBus,
)
from module6.replay import MessageReplayer, ReplayStats, replay_jsonl
from module6.registry import (
    FROZEN_SUBJECTS,
    MessageDefinition,
    MessageType,
    SUPPORTED_SCHEMA_VERSIONS,
    TopicRegistry,
    get_consumers,
    get_envelope_schema,
    get_message_definition,
    get_message_type_for_subject,
    get_payload_schema,
    get_producer,
    get_schema_path,
    get_subject,
    get_subject_for_type,
    get_topic,
    get_type_for_subject,
    is_supported_version,
    is_valid_message_type,
    is_valid_subject,
    list_message_types,
    list_topics,
)
from module6.serializer import (
    deserialize_jsonl,
    read_jsonl,
    serialize_jsonl,
    write_jsonl,
)
from module6.validator import (
    validate_envelope,
    validate_message,
    validate_payload,
)

__version__ = "0.1.0"

__all__ = [
    # Dataset Foundation (Air-Gapped Ingestion)
    "calculate_sha256",
    "calculate_file_metadata",
    "calculate_dataset_checksums",
    "calculate_asset_metadata",
    "verify_file_checksum",
    "verify_zip_archive_integrity",
    "DatasetManifest",
    "validate_manifest_structure",
    "generate_dataset_manifest_entry",
    "bind_dataset_provenance",
    "DatasetAdapter",
    "JsonlDatasetAdapter",
    "VisDroneDatasetAdapter",
    "Mot17DatasetAdapter",
    "MOT17DatasetAdapter",
    "create_dataset_adapter",
    # Health & Aggregator
    "HealthReporter",
    "HealthState",
    "HealthAggregator",
    "ServiceHealthRecord",
    "normalize_health_state",
    # Capture & Replay
    "MessageCapture",
    "MessageReplayer",
    "ReplayStats",
    "replay_jsonl",
    # Mock Components
    "MockPublisher",
    "MockSubscriber",
    "generate_synthetic_payload",
    # Topic Registry API
    "TopicRegistry",
    "MessageDefinition",
    "MessageType",
    "get_topic",
    "get_subject",
    "get_schema_path",
    "get_producer",
    "get_consumers",
    "get_message_definition",
    "list_message_types",
    "list_topics",
    "get_message_type_for_subject",
    "is_valid_subject",
    "is_valid_message_type",
    "FROZEN_SUBJECTS",
    "SUPPORTED_SCHEMA_VERSIONS",
    "get_envelope_schema",
    "get_payload_schema",
    "get_subject_for_type",
    "get_type_for_subject",
    "is_supported_version",
    # NATS Bus
    "NatsBus",
    "DEFAULT_NATS_URL",
    "DEFAULT_STREAM_NAME",
    "FROZEN_STREAM_SUBJECTS",
    # Builders & Validators
    "build_envelope",
    "validate_message",
    "validate_payload",
    "validate_envelope",
    # JSONL Serialization
    "serialize_jsonl",
    "deserialize_jsonl",
    "write_jsonl",
    "read_jsonl",
    # Errors
    "ContractValidationError",
    "ValidationErrorDetail",
    "ValidationLocation",
]
