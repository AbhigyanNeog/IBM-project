"""Reusable Mock Subscriber for Module 6 contract and integration testing."""

import asyncio
import logging
from typing import Any, Optional

from module6.nats_bus import NatsBus
from module6.registry import MessageType, get_topic, list_topics

logger = logging.getLogger(__name__)


class MockSubscriber:
    """Mock subscriber that listens on frozen NATS subjects and records received messages."""

    def __init__(self, bus: NatsBus):
        self.bus = bus
        self._subscription = None
        self._subscriptions: list[Any] = []
        self._received_messages: list[dict[str, Any]] = []
        self._received_message_ids: list[str] = []
        self._received_subjects: set[str] = set()
        self._new_message_event: asyncio.Event = asyncio.Event()

    @property
    def received_count(self) -> int:
        return len(self._received_messages)

    @property
    def count(self) -> int:
        return len(self._received_messages)

    @property
    def received_messages(self) -> list[dict[str, Any]]:
        return list(self._received_messages)

    @property
    def received_message_ids(self) -> list[str]:
        return list(self._received_message_ids)

    @property
    def received_subjects(self) -> set[str]:
        return set(self._received_subjects)

    def clear(self) -> None:
        """Clear all stored in-memory messages and counters."""
        self._received_messages.clear()
        self._received_message_ids.clear()
        self._received_subjects.clear()
        self._new_message_event.clear()

    def get_messages_by_type(self, message_type: str | MessageType) -> list[dict[str, Any]]:
        """Filter stored received messages by message type."""
        type_str = message_type.value if isinstance(message_type, MessageType) else str(message_type)
        return [m for m in self._received_messages if m.get("message_type") == type_str]

    async def subscribe(
        self,
        subject: Optional[str] = None,
        message_type: Optional[str | MessageType] = None,
        durable: Optional[str] = None,
        validate_received: bool = True,
        manual_ack: bool = False,
    ) -> Any:
        """Subscribe to a frozen NATS subject.

        Args:
            subject: Target subject to listen on (e.g. 'hev.v1.source.frame').
            message_type: Optional message type used to resolve subject if subject is omitted.
            durable: Durable consumer name if required.
            validate_received: If True, validates contract before saving.
            manual_ack: If False, auto-acknowledges received messages.
        """
        if subject is None:
            if message_type is None:
                raise ValueError("Must provide either 'subject' or 'message_type'.")
            target_subject = get_topic(message_type)
        else:
            target_subject = subject

        async def _handler(decoded: dict[str, Any], raw_msg: Any) -> None:
            self._received_messages.append(decoded)
            msg_id = decoded.get("message_id")
            if msg_id:
                self._received_message_ids.append(msg_id)
            self._received_subjects.add(raw_msg.subject)
            self._new_message_event.set()
            if manual_ack:
                await raw_msg.ack()

        sub = await self.bus.subscribe(
            subject=target_subject,
            callback=_handler,
            durable=durable,
            validate_received=validate_received,
            manual_ack=manual_ack,
        )
        self._subscription = sub
        self._subscriptions.append(sub)
        logger.info("MockSubscriber listening on '%s'", target_subject)
        return sub

    async def subscribe_all(
        self,
        validate_received: bool = True,
        manual_ack: bool = False,
    ) -> list[Any]:
        """Subscribe to all registered frozen subjects."""
        for topic in list_topics():
            await self.subscribe(
                subject=topic,
                validate_received=validate_received,
                manual_ack=manual_ack,
            )
        return list(self._subscriptions)

    async def wait_for_messages(self, count: int = 1, timeout: float = 5.0) -> list[dict[str, Any]]:
        """Wait until at least `count` messages have been received.

        Args:
            count: Total messages to wait for.
            timeout: Timeout in seconds.

        Returns:
            List of all received messages so far.
        """
        start_time = asyncio.get_running_loop().time()
        while len(self._received_messages) < count:
            remaining = timeout - (asyncio.get_running_loop().time() - start_time)
            if remaining <= 0:
                raise asyncio.TimeoutError(
                    f"Timed out waiting for {count} messages (received {len(self._received_messages)})."
                )
            self._new_message_event.clear()
            try:
                await asyncio.wait_for(self._new_message_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                break

        if len(self._received_messages) < count:
            raise asyncio.TimeoutError(
                f"Timed out after {timeout}s: expected {count} messages, got {len(self._received_messages)}."
            )
        return list(self._received_messages)

    async def wait_for_count(self, count: int = 1, timeout: float = 5.0) -> list[dict[str, Any]]:
        """Alias for wait_for_messages."""
        return await self.wait_for_messages(count=count, timeout=timeout)

    async def unsubscribe(self) -> None:
        """Unsubscribe from all active NATS subscriptions."""
        for sub in self._subscriptions:
            try:
                await sub.unsubscribe()
            except Exception:
                pass
        self._subscriptions.clear()
        self._subscription = None

    async def close(self) -> None:
        """Alias for unsubscribe."""
        await self.unsubscribe()
