"""Unit tests for NATS JetStream configuration, frozen subjects, and Docker Compose."""

from pathlib import Path
import pytest

from module6 import (
    ContractValidationError,
    DEFAULT_STREAM_NAME,
    FROZEN_STREAM_SUBJECTS,
    MessageType,
    NatsBus,
    get_subject_for_type,
)

COMPOSE_FILE = Path(__file__).resolve().parent.parent / "docker-compose.yml"

EXPECTED_FROZEN_SUBJECTS = [
    "hev.v1.source.frame",
    "hev.v1.source.health",
    "hev.v1.unit.event",
    "hev.v1.domain.alert",
    "hev.v1.recommendation",
    "hev.v1.approval.decision",
    "hev.v1.decision.status",
    "hev.v1.state.update",
    "hev.v1.service.health",
]


def test_frozen_subjects_integrity():
    """Verify stream subjects contain exactly the 9 frozen v1 subjects in correct format."""
    assert len(FROZEN_STREAM_SUBJECTS) == 9
    assert sorted(FROZEN_STREAM_SUBJECTS) == sorted(EXPECTED_FROZEN_SUBJECTS)


@pytest.mark.parametrize("msg_type, expected_subject", [
    (MessageType.SOURCE_FRAME, "hev.v1.source.frame"),
    (MessageType.SOURCE_HEALTH, "hev.v1.source.health"),
    (MessageType.UNIT_EVENT, "hev.v1.unit.event"),
    (MessageType.DOMAIN_ALERT, "hev.v1.domain.alert"),
    (MessageType.RECOMMENDATION, "hev.v1.recommendation"),
    (MessageType.APPROVAL_DECISION, "hev.v1.approval.decision"),
    (MessageType.DECISION_STATUS, "hev.v1.decision.status"),
    (MessageType.STATE_UPDATE, "hev.v1.state.update"),
    (MessageType.SERVICE_HEALTH, "hev.v1.service.health"),
])
def test_each_message_type_resolves_to_exact_frozen_subject(msg_type, expected_subject):
    assert get_subject_for_type(msg_type) == expected_subject


def test_docker_compose_configuration():
    """Verify docker-compose.yml exists, pins NATS image, enables JetStream, and has healthcheck."""
    assert COMPOSE_FILE.exists(), "docker-compose.yml must exist at repository root"

    content = COMPOSE_FILE.read_text(encoding="utf-8")

    assert "image: nats:2.10." in content, "docker-compose.yml must pin NATS to a 2.10.x release"
    assert "latest" not in content, "docker-compose.yml must not use an unpinned 'latest' tag"
    assert '"-js"' in content or "'-js'" in content or "-js" in content, "JetStream (-js) must be enabled"
    assert "4222:4222" in content, "Client port 4222 must be mapped"
    assert "8222:8222" in content, "Monitoring port 8222 must be mapped"
    assert "healthcheck:" in content, "NATS service must define a healthcheck"
    assert "healthz" in content, "Healthcheck should query /healthz endpoint"
    assert "nats_data:" in content, "Persistent volume nats_data must be defined"


def test_nats_bus_bounded_reconnect_defaults():
    """Verify NatsBus enforces bounded reconnection limits to prevent infinite retries."""
    bus = NatsBus(servers="nats://127.0.0.1:4222")
    assert bus.max_reconnect_attempts == 5
    assert bus.reconnect_time_wait == 1.0
    assert bus.connect_timeout == 5.0
    assert not bus.is_connected


@pytest.mark.asyncio
async def test_publish_rejects_invalid_message_before_network():
    """Verify NatsBus rejects invalid messages with ContractValidationError before publishing."""
    bus = NatsBus(servers="nats://127.0.0.1:4222")
    corrupt_message = {
        "message_type": "SourceHealth",
        "payload": {},  # missing all envelope and payload fields
    }

    with pytest.raises(ContractValidationError):
        await bus.publish(corrupt_message, validate=True)
