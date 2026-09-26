"""Module 6 JSONL Capture Component.

Subscribes to frozen NATS subjects, validates incoming messages, and captures them
into deterministic JSON Lines (.jsonl) files for audit, replay, and testing.
Preserves the complete message envelope and payload without modification.
"""

import argparse
import asyncio
from datetime import datetime, timezone
import json
import logging
from pathlib import Path
from typing import Any, Optional, Sequence, Union

from module6.errors import ContractValidationError
from module6.nats_bus import DEFAULT_NATS_URL, NatsBus
from module6.registry import is_valid_subject, list_topics
from module6.serializer import serialize_jsonl
from module6.validator import validate_message

logger = logging.getLogger(__name__)


class MessageCapture:
    """Captures validated messages from NATS JetStream into a JSONL stream."""

    def __init__(
        self,
        bus: NatsBus,
        output_path: Union[str, Path],
        subjects: Optional[Sequence[str]] = None,
        overwrite: bool = False,
        append: bool = False,
        validate: bool = True,
        write_manifest: bool = True,
    ):
        self.bus = bus
        self.output_path = Path(output_path)
        self.subjects = list(subjects) if subjects else list_topics()
        self.overwrite = overwrite
        self.append = append
        self.validate = validate
        self.write_manifest = write_manifest

        # Validate subjects
        for subj in self.subjects:
            if not is_valid_subject(subj):
                raise ValueError(f"Cannot capture from unauthorized non-frozen subject: '{subj}'")

        # File safety check
        if self.output_path.exists() and not self.overwrite and not self.append:
            raise FileExistsError(
                f"Capture destination '{self.output_path}' already exists. "
                "Specify overwrite=True or append=True to proceed."
            )

        self._subscriptions = []
        self._is_active = False
        self._file_handle = None
        self._start_time: Optional[str] = None
        self._end_time: Optional[str] = None

        # Tracking metrics
        self._captured_count = 0
        self._captured_message_ids: list[str] = []
        self._captured_subjects: set[str] = set()
        self._captured_types: set[str] = set()
        self._new_message_event = asyncio.Event()

    @property
    def is_active(self) -> bool:
        return self._is_active

    @property
    def captured_count(self) -> int:
        return self._captured_count

    @property
    def captured_message_ids(self) -> list[str]:
        return list(self._captured_message_ids)

    @property
    def captured_subjects(self) -> set[str]:
        return set(self._captured_subjects)

    @property
    def captured_types(self) -> set[str]:
        return set(self._captured_types)

    async def start(self) -> None:
        """Open output file and subscribe to the configured frozen subjects."""
        if self._is_active:
            return

        if not self.bus.is_connected:
            raise ConnectionError("NatsBus must be connected before starting capture.")

        # Ensure parent directory exists
        self.output_path.parent.mkdir(parents=True, exist_ok=True)

        mode = "a" if self.append else "w"
        self._file_handle = open(self.output_path, mode, encoding="utf-8", buffering=1)  # line-buffered
        self._start_time = datetime.now(timezone.utc).isoformat()
        self._is_active = True

        async def _record_message(decoded: dict[str, Any], raw_msg: Any) -> None:
            if not self._is_active:
                return

            if self.validate:
                is_valid, errors = validate_message(decoded, raise_on_error=False)
                if not is_valid:
                    logger.error(
                        "Dropping invalid message from %s (rejected from capture): %s",
                        raw_msg.subject,
                        errors,
                    )
                    await raw_msg.ack()
                    return

            # Serialize message deterministically to a single JSONL record
            line = serialize_jsonl(decoded, sort_keys=True)
            self._file_handle.write(line)
            self._file_handle.flush()

            self._captured_count += 1
            msg_id = decoded.get("message_id")
            if msg_id:
                self._captured_message_ids.append(msg_id)
            self._captured_subjects.add(raw_msg.subject)
            msg_type = decoded.get("message_type")
            if msg_type:
                self._captured_types.add(msg_type)

            self._new_message_event.set()
            await raw_msg.ack()

        # Subscribe to all target subjects
        for subj in self.subjects:
            sub = await self.bus.subscribe(
                subject=subj,
                callback=_record_message,
                validate_received=False,  # Handler performs validation explicitly
                manual_ack=True,
            )
            self._subscriptions.append(sub)

        logger.info(
            "MessageCapture started writing to '%s' covering %d subject(s)",
            self.output_path,
            len(self.subjects),
        )

    async def stop(self) -> None:
        """Unsubscribe from NATS, flush and close capture file, and write manifest."""
        if not self._is_active:
            return

        self._is_active = False
        self._end_time = datetime.now(timezone.utc).isoformat()

        # Unsubscribe listeners
        for sub in self._subscriptions:
            try:
                await sub.unsubscribe()
            except Exception:
                pass
        self._subscriptions.clear()

        # Close file
        if self._file_handle is not None:
            self._file_handle.flush()
            self._file_handle.close()
            self._file_handle = None

        # Write manifest file if requested
        if self.write_manifest:
            self._write_manifest_file()

        logger.info(
            "MessageCapture stopped. Captured %d records to '%s'",
            self._captured_count,
            self.output_path,
        )

    def _write_manifest_file(self) -> None:
        """Write metadata manifest separate from the JSONL records."""
        manifest_path = self.output_path.with_suffix(".manifest.json")
        manifest_data = {
            "capture_file": self.output_path.name,
            "captured_at_utc": datetime.now(timezone.utc).isoformat(),
            "capture_start": self._start_time,
            "capture_end": self._end_time,
            "record_count": self._captured_count,
            "subjects_captured": sorted(list(self._captured_subjects)),
            "message_types_captured": sorted(list(self._captured_types)),
            "message_ids": self._captured_message_ids,
        }
        with open(manifest_path, "w", encoding="utf-8") as f:
            json.dump(manifest_data, f, indent=2)

    async def capture_n(self, count: int, timeout: float = 10.0) -> int:
        """Run capture until exactly `count` messages are captured or timeout expires."""
        await self.start()
        start_time = asyncio.get_running_loop().time()
        while self._captured_count < count:
            remaining = timeout - (asyncio.get_running_loop().time() - start_time)
            if remaining <= 0:
                break
            self._new_message_event.clear()
            try:
                await asyncio.wait_for(self._new_message_event.wait(), timeout=remaining)
            except asyncio.TimeoutError:
                break

        await self.stop()
        return self._captured_count

    async def __aenter__(self) -> "MessageCapture":
        await self.start()
        return self

    async def __aexit__(self, exc_type, exc_val, exc_tb) -> None:
        await self.stop()


