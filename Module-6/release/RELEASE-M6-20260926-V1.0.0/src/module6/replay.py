"""Module 6 JSONL Replay Component.

Reads deterministic JSON Lines (.jsonl) files, validates each message record against
frozen v1 contract schemas, resolves frozen NATS subjects via TopicRegistry, and replays
messages into NATS JetStream while preserving exact original envelope and payload fidelity.
"""

import argparse
import asyncio
from dataclasses import dataclass, field
import json
import logging
from pathlib import Path
import time
from typing import Any, Optional, Sequence, Union

from module6.errors import ContractValidationError
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME, NatsBus
from module6.registry import get_topic, is_valid_subject
from module6.validator import validate_message

logger = logging.getLogger(__name__)


@dataclass
class ReplayStats:
    """Statistics collected during JSONL replay or dry-run inspection."""

    total_records: int = 0
    valid_records: int = 0
    invalid_records: int = 0
    published_records: int = 0
    message_types: dict[str, int] = field(default_factory=dict)
    subjects: dict[str, int] = field(default_factory=dict)
    errors: list[str] = field(default_factory=list)
    replayed_message_ids: list[str] = field(default_factory=list)

    def to_dict(self) -> dict[str, Any]:
        """Convert statistics to dictionary representation."""
        return {
            "total_records": self.total_records,
            "valid_records": self.valid_records,
            "invalid_records": self.invalid_records,
            "published_records": self.published_records,
            "message_types": dict(self.message_types),
            "subjects": dict(self.subjects),
            "errors": list(self.errors),
            "replayed_message_ids": list(self.replayed_message_ids),
        }

    def summary(self) -> str:
        """Formatted human-readable summary string."""
        return (
            f"Total: {self.total_records} | "
            f"Valid: {self.valid_records} | "
            f"Invalid: {self.invalid_records} | "
            f"Published: {self.published_records} | "
            f"Types: {dict(self.message_types)} | "
            f"Subjects: {dict(self.subjects)}"
        )


class MessageReplayer:
    """Replays validated JSONL records back into NATS JetStream or performs dry-run audits."""

    def __init__(
        self,
        input_path: Union[str, Path],
        bus: Optional[NatsBus] = None,
        delay: float = 0.0,
        validate: bool = True,
        dry_run: bool = False,
        stop_on_error: bool = False,
    ):
        """Initialize MessageReplayer.

        Args:
            input_path: Path to the .jsonl file to read.
            bus: Optional connected NatsBus instance (required if dry_run=False).
            delay: Optional fixed delay in seconds between replayed messages.
            validate: Whether to validate messages against contract schemas.
            dry_run: If True, validates and parses without publishing to NATS.
            stop_on_error: If True, raises an exception on the first invalid message.
        """
        self.input_path = Path(input_path)
        self.bus = bus
        self.delay = max(0.0, float(delay))
        self.validate = validate
        self.dry_run = dry_run
        self.stop_on_error = stop_on_error

    def read_records(self) -> list[tuple[int, str]]:
        """Read non-empty lines from the input JSONL file.

        Returns:
            List of (line_number, line_content) tuples.

        Raises:
            FileNotFoundError: If the input file does not exist.
        """
        if not self.input_path.exists():
            raise FileNotFoundError(f"Input JSONL file not found: '{self.input_path}'")
        if not self.input_path.is_file():
            raise ValueError(f"Input path is not a file: '{self.input_path}'")

        records: list[tuple[int, str]] = []
        with open(self.input_path, "r", encoding="utf-8") as f:
            for line_num, line in enumerate(f, start=1):
                stripped = line.strip()
                if stripped:
                    records.append((line_num, stripped))
        return records

    async def replay(self) -> ReplayStats:
        """Execute replay or dry-run over the input JSONL records.

        Returns:
            ReplayStats containing counts, subject/type breakdown, and error details.

        Raises:
            ConnectionError: If publishing with dry_run=False but bus is not connected.
            ValueError / ContractValidationError: If stop_on_error=True and an invalid record is encountered.
        """
        stats = ReplayStats()
        raw_records = self.read_records()
        stats.total_records = len(raw_records)

        if not self.dry_run:
            if self.bus is None or not self.bus.is_connected:
                raise ConnectionError("A connected NatsBus instance is required for live replay.")

        for idx, (line_num, line_str) in enumerate(raw_records):
            # 1. Parse JSON
            try:
                message = json.loads(line_str)
            except json.JSONDecodeError as err:
                err_msg = f"Line {line_num}: Malformed JSON - {err}"
                logger.error(err_msg)
                stats.invalid_records += 1
                stats.errors.append(err_msg)
                if self.stop_on_error:
                    raise ValueError(err_msg) from err
                continue

            if not isinstance(message, dict):
                err_msg = f"Line {line_num}: JSON record is not a dictionary object (got {type(message).__name__})"
                logger.error(err_msg)
                stats.invalid_records += 1
                stats.errors.append(err_msg)
                if self.stop_on_error:
                    raise ValueError(err_msg)
                continue

            # 2. Validate against contract schemas if enabled
            if self.validate:
                is_valid, validation_errors = validate_message(message, raise_on_error=False)
                if not is_valid:
                    err_msg = f"Line {line_num} (msg_id={message.get('message_id')}): Contract validation failed - {[str(e) for e in validation_errors]}"
                    logger.error(err_msg)
                    stats.invalid_records += 1
                    stats.errors.append(err_msg)
                    if self.stop_on_error:
                        raise ContractValidationError(err_msg, validation_errors)
                    continue

            # 3. Resolve target frozen subject
            msg_type = message.get("message_type")
            if not msg_type:
                err_msg = f"Line {line_num}: Missing required envelope field 'message_type'."
                logger.error(err_msg)
                stats.invalid_records += 1
                stats.errors.append(err_msg)
                if self.stop_on_error:
                    raise ValueError(err_msg)
                continue

            try:
                subject = get_topic(msg_type)
            except KeyError as err:
                err_msg = f"Line {line_num}: Unknown message_type '{msg_type}' cannot resolve to subject."
                logger.error(err_msg)
                stats.invalid_records += 1
                stats.errors.append(err_msg)
                if self.stop_on_error:
                    raise ValueError(err_msg) from err
                continue

            if not is_valid_subject(subject):
                err_msg = f"Line {line_num}: Subject '{subject}' is not an authorized frozen subject."
                logger.error(err_msg)
                stats.invalid_records += 1
                stats.errors.append(err_msg)
                if self.stop_on_error:
                    raise ValueError(err_msg)
                continue

            # Record metrics for valid record
            stats.valid_records += 1
            stats.message_types[msg_type] = stats.message_types.get(msg_type, 0) + 1
            stats.subjects[subject] = stats.subjects.get(subject, 0) + 1
            msg_id = message.get("message_id")
            if msg_id:
                stats.replayed_message_ids.append(msg_id)

            # 4. If live replay (not dry-run), publish to NATS
            if not self.dry_run:
                # bus.publish publishes exact envelope and payload without altering IDs or timestamps
                await self.bus.publish(message=message, validate=False, subject=subject)
                stats.published_records += 1

                # Apply delay between messages if requested
                if self.delay > 0.0 and idx < len(raw_records) - 1:
                    await asyncio.sleep(self.delay)

        return stats


