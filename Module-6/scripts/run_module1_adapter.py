#!/usr/bin/env python3
"""CLI Runner for Module 1 Integration Adapter.

Reads Module 1 JSONL streams, validates and wraps records into frozen CommonMessageEnvelopes,
and publishes them to NATS JetStream.

Usage:
    # Single sync pass:
    python scripts/run_module1_adapter.py --once

    # Continuous background polling:
    python scripts/run_module1_adapter.py --continuous --poll-interval 1.0

    # Custom paths:
    python scripts/run_module1_adapter.py --events-file "Module 1/data/events.jsonl"
"""

import argparse
import asyncio
import logging
from pathlib import Path
import sys

from module6.adapters.module1_adapter import (
    DEFAULT_CHECKPOINT_PATH,
    DEFAULT_EVENTS_PATH,
    DEFAULT_HEALTH_PATH,
    Module1Adapter,
    Module1AdapterConfig,
)
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


async def async_main(args: argparse.Namespace) -> int:
    config = Module1AdapterConfig(
        events_path=Path(args.events_file),
        health_path=Path(args.health_file),
        checkpoint_path=Path(args.checkpoint_file),
        nats_url=args.nats_url,
        stream_name=args.stream_name,
        run_id=args.run_id or f"run-m1-cli",
        poll_interval=args.poll_interval,
        batch_size=args.batch_size,
        log_level=args.log_level,
    )

    adapter = Module1Adapter(config=config)

    print("=" * 60)
    print("MODULE 6: MODULE 1 NATS INTEGRATION ADAPTER")
    print("=" * 60)
    print(f"Events Path     : {config.events_path}")
    print(f"Health Path     : {config.health_path}")
    print(f"Checkpoint Path : {config.checkpoint_path}")
    print(f"NATS URL        : {config.nats_url}")
    print(f"Stream Name     : {config.stream_name}")
    print(f"Mode            : {'Continuous' if args.continuous else 'Single Pass'}")
    print("=" * 60)

    try:
        await adapter.connect_and_prepare()
    except Exception as exc:
        print(f"[!] Error connecting to NATS bus at {config.nats_url}: {exc}")
        print("[!] Ensure NATS is running: python scripts/manage_native_nats.py start")
        return 1

    if args.continuous:
        print("[*] Starting continuous polling loop (Ctrl+C to exit)...")
        try:
            await adapter.run_continuous(poll_interval=args.poll_interval)
        except KeyboardInterrupt:
            print("\n[*] Interrupted by user. Shutting down...")
            adapter.stop()
        return 0
    else:
        print("[*] Executing single sync pass...")
        summary = await adapter.sync_once()
        print("-" * 60)
        print("SYNC SUMMARY:")
        print(f"  Records Read            : {summary.total_read}")
        print(f"  Published to NATS       : {summary.total_published}")
        print(f"  Duplicates Suppressed   : {summary.total_duplicates}")
        print(f"  Malformed Records       : {summary.total_malformed}")
        print(f"  Validation Errors       : {summary.total_validation_errors}")
        print(f"  Publish Errors          : {summary.total_publish_errors}")
        print("-" * 60)

        for path_str, file_stat in summary.files.items():
            print(f"  File: {Path(path_str).name}")
            print(f"    Offset range: {file_stat.start_offset} -> {file_stat.end_offset} ({file_stat.bytes_processed} bytes)")
            print(f"    Published   : {file_stat.records_published} / {file_stat.records_read}")

        if adapter.bus.is_connected:
            await adapter.bus.close()
        return 0 if summary.total_publish_errors == 0 else 1


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Module 1 to Module 6 NATS JetStream Integration Adapter."
    )
    parser.add_argument(
        "--events-file",
        default=str(DEFAULT_EVENTS_PATH),
        help=f"Path to Module 1 events.jsonl (default: {DEFAULT_EVENTS_PATH})",
    )
    parser.add_argument(
        "--health-file",
        default=str(DEFAULT_HEALTH_PATH),
        help=f"Path to Module 1 source_health.jsonl (default: {DEFAULT_HEALTH_PATH})",
    )
    parser.add_argument(
        "--checkpoint-file",
        default=str(DEFAULT_CHECKPOINT_PATH),
        help=f"Path to checkpoint file (default: {DEFAULT_CHECKPOINT_PATH})",
    )
    parser.add_argument(
        "--nats-url",
        default=DEFAULT_NATS_URL,
        help=f"NATS connection URL (default: {DEFAULT_NATS_URL})",
    )
    parser.add_argument(
        "--stream-name",
        default=DEFAULT_STREAM_NAME,
        help=f"JetStream stream name (default: {DEFAULT_STREAM_NAME})",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Optional run ID for envelope tracing",
    )
    parser.add_argument(
        "--poll-interval",
        type=float,
        default=1.0,
        help="Polling interval in seconds for continuous mode (default: 1.0)",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=500,
        help="Max records per file per batch (default: 500)",
    )
    parser.add_argument(
        "--continuous",
        action="store_true",
        help="Run continuously in background polling mode",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="Run a single sync cycle and exit (default behavior)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )

    args = parser.parse_args()
    setup_logging(args.log_level)
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    sys.exit(main())
