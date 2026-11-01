"""Module 1 to Module 6 NATS Integration Adapter.

Provides a robust, non-invasive adapter that reads Module 1's file-based JSONL
outputs (events.jsonl and source_health.jsonl), identifies SourceFrame and
SourceHealth records, transforms them to conform strictly to the frozen v1
schemas, wraps them into standard CommonMessageEnvelopes, validates them against
authoritative schemas, and publishes them over NATS JetStream.

Key Guarantees:
1. Non-invasive: Never modifies or truncates Module 1 source data files.
2. At-least-once / Deduplicated: Byte-offset checkpointing combined with
   an in-memory and persisted event_id cache prevents duplicate publication.
3. Safe File Handling: Partial trailing lines from active concurrent writers
   are safely preserved until newline termination is complete.
4. Schema Strictness: Employs Module 6's validate_message engine before publish.
5. Error Resilience: Malformed records or individual validation errors are logged
   and skipped without halting adapter execution.
"""

import asyncio
from collections import deque
from dataclasses import dataclass, field
from datetime import datetime, timezone
import json
import logging
import os
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Set, Tuple, Union
import uuid

from module6.builder import build_envelope
from module6.errors import ContractValidationError
from module6.health import HealthState, normalize_health_state
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME, NatsBus
from module6.registry import (
    MessageType,
    get_topic,
    is_valid_subject,
)
from module6.validator import validate_message

logger = logging.getLogger(__name__)


def _find_default_workspace_root() -> Path:
    """Attempt to locate the workspace root containing 'Module 1' and 'Module-6'."""
    env_root = os.environ.get("WORKSPACE_ROOT")
    if env_root and (Path(env_root) / "Module 1").exists():
        return Path(env_root)
    current = Path(__file__).resolve()
    for parent in current.parents:
        if (parent / "Module 1").exists():
            return parent
    for candidate in [Path("E:/IBM project"), current.parents[3].parent / "IBM project"]:
        if candidate.exists() and (candidate / "Module 1").exists():
            return candidate
    # Fallback to parent of Module-6
    return current.parents[3]


DEFAULT_WORKSPACE_ROOT = _find_default_workspace_root()
DEFAULT_MODULE1_DIR = DEFAULT_WORKSPACE_ROOT / "Module 1"
DEFAULT_EVENTS_PATH = DEFAULT_MODULE1_DIR / "data" / "events.jsonl"
DEFAULT_HEALTH_PATH = DEFAULT_MODULE1_DIR / "data" / "source_health.jsonl"
DEFAULT_CHECKPOINT_PATH = (
    DEFAULT_WORKSPACE_ROOT / "Module-6" / "data" / "checkpoints" / "module1_adapter_checkpoint.json"
)


@dataclass
class Module1AdapterConfig:
    """Runtime configuration for the Module 1 Integration Adapter."""

    events_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("MODULE1_EVENTS_PATH", str(DEFAULT_EVENTS_PATH))
        )
    )
    health_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("MODULE1_HEALTH_PATH", str(DEFAULT_HEALTH_PATH))
        )
    )
    checkpoint_path: Path = field(
        default_factory=lambda: Path(
            os.environ.get("MODULE1_CHECKPOINT_PATH", str(DEFAULT_CHECKPOINT_PATH))
        )
    )
    nats_url: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE6_NATS_URL", os.environ.get("NATS_URL", DEFAULT_NATS_URL)
        )
    )
    stream_name: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE6_STREAM_NAME", DEFAULT_STREAM_NAME
        )
    )
    run_id: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE1_RUN_ID", f"run-m1-{datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')}"
        )
    )
    producer: str = "Module 1"
    poll_interval: float = 1.0
    batch_size: int = 500
    max_history_event_ids: int = 10000
    service_id: str = field(
        default_factory=lambda: os.environ.get("MODULE1_SERVICE_ID", "module-1")
    )
    health_interval: float = 10.0
    health_subject: str = field(
        default_factory=lambda: os.environ.get(
            "MODULE1_HEALTH_SUBJECT", "hev.v1.service.health"
        )
    )
    log_level: str = field(
        default_factory=lambda: os.environ.get("MODULE1_LOG_LEVEL", "INFO")
    )


