"""Module 6 Service Health Aggregator Component.

Subscribes to 'hev.v1.service.health' over NATS JetStream, validates incoming messages,
maintains the latest known health state per service_id in memory, detects stale heartbeats,
and provides deterministic snapshots and descriptive health summaries.
"""

import argparse
import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timezone
import logging
import sys
from typing import Any, Optional, Union

from module6.errors import ContractValidationError
from module6.health import HealthState, normalize_health_state
from module6.nats_bus import DEFAULT_NATS_URL, NatsBus
from module6.registry import MessageType, get_topic
from module6.validator import validate_message

logger = logging.getLogger(__name__)

DEFAULT_HEALTH_TIMEOUT_SECONDS = 30.0


def _parse_iso_datetime(iso_str: str) -> datetime:
    """Parse an ISO-8601 string into a timezone-aware UTC datetime."""
    dt = datetime.fromisoformat(iso_str.replace("Z", "+00:00"))
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


@dataclass
class ServiceHealthRecord:
    """Internal representation of a validated health report for a specific service."""

    service_id: str
    state: str  # Original reported state (normalized lowercase)
    version: str
    checked_at: str  # ISO string as reported
    checked_at_dt: datetime  # Parsed UTC datetime for chronological comparisons
    details: Union[dict[str, Any], str]
    event_id: str
    message_id: str
    produced_at: str
    received_at_dt: datetime = field(default_factory=lambda: datetime.now(timezone.utc))


