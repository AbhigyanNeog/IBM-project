"""Reusable Mock Publisher for Module 6 contract and integration testing.

Generates and publishes schema-valid synthetic messages for all 9 frozen message
types across the NATS JetStream integration bus.
"""

import argparse
import asyncio
import logging
from typing import Any, Optional, Union

from module6.builder import build_envelope
from module6.mock_data import generate_synthetic_payload
from module6.mock_subscriber import MockSubscriber
from module6.nats_bus import DEFAULT_NATS_URL, NatsBus
from module6.registry import (
    MessageType,
    get_producer,
    get_topic,
    list_message_types,
)
from module6.validator import validate_message

logger = logging.getLogger(__name__)

# Logical pipeline progression order of the 9 frozen message types
PIPELINE_MESSAGE_ORDER = [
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


class MockPublisher:
    """Publishes synthetic contract-valid messages behaving like Modules 1-5."""

    def __init__(
        self,
        bus: Optional[NatsBus] = None,
        run_id: str = "mock-run-001",
    ):
        self.bus = bus
        self.run_id = run_id
        self._published_messages: list[dict[str, Any]] = []
        self._published_message_ids: list[str] = []
        self._published_subjects: set[str] = set()

    @property
    def published_count(self) -> int:
        return len(self._published_messages)

    @property
    def published_messages(self) -> list[dict[str, Any]]:
        return list(self._published_messages)

    @property
    def published_message_ids(self) -> list[str]:
        return list(self._published_message_ids)

    @property
    def published_subjects(self) -> set[str]:
        return set(self._published_subjects)

    def reset_metrics(self) -> None:
        """Reset publication counters and in-memory message history."""
        self._published_messages.clear()
        self._published_message_ids.clear()
        self._published_subjects.clear()

    def _validate_producer_identity(
        self,
        message_type: str | MessageType,
        producer: str,
        allow_unauthorized: bool = False,
    ) -> None:
        """Enforce that mock publisher uses the authorized producer identity for the message type."""
        if allow_unauthorized:
            return

        expected_producer = get_producer(message_type)

        # ServiceHealth can be emitted by any module
        if str(message_type) == "ServiceHealth" or message_type == MessageType.SERVICE_HEALTH:
            return

        if producer.lower() != expected_producer.lower():
            raise ValueError(
                f"Unauthorized producer '{producer}' for message type '{message_type}'. "
                f"Contract-authorized producer is '{expected_producer}'."
            )

    def create_message(
        self,
        message_type: str | MessageType,
        payload_overrides: Optional[dict[str, Any]] = None,
        producer: Optional[str] = None,
        seq: int = 1,
        run_id: Optional[str] = None,
        correlation_id: Optional[str] = None,
        causation_id: Optional[str] = None,
        allow_unauthorized_producer: bool = False,
        validate: bool = True,
    ) -> dict[str, Any]:
        """Construct a contract-valid synthetic message envelope.

        Args:
            message_type: Target frozen message type.
            payload_overrides: Optional fields to override in synthetic payload.
            producer: Producer identity (defaults to authorized producer from registry).
            seq: Sequence counter for deterministic ID generation.
            run_id: Run identifier (defaults to self.run_id).
            correlation_id: Tracing correlation ID.
            causation_id: Parent causation ID.
            allow_unauthorized_producer: Allow mismatched producer for negative testing.
            validate: Whether to run contract validation on construction.
        """
        active_run_id = run_id or self.run_id
        effective_producer = producer or get_producer(message_type)

        self._validate_producer_identity(
            message_type=message_type,
            producer=effective_producer,
            allow_unauthorized=allow_unauthorized_producer,
        )

        # 1. Generate compliant synthetic tabletop payload
        payload = generate_synthetic_payload(message_type=message_type, seq=seq, run_id=active_run_id)
        if payload_overrides:
            payload.update(payload_overrides)

        # 2. Build common envelope
        msg = build_envelope(
            message_type=message_type,
            payload=payload,
            producer=effective_producer,
            run_id=active_run_id,
            correlation_id=correlation_id,
            causation_id=causation_id,
            validate=validate,
        )
        return msg

    def create_invalid_message(
        self,
        message_type: str | MessageType,
        fault_type: str = "missing_field",
        fault_field: Optional[str] = None,
        invalid_value: Any = None,
        seq: int = 1,
    ) -> dict[str, Any]:
        """Generate an intentionally invalid message strictly for negative testing.

        Args:
            fault_type: Type of corruption ('missing_field', 'invalid_confidence',
                        'unauthorized_producer', 'unsupported_version').
            fault_field: Field to remove or corrupt.
            invalid_value: Corrupted value to inject.
            seq: Sequence number.
        """
        if fault_type == "unauthorized_producer":
            return self.create_message(
                message_type=message_type,
                producer="UnauthorizedRogueModule",
                seq=seq,
                allow_unauthorized_producer=True,
                validate=False,
            )

        msg = self.create_message(
            message_type=message_type,
            seq=seq,
            validate=False,
        )

        if fault_type == "missing_field":
            target = fault_field or "checksum"
            if target in msg["payload"]:
                del msg["payload"][target]
            elif target in msg:
                del msg[target]

        elif fault_type == "invalid_confidence":
            msg["payload"]["confidence"] = invalid_value if invalid_value is not None else 1.99

        elif fault_type == "unsupported_version":
            msg["schema_version"] = "99.9.9"

        return msg

    async def publish(
        self,
        message_or_type: Union[str, MessageType, dict[str, Any]],
        payload_overrides: Optional[dict[str, Any]] = None,
        producer: Optional[str] = None,
        seq: int = 1,
        run_id: Optional[str] = None,
        allow_unauthorized_producer: bool = False,
        validate: bool = True,
        timeout: float = 5.0,
    ) -> tuple[dict[str, Any], Any]:
        """Publish a synthetic message over NATS JetStream.

        Args:
            message_or_type: Either an existing message dict or a MessageType to generate.
            payload_overrides: Optional fields to override in payload if generating.
            producer: Producer identity override.
            seq: Sequence index.
            run_id: Execution run ID.
            allow_unauthorized_producer: Allow mismatched producer for negative testing.
            validate: Validate against contract before sending.
            timeout: Publish ack timeout.

        Returns:
            Tuple of (message_dict, pub_ack).
        """
        if self.bus is None or not self.bus.is_connected:
            raise ConnectionError("MockPublisher requires a connected NatsBus instance.")

        if isinstance(message_or_type, dict):
            message = message_or_type
            if not allow_unauthorized_producer:
                self._validate_producer_identity(
                    message_type=message.get("message_type", ""),
                    producer=message.get("producer", ""),
                    allow_unauthorized=False,
                )
        else:
            message = self.create_message(
                message_type=message_or_type,
                payload_overrides=payload_overrides,
                producer=producer,
                seq=seq,
                run_id=run_id,
                allow_unauthorized_producer=allow_unauthorized_producer,
                validate=validate,
            )

        # Publish via NatsBus
        target_subject = get_topic(message["message_type"])
        ack = await self.bus.publish(message, validate=validate, timeout=timeout)

        # Track publication metrics
        self._published_messages.append(message)
        self._published_message_ids.append(message["message_id"])
        self._published_subjects.add(target_subject)

        logger.debug("MockPublisher published %s to %s", message["message_id"], target_subject)
        return message, ack

    async def publish_all_types(
        self,
        run_id: Optional[str] = None,
    ) -> list[tuple[dict[str, Any], Any]]:
        """Publish one synthetic message of each of the 9 frozen types in logical progression."""
        results = []
        for idx, msg_type in enumerate(PIPELINE_MESSAGE_ORDER, start=1):
            res = await self.publish(
                message_or_type=msg_type,
                seq=idx,
                run_id=run_id,
            )
            results.append(res)
        return results


async def run_demo(server: str = DEFAULT_NATS_URL, message_type: str = "SourceFrame") -> int:
    """CLI demonstration of mock publisher and mock subscriber."""
    print("=" * 65)
    print("MODULE 6 SYNTHETIC MOCK PUBLISHER / SUBSCRIBER DEMONSTRATION")
    print("=" * 65)

    bus = NatsBus(servers=server)
    try:
        await bus.connect()
        print(f"[1] Connected to NATS JetStream at {server}")
    except Exception as e:
        print(f"[!] Could not connect to NATS server: {e}")
        return 1

    await bus.ensure_stream(storage="memory")

    # Set up mock subscriber
    subscriber = MockSubscriber(bus)
    target_subject = get_topic(message_type)
    await subscriber.subscribe(subject=target_subject, validate_received=True)
    print(f"[2] MockSubscriber listening on frozen subject: '{target_subject}'")

    # Set up mock publisher
    publisher = MockPublisher(bus=bus, run_id="demo-run-001")
    print(f"[3] MockPublisher generating synthetic '{message_type}' (Tabletop Scenario)...")

    # Publish message
    message, ack = await publisher.publish(message_type, seq=1)
    print(f"    Published Message ID: {message['message_id']}")
    print(f"    Producer            : {message['producer']}")
    print(f"    Target Subject      : {target_subject}")
    print(f"    JetStream Seq       : {ack.seq}")

    # Wait for subscriber
    print("\n[4] Awaiting receipt by MockSubscriber...")
    received = await subscriber.wait_for_messages(count=1, timeout=3.0)
    rx_msg = received[0]

    # Validate
    is_valid, errors = validate_message(rx_msg)
    assert is_valid, f"Validation failed: {errors}"

    print(f"[5] MockSubscriber successfully received and verified message:")
    print(f"    Received Message ID : {rx_msg['message_id']}")
    print(f"    Contract Validation : PASSED (0 errors)")
    print(f"    Published count     : {publisher.published_count}")
    print(f"    Received count      : {subscriber.received_count}")
    print("=" * 65)
    print("MOCK DEMONSTRATION: SUCCESSFUL")
    print("=" * 65)

    await subscriber.unsubscribe()
    await bus.close()
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Module 6 Mock Publisher CLI Demonstration")
    parser.add_argument("--server", default=DEFAULT_NATS_URL, help="NATS server URL")
    parser.add_argument(
        "--type",
        "-t",
        default="SourceFrame",
        choices=list_message_types(),
        help="Message type to publish (default: SourceFrame)",
    )
    args = parser.parse_args()
    asyncio.run(run_demo(server=args.server, message_type=args.type))


if __name__ == "__main__":
    main()