@dataclass
class FileState:
    """Tracks byte offset and progress for a single JSONL file."""

    file_path: str
    offset: int = 0
    lines_processed: int = 0
    last_event_id: Optional[str] = None
    last_updated: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )


@dataclass
class AdapterFileStats:
    """Execution telemetry for a single file processing run."""

    file_path: str
    records_read: int = 0
    records_published: int = 0
    duplicates_skipped: int = 0
    malformed_records: int = 0
    validation_errors: int = 0
    publish_errors: int = 0
    bytes_processed: int = 0
    start_offset: int = 0
    end_offset: int = 0


@dataclass
class AdapterSyncSummary:
    """Aggregated results across all files in a sync cycle."""

    timestamp: str = field(
        default_factory=lambda: datetime.now(timezone.utc).isoformat()
    )
    total_read: int = 0
    total_published: int = 0
    total_duplicates: int = 0
    total_malformed: int = 0
    total_validation_errors: int = 0
    total_publish_errors: int = 0
    files: Dict[str, AdapterFileStats] = field(default_factory=dict)


class Module1Adapter:
    """Non-invasive adapter bridging Module 1 JSONL streams to NATS JetStream."""

    def __init__(
        self,
        config: Optional[Module1AdapterConfig] = None,
        bus: Optional[NatsBus] = None,
    ):
        self.config = config or Module1AdapterConfig()
        self.bus = bus or NatsBus(servers=self.config.nats_url, name="module1-adapter")
        self._owns_bus = bus is None

        # Checkpoint state
        self._file_states: Dict[str, FileState] = {}
        self._recent_event_ids: Set[str] = set()
        self._recent_event_queue: deque[str] = deque(
            maxlen=self.config.max_history_event_ids
        )

        self._running = False
        self._current_state = HealthState.HEALTHY.value
        self._heartbeat_task: Optional[asyncio.Task] = None
        self._stop_event = asyncio.Event()
        self._load_checkpoint()

    # -------------------------------------------------------------------------
    # Record Identification and Schema Transformation
    # -------------------------------------------------------------------------

    @staticmethod
    def identify_record_type(
        record: dict[str, Any], default_type: Optional[MessageType] = None
    ) -> Optional[MessageType]:
        """Identify if a record represents a SourceFrame or SourceHealth message.

        Heuristic:
        - If record already declares message_type, use it.
        - SourceFrame signature: 'frame_ref' and 'checksum' (and usually 'sequence').
        - SourceHealth signature: 'frame_rate' or 'drop_count' or ('state' and 'last_seen').
        """
        if not isinstance(record, dict):
            return None

        # Check explicit envelope type
        if "message_type" in record:
            try:
                return MessageType(record["message_type"])
            except ValueError:
                pass

        # Check payload if record is wrapped
        if "payload" in record and isinstance(record["payload"], dict):
            inner_type = Module1Adapter.identify_record_type(record["payload"])
            if inner_type is not None:
                return inner_type

        # Check SourceFrame fields
        if "frame_ref" in record and "checksum" in record:
            return MessageType.SOURCE_FRAME

        # Check SourceHealth fields
        if (
            "frame_rate" in record
            or "drop_count" in record
            or ("state" in record and "last_seen" in record)
        ):
            return MessageType.SOURCE_HEALTH

        return default_type

    @staticmethod
    def transform_payload(
        record: dict[str, Any], message_type: MessageType
    ) -> dict[str, Any]:
        """Transform raw Module 1 record into strict schema-compliant payload.

        Documented Transformations:
        1. SourceHealth: Module 1 outputs `reason: null` when healthy/nominal.
           The frozen schema `v1/source_health.json` strictly requires `reason`
           to be of type `string`.
           Transformation: If `reason` is None or omitted, it is converted to `""`
           (empty string) to unambiguously satisfy the string constraint without
           fabricating unverified diagnostic text.
        2. Unwrapping: If record was already wrapped in an envelope structure,
           extract the inner payload dictionary.
        3. Numeric coercions: Ensures integer sequence numbers for SourceFrame.
        """
        payload = dict(record)

        # Unpack if nested
        if "payload" in payload and isinstance(payload["payload"], dict) and "message_type" in payload:
            payload = dict(payload["payload"])

        if message_type == MessageType.SOURCE_HEALTH:
            # Transformation 1: reason null -> empty string
            raw_reason = payload.get("reason")
            if raw_reason is None:
                payload["reason"] = ""
            else:
                payload["reason"] = str(raw_reason)

            # Ensure numeric fields have valid types
            if "frame_rate" in payload:
                payload["frame_rate"] = float(payload["frame_rate"])
            if "time_offset_ms" in payload:
                payload["time_offset_ms"] = float(payload["time_offset_ms"])
            if "drop_count" in payload:
                payload["drop_count"] = int(payload["drop_count"])

        elif message_type == MessageType.SOURCE_FRAME:
            # Ensure sequence is int
            if "sequence" in payload:
                payload["sequence"] = int(payload["sequence"])

        return payload

    def convert_to_envelope(
        self,
        payload: dict[str, Any],
        message_type: MessageType,
        run_id: Optional[str] = None,
    ) -> dict[str, Any]:
        """Wrap payload into authoritative Module 6 CommonMessageEnvelope.

        Preserves:
        - `correlation_id` set to event_id for traceability.
        - `causation_id` set to event_id.
        - Timestamps from payload (received_at or last_seen).
        """
        event_id = str(payload.get("event_id") or uuid.uuid4())
        produced_at = payload.get("received_at") or payload.get("last_seen")

        return build_envelope(
            message_type=message_type,
            payload=payload,
            producer=self.config.producer,
            run_id=run_id or self.config.run_id,
            correlation_id=event_id,
            causation_id=event_id,
            message_id=str(uuid.uuid4()),
            produced_at=produced_at,
            schema_version="1.0.0",
            validate=True,
        )

    # -------------------------------------------------------------------------
    # Checkpoint and Deduplication Management
    # -------------------------------------------------------------------------

    def _get_state_key(self, path: Path) -> str:
        try:
            return str(path.resolve())
        except Exception:
            return str(path)

    def _load_checkpoint(self) -> None:
        """Load persisted byte offsets and recent event IDs from checkpoint file."""
        ckpt_path = self.config.checkpoint_path
        if not ckpt_path.exists():
            logger.debug("No checkpoint found at %s. Starting fresh.", ckpt_path)
            return

        try:
            data = json.loads(ckpt_path.read_text(encoding="utf-8"))
            files_data = data.get("files", {})
            for key, state_dict in files_data.items():
                self._file_states[key] = FileState(
                    file_path=key,
                    offset=int(state_dict.get("offset", 0)),
                    lines_processed=int(state_dict.get("lines_processed", 0)),
                    last_event_id=state_dict.get("last_event_id"),
                    last_updated=state_dict.get("last_updated", ""),
                )

            recent_ids = data.get("recent_event_ids", [])
            for eid in recent_ids:
                if isinstance(eid, str) and eid:
                    self._recent_event_ids.add(eid)
                    self._recent_event_queue.append(eid)

            logger.info(
                "Loaded checkpoint from %s: tracking %d files, %d known event IDs",
                ckpt_path,
                len(self._file_states),
                len(self._recent_event_ids),
            )
        except Exception as exc:
            logger.warning(
                "Failed to parse checkpoint at %s (%s). Starting with empty state.",
                ckpt_path,
                exc,
            )

    def _save_checkpoint(self) -> None:
        """Atomically persist byte offsets and known event IDs to checkpoint file."""
        ckpt_path = self.config.checkpoint_path
        ckpt_path.parent.mkdir(parents=True, exist_ok=True)

        data = {
            "version": 1,
            "updated_at": datetime.now(timezone.utc).isoformat(),
            "files": {
                key: {
                    "offset": state.offset,
                    "lines_processed": state.lines_processed,
                    "last_event_id": state.last_event_id,
                    "last_updated": state.last_updated,
                }
                for key, state in self._file_states.items()
            },
            "recent_event_ids": list(self._recent_event_queue),
        }

        temp_path = ckpt_path.with_suffix(f".tmp.{os.getpid()}")
        try:
            temp_path.write_text(json.dumps(data, indent=2), encoding="utf-8")
            temp_path.replace(ckpt_path)
        except Exception as exc:
            logger.error("Failed to write checkpoint to %s: %s", ckpt_path, exc)
            if temp_path.exists():
                try:
                    temp_path.unlink()
                except Exception:
                    pass

    def _record_processed_event(self, event_id: str) -> None:
        """Record an event_id to prevent duplicates across restarts or replays."""
        if not event_id:
            return
        if event_id not in self._recent_event_ids:
            if len(self._recent_event_queue) >= self.config.max_history_event_ids:
                oldest = self._recent_event_queue.popleft()
                self._recent_event_ids.discard(oldest)
            self._recent_event_ids.add(event_id)
            self._recent_event_queue.append(event_id)

    def is_duplicate(self, event_id: Optional[str]) -> bool:
        """Check if this event ID was already published."""
        if not event_id:
            return False
        return event_id in self._recent_event_ids

    # -------------------------------------------------------------------------
    # Reliable File Reading
    # -------------------------------------------------------------------------

    def _read_new_lines_safe(
        self, file_path: Path, start_offset: int, max_records: int
    ) -> Tuple[List[Tuple[int, int, str]], int]:
        """Safely read newline-delimited lines from file starting at offset.

        Handles:
        1. Missing files: returns empty list.
        2. File truncation: if file size < start_offset, resets to 0.
        3. Trailing incomplete lines: if the last line does not end with a newline
           character (concurrent write in flight), seeks back to the start of that
           line and does not return it until completed.

        Returns:
            Tuple of (list of (line_start_byte, line_end_byte, line_content), end_offset).
        """
        if not file_path.exists():
            return [], start_offset

        try:
            file_size = file_path.stat().st_size
        except OSError:
            return [], start_offset

        # Detect file truncation or rotation
        if file_size < start_offset:
            logger.warning(
                "File %s appears truncated (%d < %d). Resetting offset to 0.",
                file_path,
                file_size,
                start_offset,
            )
            start_offset = 0

        if file_size == start_offset:
            return [], start_offset

        records: List[Tuple[int, int, str]] = []
        current_offset = start_offset

        try:
            with open(file_path, "rb") as f:
                f.seek(start_offset)

                while len(records) < max_records:
                    line_start = f.tell()
                    line_bytes = f.readline()

                    if not line_bytes:
                        # End of file reached
                        break

                    # Check if line was terminated by a newline
                    if not (line_bytes.endswith(b"\n") or line_bytes.endswith(b"\r")):
                        # Incomplete trailing line! Producer hasn't finished writing.
                        # Do not advance current_offset; leave it at line_start.
                        f.seek(line_start)
                        break

                    current_offset = f.tell()
                    decoded = line_bytes.decode("utf-8", errors="replace").strip()
                    if decoded:
                        records.append((line_start, current_offset, decoded))

        except Exception as exc:
            logger.error("Error reading %s from offset %d: %s", file_path, start_offset, exc)
            return records, current_offset

        return records, current_offset

    # -------------------------------------------------------------------------
    # Core Processing and Publishing
    # -------------------------------------------------------------------------

    async def process_file(
        self,
        file_path: Path,
        expected_type: MessageType,
        publish_fn: Optional[Callable[[dict[str, Any], str], Any]] = None,
        max_records: Optional[int] = None,
    ) -> AdapterFileStats:
        """Process new records from a single Module 1 JSONL file.

        Args:
            file_path: Path to the JSONL file.
            expected_type: Default MessageType if not inferred from record.
            publish_fn: Async callable(envelope, subject). Defaults to self.bus.publish.
            max_records: Limit number of records to process in this batch.

        Returns:
            AdapterFileStats detailing processing metrics.
        """
        state_key = self._get_state_key(file_path)
        state = self._file_states.get(
            state_key, FileState(file_path=state_key, offset=0, lines_processed=0)
        )

        limit = max_records or self.config.batch_size
        start_offset = state.offset
        stats = AdapterFileStats(
            file_path=str(file_path),
            start_offset=start_offset,
            end_offset=start_offset,
        )

        lines, end_offset = self._read_new_lines_safe(
            file_path, start_offset=start_offset, max_records=limit
        )

        if not lines:
            stats.end_offset = end_offset
            return stats

        stats.records_read = len(lines)
        last_successful_offset = start_offset
        lines_successfully_processed = 0
        last_published_event_id: Optional[str] = state.last_event_id

        for line_start, line_end, line_content in lines:
            # 1. Parse JSON
            try:
                raw_record = json.loads(line_content)
                if not isinstance(raw_record, dict):
                    raise ValueError(f"Record is not a JSON object: {type(raw_record)}")
            except Exception as err:
                logger.warning(
                    "Malformed JSONL record in %s (offset %d): %s",
                    file_path.name,
                    line_start,
                    err,
                )
                stats.malformed_records += 1
                # Skip corrupt line and advance offset
                last_successful_offset = line_end
                lines_successfully_processed += 1
                continue

            # 2. Identify message type
            msg_type = self.identify_record_type(raw_record, default_type=expected_type)
            if msg_type is None:
                logger.warning(
                    "Cannot identify message type for record in %s (offset %d). Skipping.",
                    file_path.name,
                    line_start,
                )
                stats.malformed_records += 1
                last_successful_offset = line_end
                lines_successfully_processed += 1
                continue

            # 3. Check for duplicates
            event_id = raw_record.get("event_id")
            if event_id and self.is_duplicate(event_id):
                logger.debug(
                    "Skipping duplicate event_id %s in %s (offset %d)",
                    event_id,
                    file_path.name,
                    line_start,
                )
                stats.duplicates_skipped += 1
                last_successful_offset = line_end
                lines_successfully_processed += 1
                continue

            # 4. Transform payload to schema rules
            try:
                payload = self.transform_payload(raw_record, msg_type)
            except Exception as err:
                logger.error(
                    "Payload transformation failed for %s in %s (offset %d): %s",
                    msg_type,
                    file_path.name,
                    line_start,
                    err,
                )
                stats.validation_errors += 1
                last_successful_offset = line_end
                lines_successfully_processed += 1
                continue

            # 5. Build and validate Common Envelope
            try:
                envelope = self.convert_to_envelope(payload, msg_type)
            except ContractValidationError as cve:
                logger.error(
                    "Contract validation rejected %s from %s (offset %d): %s",
                    msg_type,
                    file_path.name,
                    line_start,
                    cve,
                )
                stats.validation_errors += 1
                last_successful_offset = line_end
                lines_successfully_processed += 1
                continue
            except Exception as err:
                logger.error(
                    "Unexpected error building envelope for %s in %s: %s",
                    msg_type,
                    file_path.name,
                    err,
                )
                stats.validation_errors += 1
                last_successful_offset = line_end
                lines_successfully_processed += 1
                continue

            # 6. Publish to NATS JetStream
            target_subject = get_topic(msg_type)
            try:
                if publish_fn is not None:
                    # Custom publisher or mock
                    await publish_fn(envelope, target_subject)
                else:
                    await self.bus.publish(
                        envelope, validate=True, subject=target_subject
                    )

                stats.records_published += 1
                last_successful_offset = line_end
                lines_successfully_processed += 1

                # Record event_id for deduplication
                eid = payload.get("event_id") or envelope.get("message_id")
                if eid:
                    self._record_processed_event(eid)
                    last_published_event_id = eid

            except Exception as publish_err:
                logger.error(
                    "Publish failed for %s to %s (offset %d): %s",
                    msg_type,
                    target_subject,
                    line_start,
                    publish_err,
                )
                stats.publish_errors += 1
                # STOP on publish failure: do NOT advance last_successful_offset
                # so the unacknowledged record can be retried on next sync.
                break

        # Update persistent file state
        stats.end_offset = last_successful_offset
        stats.bytes_processed = last_successful_offset - start_offset

        state.offset = last_successful_offset
        state.lines_processed += lines_successfully_processed
        state.last_event_id = last_published_event_id
        state.last_updated = datetime.now(timezone.utc).isoformat()
        self._file_states[state_key] = state

        return stats

    async def sync_once(
        self,
        publish_fn: Optional[Callable[[dict[str, Any], str], Any]] = None,
        max_records_per_file: Optional[int] = None,
    ) -> AdapterSyncSummary:
        """Execute a single sync pass across both Module 1 input streams.

        Reads available records from events_path (SourceFrame) and health_path
        (SourceHealth), publishes them to NATS, updates checkpoints, and returns
        summary metrics.
        """
        summary = AdapterSyncSummary()

        # 1. Process SourceFrame stream
        if self.config.events_path.exists():
            frame_stats = await self.process_file(
                file_path=self.config.events_path,
                expected_type=MessageType.SOURCE_FRAME,
                publish_fn=publish_fn,
                max_records=max_records_per_file,
            )
            summary.files[str(self.config.events_path)] = frame_stats
            summary.total_read += frame_stats.records_read
            summary.total_published += frame_stats.records_published
            summary.total_duplicates += frame_stats.duplicates_skipped
            summary.total_malformed += frame_stats.malformed_records
            summary.total_validation_errors += frame_stats.validation_errors
            summary.total_publish_errors += frame_stats.publish_errors
        else:
            logger.debug(
                "SourceFrame input file not found: %s", self.config.events_path
            )

        # 2. Process SourceHealth stream
        if self.config.health_path.exists():
            health_stats = await self.process_file(
                file_path=self.config.health_path,
                expected_type=MessageType.SOURCE_HEALTH,
                publish_fn=publish_fn,
                max_records=max_records_per_file,
            )
            summary.files[str(self.config.health_path)] = health_stats
            summary.total_read += health_stats.records_read
            summary.total_published += health_stats.records_published
            summary.total_duplicates += health_stats.duplicates_skipped
            summary.total_malformed += health_stats.malformed_records
            summary.total_validation_errors += health_stats.validation_errors
            summary.total_publish_errors += health_stats.publish_errors
        else:
            logger.debug(
                "SourceHealth input file not found: %s", self.config.health_path
            )

        # 3. Save checkpoint
        self._save_checkpoint()

        return summary

    # -------------------------------------------------------------------------
    # Health Reporting & Lifecycle Management
    # -------------------------------------------------------------------------

    async def publish_health(
        self,
        state: str = "healthy",
        details: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Publish a contract-compliant ServiceHealth message to NATS JetStream."""
        normalized_state = normalize_health_state(state)
        self._current_state = normalized_state

        health_details = details if details is not None else {
            "subsystem": "data_ingestion",
            "events_path": str(self.config.events_path),
            "health_path": str(self.config.health_path),
            "events_file_exists": self.config.events_path.exists(),
            "processed_events": len(self._recent_event_ids),
        }

        payload = {
            "event_id": str(uuid.uuid4()),
            "service_id": self.config.service_id,
            "state": normalized_state,
            "version": "1.0.0",
            "checked_at": datetime.now(timezone.utc).isoformat(),
            "details": health_details,
        }

        envelope = build_envelope(
            message_type=MessageType.SERVICE_HEALTH,
            payload=payload,
            producer=self.config.producer,
            run_id=self.config.run_id,
            validate=True,
        )

        if self.bus.is_connected:
            await self.bus.publish(
                message=envelope,
                validate=True,
                subject=self.config.health_subject,
            )
            logger.debug("Published ServiceHealth (%s) for %s", normalized_state, self.config.service_id)

        return envelope

    async def _heartbeat_loop(self) -> None:
        """Background loop emitting periodic ServiceHealth heartbeats."""
        logger.info("Started periodic ServiceHealth heartbeat loop for Module 1 (interval: %.1fs)", self.config.health_interval)
        while not self._stop_event.is_set():
            try:
                await self.publish_health(state=self._current_state)
            except Exception as exc:
                logger.warning("Module 1 heartbeat publication failed: %s", exc)

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.config.health_interval)
            except asyncio.TimeoutError:
                pass

    def start_heartbeat(self) -> None:
        """Start the background heartbeat task if not already running."""
        if self._heartbeat_task is None or self._heartbeat_task.done():
            self._stop_event.clear()
            self._heartbeat_task = asyncio.create_task(self._heartbeat_loop())

    def stop_heartbeat(self) -> None:
        """Signal and cancel the background heartbeat task."""
        self._stop_event.set()
        if self._heartbeat_task and not self._heartbeat_task.done():
            self._heartbeat_task.cancel()
            self._heartbeat_task = None

    async def connect_and_prepare(self) -> None:
        """Connect NatsBus and ensure the JetStream stream exists."""
        if not self.bus.is_connected:
            await self.bus.connect()
        await self.bus.ensure_stream(self.config.stream_name)
        logger.info(
            "Module 1 Adapter connected to NATS at %s (stream '%s')",
            self.config.nats_url,
            self.config.stream_name,
        )

    async def run_continuous(
        self, poll_interval: Optional[float] = None
    ) -> None:
        """Run the adapter in continuous polling mode until cancelled."""
        interval = poll_interval or self.config.poll_interval
        self._running = True

        try:
            await self.connect_and_prepare()
        except Exception as exc:
            logger.error("Failed to connect to NATS during startup: %s", exc)
            raise

        # Start periodic health heartbeat
        self.start_heartbeat()

        logger.info(
            "Starting continuous polling (interval: %.1fs). Events: %s | Health: %s",
            interval,
            self.config.events_path,
            self.config.health_path,
        )

        try:
            while self._running:
                try:
                    summary = await self.sync_once()
                    if summary.total_published > 0 or summary.total_publish_errors > 0:
                        logger.info(
                            "Sync cycle: %d published, %d skipped, %d validation errs, %d publish errs",
                            summary.total_published,
                            summary.total_duplicates,
                            summary.total_validation_errors,
                            summary.total_publish_errors,
                        )
                except Exception as loop_err:
                    logger.error("Unexpected error in sync cycle: %s", loop_err)

                await asyncio.sleep(interval)
        finally:
            self.stop_heartbeat()
            self._save_checkpoint()
            if self._owns_bus and self.bus.is_connected:
                await self.bus.close()
            logger.info("Module 1 Adapter stopped cleanly.")

    def stop(self) -> None:
        """Signal the continuous polling loop to terminate."""
        self._running = False
        self.stop_heartbeat()

    async def close(self) -> None:
        """Stop heartbeats, persist checkpoint, and close NATS connection."""
        self.stop()
        self._save_checkpoint()
        if self._owns_bus and self.bus.is_connected:
            await self.bus.close()
        logger.info("Module 1 Adapter closed.")