class HealthAggregator:
    """Aggregates and tracks the health of all reporting modules in the AI prototype."""

    def __init__(
        self,
        bus: Optional[NatsBus] = None,
        health_timeout_seconds: float = DEFAULT_HEALTH_TIMEOUT_SECONDS,
    ):
        """Initialize HealthAggregator.

        Args:
            bus: Optional connected NatsBus instance for live NATS subscription.
            health_timeout_seconds: Threshold after which a service report is considered stale.
        """
        self.bus = bus
        self.health_timeout_seconds = max(0.0, float(health_timeout_seconds))
        self._services: dict[str, ServiceHealthRecord] = {}
        self._subscription = None
        self._is_active = False
        self._new_report_event = asyncio.Event()

        # Operational metrics
        self._received_count = 0
        self._valid_count = 0
        self._invalid_count = 0
        self._errors: list[str] = []

    @property
    def is_active(self) -> bool:
        return self._is_active

    @property
    def received_count(self) -> int:
        return self._received_count

    @property
    def valid_count(self) -> int:
        return self._valid_count

    @property
    def invalid_count(self) -> int:
        return self._invalid_count

    @property
    def errors(self) -> list[str]:
        return list(self._errors)

    def clear(self) -> None:
        """Clear all stored health records and counters."""
        self._services.clear()
        self._received_count = 0
        self._valid_count = 0
        self._invalid_count = 0
        self._errors.clear()
        self._new_report_event.clear()

    def process_message(self, message: dict[str, Any]) -> bool:
        """Process and validate a ServiceHealth message directly in memory.

        Args:
            message: Complete message envelope dictionary.

        Returns:
            True if the message was valid and updated the service health state, False otherwise.
        """
        self._received_count += 1

        # 1. Strict Contract Validation
        is_valid, validation_errors = validate_message(message, raise_on_error=False)
        if not is_valid:
            err_msg = (
                f"Invalid ServiceHealth message rejected (msg_id={message.get('message_id')}): "
                f"{[str(e) for e in validation_errors]}"
            )
            logger.warning(err_msg)
            self._invalid_count += 1
            self._errors.append(err_msg)
            return False

        msg_type = message.get("message_type")
        if msg_type != MessageType.SERVICE_HEALTH.value:
            err_msg = f"Expected message_type 'ServiceHealth', got '{msg_type}'"
            logger.warning(err_msg)
            self._invalid_count += 1
            self._errors.append(err_msg)
            return False

        payload = message.get("payload", {})
        service_id = str(payload.get("service_id", "")).strip()
        if not service_id:
            err_msg = "Payload missing valid service_id"
            self._invalid_count += 1
            self._errors.append(err_msg)
            return False

        checked_at_str = payload.get("checked_at")
        try:
            checked_at_dt = _parse_iso_datetime(checked_at_str)
        except Exception as e:
            err_msg = f"Cannot parse checked_at timestamp '{checked_at_str}': {e}"
            self._invalid_count += 1
            self._errors.append(err_msg)
            return False

        # 2. Out-of-order & Duplicate Handling
        if service_id in self._services:
            current = self._services[service_id]
            # If incoming report is older than currently stored latest report, ignore it
            if checked_at_dt < current.checked_at_dt:
                logger.debug(
                    "Ignored out-of-order health report for %s: incoming (%s) < current (%s)",
                    service_id,
                    checked_at_str,
                    current.checked_at,
                )
                self._valid_count += 1
                return False

            # If identical timestamp, check for duplicate message ID
            if checked_at_dt == current.checked_at_dt:
                incoming_msg_id = message.get("message_id")
                incoming_evt_id = payload.get("event_id")
                if incoming_msg_id == current.message_id or incoming_evt_id == current.event_id:
                    logger.debug("Ignored duplicate health report for %s (id=%s)", service_id, incoming_msg_id)
                    self._valid_count += 1
                    return False

        # 3. State Update
        record = ServiceHealthRecord(
            service_id=service_id,
            state=normalize_health_state(payload.get("state", HealthState.HEALTHY.value)),
            version=str(payload.get("version", "1.0.0")),
            checked_at=checked_at_str,
            checked_at_dt=checked_at_dt,
            details=payload.get("details", {}),
            event_id=str(payload.get("event_id", "")),
            message_id=str(message.get("message_id", "")),
            produced_at=str(message.get("produced_at", "")),
        )

        self._services[service_id] = record
        self._valid_count += 1
        self._new_report_event.set()
        logger.debug("Updated health state for %s: %s", service_id, record.state)
        return True

    async def start(self) -> None:
        """Subscribe to 'hev.v1.service.health' on NATS JetStream and listen for reports."""
        if self._is_active:
            return

        if self.bus is None or not self.bus.is_connected:
            raise ConnectionError("HealthAggregator requires a connected NatsBus instance to start.")

        subject = get_topic(MessageType.SERVICE_HEALTH)

        async def _nats_message_callback(decoded: dict[str, Any], raw_msg: Any) -> None:
            self.process_message(decoded)
            await raw_msg.ack()

        self._subscription = await self.bus.subscribe(
            subject=subject,
            callback=_nats_message_callback,
            validate_received=False,  # Explicitly validated inside process_message
            manual_ack=True,
        )
        self._is_active = True
        logger.info("HealthAggregator listening on '%s'", subject)

    async def stop(self) -> None:
        """Unsubscribe from NATS and stop processing."""
        if not self._is_active:
            return

        self._is_active = False
        if self._subscription is not None:
            try:
                await self._subscription.unsubscribe()
            except Exception:
                pass
            self._subscription = None
        logger.info("HealthAggregator stopped.")

    async def wait_for_reports(self, count: int = 1, timeout: float = 5.0) -> int:
        """Wait until at least `count` valid reports have been processed."""
        start_time = asyncio.get_running_loop().time()
        while len(self._services) < count:
            remaining = timeout - (asyncio.get_running_loop().time() - start_time)
            if remaining <= 0:
                break
            self._new_report_event.clear()
            try:
                await asyncio.wait_for(self._new_report_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                break
        return len(self._services)

    def get_snapshot(self, now: Optional[datetime] = None) -> dict[str, dict[str, Any]]:
        """Return a deterministic health snapshot for all known services.

        Distinguishes active states ('healthy', 'degraded', 'unhealthy', 'unknown') from
        stale services where no report was received within `health_timeout_seconds`.
        Staleness is an aggregator-level evaluation, leaving original message fields intact.

        Args:
            now: Optional reference timestamp (defaults to current UTC time).

        Returns:
            Dictionary mapping service_id to service health state dictionary, ordered by service_id.
        """
        ref_time = now or datetime.now(timezone.utc)
        if ref_time.tzinfo is None:
            ref_time = ref_time.replace(tzinfo=timezone.utc)

        snapshot: dict[str, dict[str, Any]] = {}

        # Sort service_ids alphabetically for determinism
        for service_id in sorted(self._services.keys()):
            rec = self._services[service_id]
            age_seconds = max(0.0, (ref_time - rec.checked_at_dt).total_seconds())
            is_stale = age_seconds > self.health_timeout_seconds
            effective_state = HealthState.STALE.value if is_stale else rec.state

            snapshot[service_id] = {
                "service_id": rec.service_id,
                "state": effective_state,
                "reported_state": rec.state,
                "is_stale": is_stale,
                "age_seconds": round(age_seconds, 2),
                "version": rec.version,
                "checked_at": rec.checked_at,
                "details": rec.details,
                "event_id": rec.event_id,
                "message_id": rec.message_id,
            }

        return snapshot

    def get_summary(self, now: Optional[datetime] = None) -> dict[str, int]:
        """Return a descriptive summary count of service operational states.

        Does not compute arbitrary scores or rankings.

        Args:
            now: Optional reference timestamp for staleness checking.

        Returns:
            Dictionary with counts for each state (e.g. healthy, degraded, unhealthy, stale).
        """
        snapshot = self.get_snapshot(now=now)
        summary: dict[str, int] = {
            "healthy": 0,
            "degraded": 0,
            "unhealthy": 0,
            "stale": 0,
            "unknown": 0,
        }

        for item in snapshot.values():
            st = item["state"]
            summary[st] = summary.get(st, 0) + 1

        summary["total_services"] = len(snapshot)
        return summary

    async def __aenter__(self) -> "HealthAggregator":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.stop()


async def run_aggregator_daemon(
    server: str = DEFAULT_NATS_URL,
    timeout_seconds: float = DEFAULT_HEALTH_TIMEOUT_SECONDS,
    interval_seconds: float = 10.0,
    run_once_seconds: Optional[float] = None,
) -> int:
    """Run the HealthAggregator as a long-lived monitoring process."""
    print("=" * 60)
    print("MODULE 6: SERVICE HEALTH AGGREGATOR")
    print(f"Connecting to NATS at {server}...")
    print(f"Heartbeat staleness threshold: {timeout_seconds}s")
    print("=" * 60)

    bus = NatsBus(servers=server)
    try:
        await bus.connect()
    except Exception as e:
        print(f"[!] Could not connect to NATS bus: {e}", file=sys.stderr)
        return 1

    aggregator = HealthAggregator(bus=bus, health_timeout_seconds=timeout_seconds)
    try:
        await aggregator.start()
        print("[+] Subscribed to 'hev.v1.service.health'. Monitoring active services...")

        start_time = asyncio.get_event_loop().time()
        while True:
            await asyncio.sleep(interval_seconds)
            summary = aggregator.get_summary()
            snapshot = aggregator.get_snapshot()
            now_str = datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M:%S UTC")
            print(f"\n--- Health Status [{now_str}] ---")
            print(
                f"Services tracked: {summary['total_services']} | "
                f"Healthy: {summary['healthy']} | "
                f"Degraded: {summary['degraded']} | "
                f"Unhealthy: {summary['unhealthy']} | "
                f"Stale: {summary['stale']}"
            )
            for svc_id, info in snapshot.items():
                status_symbol = "[OK]" if info["state"] == "healthy" else f"[{info['state'].upper()}]"
                print(f"  {status_symbol:<10} {svc_id:<20} v{info['version']:<8} (age: {info['age_seconds']}s)")

            if run_once_seconds is not None:
                elapsed = asyncio.get_event_loop().time() - start_time
                if elapsed >= run_once_seconds:
                    break
    except (asyncio.CancelledError, KeyboardInterrupt):
        print("\n[*] Shutting down health aggregator...")
    finally:
        await aggregator.stop()
        await bus.close()
        print("[*] Health aggregator stopped cleanly.")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    """CLI entry point for running the service health aggregator."""
    parser = argparse.ArgumentParser(
        prog="module6-health",
        description="Module 6 Service Health Aggregator daemon.",
    )
    parser.add_argument(
        "--server",
        default=DEFAULT_NATS_URL,
        help="NATS server URL (default: %(default)s or $NATS_URL)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=DEFAULT_HEALTH_TIMEOUT_SECONDS,
        help="Timeout in seconds before marking missing service heartbeats as stale",
    )
    parser.add_argument(
        "--interval",
        type=float,
        default=10.0,
        help="Logging interval in seconds for periodic summary snapshots",
    )
    args = parser.parse_args(argv)

    try:
        return asyncio.run(
            run_aggregator_daemon(
                server=args.server,
                timeout_seconds=args.timeout,
                interval_seconds=args.interval,
            )
        )
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())