async def run_capture_cli(
    output_path: str,
    server: str = DEFAULT_NATS_URL,
    count: Optional[int] = None,
    timeout: float = 10.0,
    overwrite: bool = False,
    append: bool = False,
    subjects: Optional[list[str]] = None,
) -> int:
    """CLI runner for capture."""
    print("=" * 60)
    print("MODULE 6 MESSAGE CAPTURE")
    print("=" * 60)

    bus = NatsBus(servers=server)
    try:
        await bus.connect()
        print(f"[1] Connected to NATS JetStream at {server}")
    except Exception as e:
        print(f"[!] Connection failed: {e}")
        return 1

    await bus.ensure_stream(storage="memory")

    capture = MessageCapture(
        bus=bus,
        output_path=output_path,
        subjects=subjects,
        overwrite=overwrite,
        append=append,
    )

    print(f"[2] Capture configured for destination: {output_path}")
    print(f"    Subjects ({len(capture.subjects)}): {capture.subjects}")

    if count is not None:
        print(f"[3] Capturing up to {count} message(s) (timeout: {timeout}s)...")
        captured = await capture.capture_n(count=count, timeout=timeout)
        print(f"[4] Capture complete. Captured {captured}/{count} message(s).")
    else:
        print(f"[3] Capturing messages for {timeout}s...")
        await capture.start()
        await asyncio.sleep(timeout)
        await capture.stop()
        print(f"[4] Capture complete. Captured {capture.captured_count} message(s).")

    await bus.close()
    print("=" * 60)
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Module 6 NATS Message Capture CLI")
    parser.add_argument("--output", "-o", required=True, help="Destination .jsonl file path")
    parser.add_argument("--server", default=DEFAULT_NATS_URL, help="NATS server URL")
    parser.add_argument("--count", "-c", type=int, default=None, help="Stop after capturing N messages")
    parser.add_argument("--timeout", "-t", type=float, default=10.0, help="Capture timeout in seconds")
    parser.add_argument("--overwrite", action="store_true", help="Overwrite existing output file")
    parser.add_argument("--append", action="store_true", help="Append to existing output file")
    parser.add_argument("--subjects", nargs="*", default=None, help="Subjects to capture (default: all frozen)")

    args = parser.parse_args()
    code = asyncio.run(
        run_capture_cli(
            output_path=args.output,
            server=args.server,
            count=args.count,
            timeout=args.timeout,
            overwrite=args.overwrite,
            append=args.append,
            subjects=args.subjects,
        )
    )
    exit(code)


if __name__ == "__main__":
    main()
