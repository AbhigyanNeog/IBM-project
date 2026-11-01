#!/usr/bin/env python3
"""CLI Runner for Module 4 (Approval Service / Central AI) Integration Adapter.

Subscribes to:
  - 'hev.v1.domain.alert': Generates and publishes Recommendation proposals.
  - 'hev.v1.approval.decision': Validates operator decisions, logs to tamper-evident
    audit ledger, and emits DecisionStatus.
Publishes:
  - 'hev.v1.recommendation' (producer: 'Module 4')
  - 'hev.v1.decision.status' (producer: 'Module 4')
  - 'hev.v1.service.health' (producer: 'Module 4')

Usage:
    # Run continuous event-driven processor:
    python scripts/run_module4_adapter.py --continuous

    # Custom log level and NATS URL:
    python scripts/run_module4_adapter.py --nats-url nats://localhost:4222 --log-level DEBUG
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

from module6.adapters.module4_adapter import (
    DEFAULT_CHECKPOINT_PATH,
    Module4Adapter,
    Module4AdapterConfig,
)
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME


def setup_logging(level: str = "INFO") -> None:
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )


async def async_main(args: argparse.Namespace) -> int:
    config = Module4AdapterConfig(
        nats_url=args.nats_url,
        stream_name=args.stream_name,
        input_subject_domain_alert=args.input_domain_alert,
        input_subject_approval_decision=args.input_approval_decision,
        output_subject_recommendation=args.output_recommendation,
        output_subject_decision_status=args.output_decision_status,
        health_subject=args.health_subject,
        consumer_name_da=args.consumer_da,
        consumer_name_ad=args.consumer_ad,
        service_id=args.service_id,
        run_id=args.run_id or "run-m4-cli",
        checkpoint_path=Path(args.checkpoint_file),
        health_interval=args.health_interval,
        log_level=args.log_level,
    )

    adapter = Module4Adapter(config=config)

    stop_event = asyncio.Event()

    def _sig_handler() -> None:
        logging.info("Received termination signal. Stopping Module 4 adapter...")
        stop_event.set()

    loop = asyncio.get_running_loop()
    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, _sig_handler)
        except (NotImplementedError, AttributeError):
            # Windows signal handler fallback
            pass

    try:
        logging.info("Starting Module 4 Approval Service Adapter...")
        await adapter.start_consumer()
        logging.info("Module 4 Adapter running. Listening on JetStream...")

        if args.continuous:
            while not stop_event.is_set():
                await asyncio.sleep(1.0)
        else:
            # Run for a default interval or until stopped
            await asyncio.sleep(5.0)

    except KeyboardInterrupt:
        logging.info("Interrupted by user.")
    finally:
        logging.info("Shutting down Module 4 Adapter...")
        await adapter.close()
        t = adapter.telemetry
        logging.info("Final Telemetry: %s", t.to_dict())

    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run the Module 4 (Approval Service) Integration Adapter."
    )
    parser.add_argument(
        "--continuous",
        action="store_true",
        default=True,
        help="Run continuously as background daemon.",
    )
    parser.add_argument(
        "--nats-url",
        default=DEFAULT_NATS_URL,
        help=f"NATS server URL (default: {DEFAULT_NATS_URL})",
    )
    parser.add_argument(
        "--stream-name",
        default=DEFAULT_STREAM_NAME,
        help=f"NATS JetStream stream (default: {DEFAULT_STREAM_NAME})",
    )
    parser.add_argument(
        "--input-domain-alert",
        default="hev.v1.domain.alert",
        help="Subject for incoming DomainAlert messages.",
    )
    parser.add_argument(
        "--input-approval-decision",
        default="hev.v1.approval.decision",
        help="Subject for incoming ApprovalDecision messages.",
    )
    parser.add_argument(
        "--output-recommendation",
        default="hev.v1.recommendation",
        help="Subject for outgoing Recommendation messages.",
    )
    parser.add_argument(
        "--output-decision-status",
        default="hev.v1.decision.status",
        help="Subject for outgoing DecisionStatus messages.",
    )
    parser.add_argument(
        "--health-subject",
        default="hev.v1.service.health",
        help="Subject for ServiceHealth telemetry.",
    )
    parser.add_argument(
        "--consumer-da",
        default="module4_approval_processor_da",
        help="Durable consumer name for DomainAlert stream.",
    )
    parser.add_argument(
        "--consumer-ad",
        default="module4_approval_processor_ad",
        help="Durable consumer name for ApprovalDecision stream.",
    )
    parser.add_argument(
        "--service-id",
        default="services/approval-service",
        help="Service ID reported in telemetry.",
    )
    parser.add_argument(
        "--run-id",
        default=None,
        help="Mission / run ID for end-to-end tracing.",
    )
    parser.add_argument(
        "--checkpoint-file",
        default=str(DEFAULT_CHECKPOINT_PATH),
        help=f"Path to JSON checkpoint file (default: {DEFAULT_CHECKPOINT_PATH})",
    )
    parser.add_argument(
        "--health-interval",
        type=float,
        default=10.0,
        help="ServiceHealth publication heartbeat interval in seconds.",
    )
    parser.add_argument(
        "--log-level",
        default="INFO",
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level.",
    )

    args = parser.parse_args()
    setup_logging(args.log_level)
    return asyncio.run(async_main(args))


if __name__ == "__main__":
    sys.exit(main())