async def replay_jsonl(
    input_path: Union[str, Path],
    bus: Optional[NatsBus] = None,
    delay: float = 0.0,
    validate: bool = True,
    dry_run: bool = False,
    stop_on_error: bool = False,
) -> ReplayStats:
    """Convenience helper to replay or dry-run a JSONL file.

    Args:
        input_path: Path to the .jsonl file.
        bus: Connected NatsBus (optional if dry_run=True).
        delay: Optional fixed delay in seconds between messages.
        validate: Validate each message against contract schemas.
        dry_run: If True, do not publish to NATS.
        stop_on_error: If True, halt on first invalid record.

    Returns:
        ReplayStats object with replay metrics.
    """
    replayer = MessageReplayer(
        input_path=input_path,
        bus=bus,
        delay=delay,
        validate=validate,
        dry_run=dry_run,
        stop_on_error=stop_on_error,
    )
    return await replayer.replay()


async def run_replay_cli(
    input_path: str,
    server: str = DEFAULT_NATS_URL,
    dry_run: bool = False,
    delay: float = 0.0,
    stop_on_error: bool = False,
) -> int:
    """CLI runner for replay."""
    print("=" * 60)
    print("MODULE 6 MESSAGE REPLAY")
    print("=" * 60)

    replayer_path = Path(input_path)
    if not replayer_path.exists():
        print(f"[!] Error: Input file '{input_path}' not found.")
        return 1

    bus: Optional[NatsBus] = None
    if not dry_run:
        bus = NatsBus(servers=server)
        try:
            await bus.connect()
            await bus.ensure_stream(DEFAULT_STREAM_NAME, storage="memory")
            print(f"[1] Connected to NATS JetStream at {server}")
        except Exception as e:
            print(f"[!] Connection failed: {e}")
            return 1
    else:
        print("[1] DRY-RUN MODE: Skipping NATS connection and publication.")

    mode_label = "DRY-RUN INSPECTION" if dry_run else f"LIVE REPLAY (delay: {delay}s)"
    print(f"[2] Starting {mode_label} from: {input_path}")

    replayer = MessageReplayer(
        input_path=input_path,
        bus=bus,
        delay=delay,
        validate=True,
        dry_run=dry_run,
        stop_on_error=stop_on_error,
    )

    try:
        stats = await replayer.replay()
    except Exception as e:
        print(f"[!] Replay failed with exception: {e}")
        if bus and bus.is_connected:
            await bus.close()
        return 1

    print("\n" + "=" * 60)
    print("REPLAY REPORT")
    print("=" * 60)
    print(f"Total Records Read:    {stats.total_records}")
    print(f"Valid Records:         {stats.valid_records}")
    print(f"Invalid Records:       {stats.invalid_records}")
    print(f"Published to NATS:     {stats.published_records}")
    print(f"Message Types:         {stats.message_types}")
    print(f"Subjects:              {stats.subjects}")

    if stats.errors:
        print("\nErrors Encountered:")
        for err in stats.errors:
            print(f"  - {err}")

    if bus and bus.is_connected:
        await bus.close()

    print("=" * 60)
    # Return non-zero exit code if there were invalid records or no records
    if stats.invalid_records > 0 or stats.total_records == 0:
        return 1
    return 0


def main() -> None:
    parser = argparse.ArgumentParser(description="Module 6 JSONL Message Replay CLI")
    parser.add_argument("--input", "-i", required=True, help="Input .jsonl file path to replay")
    parser.add_argument("--dry-run", action="store_true", help="Validate and inspect without publishing to NATS")
    parser.add_argument("--server", default=DEFAULT_NATS_URL, help="NATS server URL")
    parser.add_argument("--delay", "-d", type=float, default=0.0, help="Fixed delay in seconds between messages")
    parser.add_argument("--stop-on-error", action="store_true", help="Halt on first invalid record")

    args = parser.parse_args()
    code = asyncio.run(
        run_replay_cli(
            input_path=args.input,
            server=args.server,
            dry_run=args.dry_run,
            delay=args.delay,
            stop_on_error=args.stop_on_error,
        )
    )
    exit(code)


if __name__ == "__main__":
    main()
