#!/usr/bin/env python3
"""CLI Runner for Module 2 Integration Adapter.

Subscribes to SourceFrame messages over NATS JetStream, executes Module 2's
real Unit AI inference pipeline (YOLOv8n, tracker, rules), and publishes
contract-validated UnitEvent envelopes to NATS JetStream.

Usage:
    # Continuous background consumer (recommended for live operations):
    python scripts/run_module2_adapter.py --continuous

    # Single-batch pass (process pending messages and exit):
    python scripts/run_module2_adapter.py --once --batch-size 10

    # Custom model parameters:
    python scripts/run_module2_adapter.py --conf-threshold 0.45 --device cpu
"""

import argparse
import asyncio
import logging
from pathlib import Path
import signal
import sys

# Ensure Module-6/src is on sys.path
REPO_ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(REPO_ROOT / "src"))

from module6.adapters.module2_adapter import (
    DEFAULT_CHECKPOINT_PATH,
    DEFAULT_WEIGHTS_PATH,
    Module2Adapter,
    Module2AdapterConfig,
)
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


async def async_main(args: argparse.Namespace) -> int:
    config = Module2AdapterConfig(
        nats_url=args.nats_url,
        stream_name=args.stream_name,
        input_subject=args.input_subject,
        output_subject=args.output_subject,
        health_subject=args.health_subject,
        consumer_name=args.consumer_name,
        service_id=args.service_id,
        run_id=args.run_id or f"run-m2-cli",
        weights_path=Path(args.weights),
        conf_threshold=args.conf_threshold,
        device=args.device,
        checkpoint_path=Path(args.checkpoint_file),
        verify_checksums=args.verify_checksums,
        roi_zone=args.roi_zone,
        health_interval=args.health_interval,
        log_level=args.log_level,
    )

    adapter = Module2Adapter(config=config)

    print("=" * 65)
    print("MODULE 6: MODULE 2 (UNIT AI) NATS INTEGRATION ADAPTER")
    print("=" * 65)
    print(f"NATS URL         : {config.nats_url}")
    print(f"Stream Name      : {config.stream_name}")
    print(f"Input Subject    : {config.input_subject}")
    print(f"Output Subject   : {config.output_subject}")
    print(f"Health Subject   : {config.health_subject}")
    print(f"Consumer Name    : {config.consumer_name}")
    print(f"Model ID         : {adapter.detector.model_id}")
    print(f"Model Weights    : {adapter._resolved_weights_path}")
    print(f"Model Hash       : {adapter.detector.model_hash}")
    print(f"Checkpoint Path  : {config.checkpoint_path}")
    print(f"Mode             : {'Continuous Consumer' if args.continuous else 'Batch Process'}")
    print("=" * 65)

    try:
        await adapter.connect_and_prepare()
    except Exception as exc:
        print(f"[!] Error connecting to NATS bus at {config.nats_url}: {exc}")
        print("[!] Ensure NATS server is running: python scripts/manage_native_nats.py start")
        return 1

    if args.continuous:
        print("[*] Starting continuous subscription and health heartbeat (Ctrl+C to exit)...")
        loop = asyncio.get_running_loop()

        def _signal_handler():
            print("\n[*] Shutdown signal received. Stopping adapter...")
            adapter.stop()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                loop.add_signal_handler(sig, _signal_handler)
            except NotImplementedError:
                # Windows signal support limitation
                pass

        try:
            await adapter.run_continuous()
        except (KeyboardInterrupt, asyncio.CancelledError):
            print("\n[*] Interrupted by user.")
        finally:
            await adapter.close()
        return 0

    else:
        print(f"[*] Processing single batch (batch size: {args.batch_size})...")
        try:
            events = await adapter.process_batch(batch_size=args.batch_size, timeout=args.timeout)
            print("-" * 65)
            print("BATCH PROCESSING COMPLETE:")
            print(f"  Processed Frames      : {adapter.telemetry.processed_frames}")
            print(f"  Published UnitEvents  : {len(events)}")
            print(f"  Duplicates Skipped    : {adapter.telemetry.duplicate_frames_skipped}")
            print(f"  Security Rejections   : {adapter.telemetry.rejected_unauthorized}")
            print(f"  Latency p50 / p95     : {adapter.telemetry.latency_p50_ms:.1f}ms / {adapter.telemetry.latency_p95_ms:.1f}ms")
            print("-" * 65)
        finally:
            await adapter.close()
        return 0


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Module 2 (Unit AI) to Module 6 NATS Integration Adapter"
    )
    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--continuous",
        action="store_true",
        default=True,
        help="Run continuous event-driven consumer loop (default: True)",
    )
    mode_group.add_argument(
        "--once",
        dest="continuous",
        action="store_false",
        help="Fetch and process a single batch of pending messages then exit",
    )

    parser.add_argument(
        "--nats-url",
        default=DEFAULT_NATS_URL,
        help=f"NATS connection URL (default: {DEFAULT_NATS_URL})",
    )
    parser.add_argument(
        "--stream-name",
        default=DEFAULT_STREAM_NAME,
        help=f"NATS JetStream stream name (default: {DEFAULT_STREAM_NAME})",
    )
    parser.add_argument(
        "--input-subject",
        default="hev.v1.source.frame",
        help="Subject for incoming SourceFrame envelopes (default: hev.v1.source.frame)",
    )
    parser.add_argument(
        "--output-subject",
        default="hev.v1.unit.event",
        help="Subject for outgoing UnitEvent envelopes (default: hev.v1.unit.event)",
    )
    parser.add_argument(
        "--health-subject",
        default="hev.v1.service.health",
        help="Subject for ServiceHealth envelopes (default: hev.v1.service.health)",
    )
    parser.add_argument(
        "--consumer-name",
        default="module2_unit_ai_processor",
        help="Durable consumer identifier (default: module2_unit_ai_processor)",
    )
    parser.add_argument(
        "--service-id",
        default="module2-unit-ai",
        help="Service identifier for health reporting (default: module2-unit-ai)",
    )
    parser.add_argument(
        "--weights",
        default=str(DEFAULT_WEIGHTS_PATH),
        help=f"YOLOv8 weights path (default: {DEFAULT_WEIGHTS_PATH})",
    )
    parser.add_argument(
        "--conf-threshold",
        type=float,
        default=0.35,
        help="Confidence threshold for object detection (default: 0.35)",
    )
    parser.add_argument(
        "--device",
        default="cpu",
        help="Compute device: 'cpu' or 'cuda' (default: cpu)",
    )
    parser.add_argument(
        "--checkpoint-file",
        default=str(DEFAULT_CHECKPOINT_PATH),
        help=f"Path to checkpoint JSON file (default: {DEFAULT_CHECKPOINT_PATH})",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Number of messages to pull in single-batch mode (default: 10)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=3.0,
        help="Timeout in seconds for pulling batch (default: 3.0)",
    )
    parser.add_argument(
        "--health-interval",
        type=float,
        default=10.0,
        help="Heartbeat interval in seconds (default: 10.0)",
    )
    parser.add_argument(
        "--verify-checksums",
        action="store_true",
        help="Verify frame SHA-256 checksums before inference",
    )
    parser.add_argument(
        "--roi-zone",
        default=None,
        help="Restricted zone bounding box 'xmin,ymin,xmax,ymax'",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Operational run identifier for message envelopes",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )

    args = parser.parse_args()
    setup_logging(args.log_level)
    sys.exit(asyncio.run(async_main(args)))


if __name__ == "__main__":
    main()
