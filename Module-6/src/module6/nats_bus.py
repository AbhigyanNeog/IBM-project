"""Module 6 NATS JetStream Integration Bus Wrapper.

Provides standardized, contract-validated JetStream publishing, subscription,
durable consumer recovery, and bounded reconnection logic for the 9 frozen v1 subjects.
"""

import asyncio
import json
import logging
import os
from typing import Any, Awaitable, Callable, Optional, Union
import nats
from nats.aio.client import Client as NATSClient
from nats.aio.msg import Msg
from nats.js.api import ConsumerConfig, DeliverPolicy, RetentionPolicy, StorageType, StreamConfig
from nats.js.client import JetStreamContext

from module6.errors import ContractValidationError
from module6.registry import (
    MessageType,
    get_topic,
    is_valid_subject,
    list_topics,
)
from module6.validator import validate_message

logger = logging.getLogger(__name__)

DEFAULT_NATS_URL = os.environ.get("MODULE6_NATS_URL", os.environ.get("NATS_URL", "nats://127.0.0.1:4222"))
DEFAULT_STREAM_NAME = "HEV_EVENTS"

# The 9 frozen v1 subjects derived directly from the authoritative topic registry
FROZEN_STREAM_SUBJECTS: list[str] = list_topics()


class NatsBus:
    """NATS JetStream client wrapper enforcing Module 6 contract validation and resilience."""

    def __init__(
        self,
        servers: Union[str, list[str]] = DEFAULT_NATS_URL,
        name: str = "module6-bus",
        max_reconnect_attempts: int = 5,
        reconnect_time_wait: float = 1.0,
        connect_timeout: float = 5.0,
    ):
        self.servers = [servers] if isinstance(servers, str) else list(servers)
        self.name = name
        self.max_reconnect_attempts = max_reconnect_attempts
        self.reconnect_time_wait = reconnect_time_wait
        self.connect_timeout = connect_timeout

        self._nc: Optional[NATSClient] = None
        self._js: Optional[JetStreamContext] = None

    @property
    def is_connected(self) -> bool:
        """Check if client is currently connected to NATS."""
        return self._nc is not None and self._nc.is_connected

    @property
    def nc(self) -> NATSClient:
        """Return the underlying NATS client or raise if not connected."""
        if self._nc is None or not self._nc.is_connected:
            raise ConnectionError("NatsBus is not connected to NATS.")
        return self._nc

    @property
    def js(self) -> JetStreamContext:
        """Return the underlying JetStream context or raise if not connected."""
        if self._js is None:
            raise ConnectionError("JetStream context is not initialized.")
        return self._js

    async def connect(self) -> None:
        """Connect to NATS server with bounded reconnect behavior."""
        if self.is_connected:
            return

        self._nc = await nats.connect(
            servers=self.servers,
            name=self.name,
            max_reconnect_attempts=self.max_reconnect_attempts,
            reconnect_time_wait=self.reconnect_time_wait,
            connect_timeout=self.connect_timeout,
        )
        self._js = self._nc.jetstream()
        logger.info("Connected to NATS at %s (JetStream enabled)", self.servers)

    async def close(self) -> None:
        """Gracefully drain and close the NATS connection."""
        if self._nc is not None:
            try:
                await self._nc.drain()
            except Exception:
                pass
            finally:
                await self._nc.close()
                self._nc = None
                self._js = None
                logger.info("NATS connection closed cleanly.")

    async def ensure_stream(
        self,
        stream_name: str = DEFAULT_STREAM_NAME,
        subjects: Optional[list[str]] = None,
        storage: str = "file",
        retention: str = "limits",
    ) -> Any:
        """Ensure that the Module 6 JetStream stream exists with the frozen subjects.

        Args:
            stream_name: Name of the JetStream stream (default 'HEV_EVENTS').
            subjects: List of subjects to bind. Defaults to the 9 frozen v1 subjects.
            storage: Storage type ('file' or 'memory').
            retention: Stream retention policy ('limits', 'interest', 'workqueue').

        Returns:
            StreamInfo object from NATS.
        """
        subjects_to_bind = subjects or FROZEN_STREAM_SUBJECTS

        # Validate that subjects belong only to frozen v1 subjects
        for subj in subjects_to_bind:
            if not is_valid_subject(subj):
                raise ValueError(f"Refusing to bind non-frozen subject '{subj}' to stream.")

        storage_type = StorageType.MEMORY if storage.lower() == "memory" else StorageType.FILE
        retention_policy = RetentionPolicy.LIMITS
        if retention.lower() == "interest":
            retention_policy = RetentionPolicy.INTEREST
        elif retention.lower() == "workqueue":
            retention_policy = RetentionPolicy.WORKQUEUE

        config = StreamConfig(
            name=stream_name,
            subjects=subjects_to_bind,
            storage=storage_type,
            retention=retention_policy,
        )

        try:
            # Check if stream exists
            stream_info = await self.js.stream_info(stream_name)
            try:
                # Update stream subjects/config if needed, preserving existing storage type
                config.storage = stream_info.config.storage
                stream_info = await self.js.update_stream(config)
                logger.info("Updated existing stream '%s'", stream_name)
            except Exception as update_err:
                logger.debug("Stream '%s' exists; retaining current configuration: %s", stream_name, update_err)
            return stream_info
        except Exception:
            # Create new stream
            stream_info = await self.js.add_stream(config)
            logger.info("Created new stream '%s' covering %d subjects", stream_name, len(subjects_to_bind))
            return stream_info

    async def publish(
        self,
        message: dict[str, Any],
        validate: bool = True,
        subject: Optional[str] = None,
        timeout: float = 5.0,
    ) -> Any:
        """Validate and publish a complete message to NATS JetStream.

        Args:
            message: Complete common message envelope dictionary.
            validate: If True, strictly validates message against schemas before publishing.
            subject: Optional override subject. If omitted, resolved from message_type.
            timeout: Publish ack timeout in seconds.

        Returns:
            PubAck object from JetStream.

        Raises:
            ContractValidationError: If validate=True and the message violates contract schemas.
            ValueError: If the resolved subject is not a frozen v1 subject.
        """
        # 1. Validate using existing Task 2 validation engine
        if validate:
            validate_message(message, raise_on_error=True)

        # 2. Resolve NATS subject from message_type using authoritative registry
        if subject is None:
            msg_type = message.get("message_type")
            if not msg_type:
                raise ValueError("Message dictionary missing 'message_type'.")
            target_subject = get_topic(msg_type)
        else:
            target_subject = subject

        if not is_valid_subject(target_subject):
            raise ValueError(f"Subject '{target_subject}' is not an authorized frozen v1 subject.")

        # 3. Serialize to JSON bytes
        payload_bytes = json.dumps(message, ensure_ascii=False).encode("utf-8")

        # 4. JetStream publish
        ack = await self.js.publish(target_subject, payload_bytes, timeout=timeout)
        logger.debug("Published %s to %s [seq=%s]", message.get("message_id"), target_subject, ack.seq)
        return ack

    async def subscribe(
        self,
        subject: str,
        callback: Callable[[dict[str, Any], Msg], Awaitable[None]],
        durable: Optional[str] = None,
        validate_received: bool = True,
        manual_ack: bool = True,
        deliver_all: bool = False,
    ) -> Any:
        """Subscribe to a subject on JetStream with optional message contract validation.

        Args:
            subject: Frozen NATS subject to listen on.
            callback: Async function taking (decoded_message: dict, raw_msg: Msg).
            durable: Durable consumer name for recovery and persistence.
            validate_received: If True, validates received message against contract before delivering.
            manual_ack: If True, caller must call `await raw_msg.ack()`. If False, auto-acked.
            deliver_all: If True, starts delivery from stream beginning.

        Returns:
            JetStream Subscription object.
        """
        if not is_valid_subject(subject):
            raise ValueError(f"Cannot subscribe to non-frozen subject '{subject}'.")

        deliver_policy = DeliverPolicy.ALL if deliver_all else DeliverPolicy.NEW

        consumer_config = ConsumerConfig(
            durable_name=durable,
            deliver_policy=deliver_policy,
            ack_policy="explicit" if manual_ack else "none",
        ) if durable else None

        async def _message_handler(raw_msg: Msg) -> None:
            try:
                decoded = json.loads(raw_msg.data.decode("utf-8"))
            except Exception as decode_err:
                logger.error("Failed to decode message from %s: %s", subject, decode_err)
                if manual_ack:
                    await raw_msg.nak()
                return

            if validate_received:
                is_valid, errors = validate_message(decoded, raise_on_error=False)
                if not is_valid:
                    err_msg = f"Received message on {subject} failed contract validation: {[str(e) for e in errors]}"
                    logger.error(err_msg)
                    # Non-recoverable contract violation: acknowledge to avoid poison-pill retry loops
                    try:
                        await raw_msg.ack()
                    except Exception:
                        pass
                    return

            await callback(decoded, raw_msg)
            if not manual_ack:
                try:
                    await raw_msg.ack()
                except Exception:
                    pass

        sub = await self.js.subscribe(
            subject=subject,
            durable=durable,
            cb=_message_handler,
            config=consumer_config,
            manual_ack=manual_ack,
            deliver_policy=deliver_policy,
        )
        return sub

    async def fetch_messages(
        self,
        subject: str,
        durable: str,
        stream_name: str = DEFAULT_STREAM_NAME,
        batch: int = 10,
        timeout: float = 2.0,
        validate_received: bool = True,
        ack: bool = True,
    ) -> list[dict[str, Any]]:
        """Fetch messages using a durable pull consumer for deterministic recovery.

        Args:
            subject: Target subject to pull from.
            durable: Durable consumer name.
            stream_name: Stream containing the subject.
            batch: Maximum number of messages to fetch.
            timeout: Timeout in seconds for the pull request.
            validate_received: If True, validates each received message.
            ack: If True, automatically acknowledges retrieved messages.

        Returns:
            List of parsed and validated message dictionaries.
        """
        # Create pull subscription with durable identity
        psub = await self.js.pull_subscribe(
            subject=subject,
            durable=durable,
            stream=stream_name,
        )

        messages = []
        try:
            raw_msgs = await psub.fetch(batch=batch, timeout=timeout)
            for raw_msg in raw_msgs:
                decoded = json.loads(raw_msg.data.decode("utf-8"))
                if validate_received:
                    validate_message(decoded, raise_on_error=True)
                if ack:
                    await raw_msg.ack()
                messages.append(decoded)
        except nats.errors.TimeoutError:
            # No more messages pending
            pass

        return messages

    async def __aenter__(self) -> "NatsBus":
        await self.connect()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.close()
