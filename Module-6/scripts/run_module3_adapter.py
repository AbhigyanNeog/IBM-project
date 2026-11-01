#!/usr/bin/env python3
"""CLI Runner for Module 3 Integration Adapter.

Subscribes to UnitEvent messages and SourceHealth updates over NATS JetStream,
executes Module 3's real Domain Fusion and Explainable Risk pipeline, and publishes
contract-validated DomainAlert envelopes to NATS JetStream.

Usage:
    # Continuous background consumer (recommended for live operations):
    python scripts/run_module3_adapter.py --continuous

    # Single-batch pass (process pending events and exit):
    python scripts/run_module3_adapter.py --once --batch-size 10

    # Custom confidence threshold and checkpoint path:
    python scripts/run_module3_adapter.py --min-confidence 0.40 --log-level DEBUG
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

from module6.adapters.module3_adapter import (
    DEFAULT_CHECKPOINT_PATH,
    Module3Adapter,
    Module3AdapterConfig,
)
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


async def async_main(args: argparse.Namespace) -> int:
    config = Module3AdapterConfig(
        nats_url=args.nats_url,
        stream_name=args.stream_name,
        input_subject_unit_event=args.input_unit_event,
        input_subject_source_health=args.input_source_health,
        output_subject=args.output_subject,
        health_subject=args.health_subject,
        consumer_name_unit_event=args.consumer_name,
        service_id=args.service_id,
        run_id=args.run_id or "run-m3-cli",
        checkpoint_path=Path(args.checkpoint_file),
        min_confidence_to_alert=args.min_confidence,
        health_interval=args.health_interval,
        log_level=args.log_level,
    )

    adapter = Module3Adapter(config=config)

    print("=" * 65)
    print("MODULE 6: MODULE 3 (DOMAIN FUSION) NATS INTEGRATION ADAPTER")
    print("=" * 65)
    print(f"NATS URL         : {config.nats_url}")
    print(f"Stream Name      : {config.stream_name}")
    print(f"UnitEvent Subj   : {config.input_subject_unit_event}")
    print(f"SourceHealth Subj: {config.input_subject_source_health}")
    print(f"Output Subject   : {config.output_subject}")
    print(f"Health Subject   : {config.health_subject}")
    print(f"Consumer Name    : {config.consumer_name_unit_event}")
    print(f"Service ID       : {config.service_id}")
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
            except (NotImplementedError, RuntimeError):
                pass  # Windows signal handler limitations

        try:
            await adapter.run_continuous()
        except (KeyboardInterrupt, asyncio.CancelledError):
            print("\n[*] Interrupted by user.")
        finally:
            await adapter.close()
    else:
        print(f"[*] Fetching up to {args.batch_size} pending UnitEvents (timeout: {args.timeout}s)...")
        try:
            produced = await adapter.process_batch_unit_events(
                batch_size=args.batch_size, timeout=args.timeout
            )
            print(f"[+] Processed batch: {len(produced)} DomainAlerts published.")
        except Exception as exc:
            print(f"[!] Batch processing error: {exc}")
            return 1
        finally:
            await adapter.close()

    t = adapter.telemetry
    print("\n" + "=" * 65)
    print("ADAPTER EXECUTION SUMMARY")
    print("=" * 65)
    print(f"Processed UnitEvents       : {t.processed_unit_events}")
    print(f"Processed SourceHealth     : {t.processed_source_health}")
    print(f"Published DomainAlerts     : {t.published_domain_alerts}")
    print(f"Downgraded DomainAlerts    : {t.downgraded_domain_alerts}")
    print(f"Filtered Low Confidence    : {t.filtered_low_confidence}")
    print(f"Duplicate Events Skipped   : {t.duplicate_events_skipped}")
    print(f"Malformed Messages         : {t.malformed_messages}")
    print(f"Publish Errors             : {t.publish_errors}")
    print(f"Latency P50                : {t.latency_p50_ms} ms")
    print(f"Latency P95                : {t.latency_p95_ms} ms")
    print(f"Throughput                 : {t.throughput_eps} events/sec")
    print(f"Uptime                     : {t.uptime_seconds}s")
    print("=" * 65)
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run Module 3 Domain Fusion NATS Integration Adapter"
    )
    parser.add_argument(
        "--nats-url",
        default=DEFAULT_NATS_URL,
        help=f"NATS server URL (default: {DEFAULT_NATS_URL})",
    )
    parser.add_argument(
        "--stream-name",
        default=DEFAULT_STREAM_NAME,
        help=f"JetStream stream name (default: {DEFAULT_STREAM_NAME})",
    )
    parser.add_argument(
        "--input-unit-event",
        default="hev.v1.unit.event",
        help="Input subject for UnitEvent messages (default: hev.v1.unit.event)",
    )
    parser.add_argument(
        "--input-source-health",
        default="hev.v1.source.health",
        help="Input subject for SourceHealth messages (default: hev.v1.source.health)",
    )
    parser.add_argument(
        "--output-subject",
        default="hev.v1.domain.alert",
        help="Output subject for DomainAlert messages (default: hev.v1.domain.alert)",
    )
    parser.add_argument(
        "--health-subject",
        default="hev.v1.service.health",
        help="Subject for ServiceHealth telemetry (default: hev.v1.service.health)",
    )
    parser.add_argument(
        "--consumer-name",
        default="module3_domain_fusion_processor",
        help="Durable consumer name for JetStream subscription",
    )
    parser.add_argument(
        "--service-id",
        default="services/domain-fusion",
        help="Service ID for health telemetry (default: services/domain-fusion)",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Custom run identifier for envelope tracking",
    )
    parser.add_argument(
        "--checkpoint-file",
        default=str(DEFAULT_CHECKPOINT_PATH),
        help=f"Path to JSON checkpoint file (default: {DEFAULT_CHECKPOINT_PATH})",
    )
    parser.add_argument(
        "--min-confidence",
        type=float,
        default=None,
        help="Override minimum confidence to generate a domain alert",
    )
    parser.add_argument(
        "--health-interval",
        type=float,
        default=10.0,
        help="Interval in seconds between ServiceHealth heartbeats (default: 10.0)",
    )
    parser.add_argument(
        "--continuous",
        action="store_true",
        default=False,
        help="Run continuously as a real-time event subscriber",
    )
    parser.add_argument(
        "--once",
        dest="continuous",
        action="store_false",
        help="Run once over a single batch of messages and exit",
    )
    parser.add_argument(
        "--batch-size",
        type=int,
        default=10,
        help="Maximum batch size when running in pull/batch mode (default: 10)",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=5.0,
        help="Pull fetch timeout in seconds for batch mode (default: 5.0)",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging verbosity (default: INFO)",
    )

    args = parser.parse_args()
    setup_logging(args.log_level)
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    sys.exit(main())
