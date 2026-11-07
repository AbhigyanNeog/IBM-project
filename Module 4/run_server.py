#!/usr/bin/env python3
"""Module 4 - Central AI & Human Approval Service Runner.

Provides a standard one-command startup for Module 4 HTTP service on Port 8004,
consistent with the service runner conventions of Modules 1–3.
"""
from __future__ import annotations

import argparse
import logging
import os
import signal
import sys
import threading
import time
from pathlib import Path

# Ensure Module 4 root directory is on sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

from services.approval.auth import ConfigurableAuthorizationPolicy, RolePermission
from services.approval.runner import ApprovalHttpServer, ApprovalServiceRunner, Module3RestClient
from services.approval.service import ApprovalService
from services.approval.storage import SQLiteApprovalStorage

logger = logging.getLogger("module4.runner")


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Start Module 4 Central AI & Human Approval Service"
    )
    parser.add_argument(
        "--host",
        default=os.environ.get("MODULE4_HOST", "127.0.0.1"),
        help="Host interface to bind (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MODULE4_PORT", "8004")),
        help="Port number to listen on (default: 8004)",
    )
    parser.add_argument(
        "--db-path",
        default=os.environ.get("MODULE4_DB_PATH", "data/approval_service.db"),
        help="Path to SQLite audit & state database (default: data/approval_service.db)",
    )
    parser.add_argument(
        "--module3-url",
        default=os.environ.get("MODULE3_URL", "http://localhost:8003"),
        help="Base URL for Module 3 Domain Fusion Service (default: http://localhost:8003)",
    )
    parser.add_argument(
        "--api-token",
        default=os.environ.get("MODULE4_API_KEY") or os.environ.get("MODULE4_BEARER_TOKEN"),
        help="Bearer token for API authorization (optional)",
    )
    parser.add_argument(
        "--protect-reads",
        action="store_true",
        default=os.environ.get("MODULE4_PROTECT_READS", "").lower() in {"1", "true", "yes"},
        help="Require Bearer authentication on read endpoints",
    )
    parser.add_argument(
        "--log-level",
        default=os.environ.get("LOG_LEVEL", "INFO").upper(),
        choices=["DEBUG", "INFO", "WARNING", "ERROR"],
        help="Logging level (default: INFO)",
    )
    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level, logging.INFO),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    # Resolve database directory relative to BASE_DIR if relative
    db_path = Path(args.db_path)
    if not db_path.is_absolute():
        db_path = BASE_DIR / db_path
    db_path.parent.mkdir(parents=True, exist_ok=True)

    # Initialize persistence, authorization policy, and core approval service
    storage = SQLiteApprovalStorage(db_path=str(db_path))
    auth_policy = ConfigurableAuthorizationPolicy(
        role_permissions={
            "SECURITY_SUPERVISOR": RolePermission(can_approve=True, can_reject=True),
            "COMMAND_DIRECTOR": RolePermission(can_approve=True, can_reject=True),
            "COMMANDER": RolePermission(can_approve=True, can_reject=True),
            "SUPERVISOR": RolePermission(can_approve=True, can_reject=True),
            "DUTY_OFFICER": RolePermission(can_approve=True, can_reject=True),
            "AUTHORIZED_OPERATOR": RolePermission(can_approve=True, can_reject=True),
            "OPERATOR": RolePermission(can_approve=True, can_reject=True),
            "READ_ONLY_OBSERVER": RolePermission(can_approve=False, can_reject=False),
        },
        default_allow=False,
    )
    service = ApprovalService(storage=storage, auth_policy=auth_policy)
    module3_client = Module3RestClient(base_url=args.module3_url)
    runner = ApprovalServiceRunner(service=service, module3_client=module3_client)

    server = ApprovalHttpServer(
        runner=runner,
        host=args.host,
        port=args.port,
        api_token=args.api_token,
        protect_reads=args.protect_reads,
    )

    print("=" * 70)
    print("  HIERARCHICAL AI: MODULE 4 (CENTRAL AI & HUMAN APPROVAL SERVICE)")
    print(f"  Service Address  : http://{args.host}:{args.port}")
    print(f"  Health Endpoint  : http://{args.host}:{args.port}/health")
    print(f"  COP Endpoint     : http://{args.host}:{args.port}/cop")
    print(f"  Decisions API    : http://{args.host}:{args.port}/decisions")
    print(f"  Storage Backend  : {db_path} (SQLite WAL Mode)")
    print(f"  Module 3 Client  : {args.module3_url}")
    print("  Non-Execution    : STRICTLY ENFORCED (Proposals & Validation Only)")
    print("=" * 70)

    server.start()
    logger.info(f"Module 4 server running on http://{args.host}:{args.port}")

    shutdown_event = threading.Event()

    def handle_signal(sig, frame):
        shutdown_event.set()

    signal.signal(signal.SIGINT, handle_signal)
    if hasattr(signal, "SIGTERM"):
        signal.signal(signal.SIGTERM, handle_signal)

    try:
        while not shutdown_event.is_set():
            time.sleep(0.5)
    except KeyboardInterrupt:
        pass
    finally:
        print("\nShutting down Module 4 Approval Service...")
        server.stop()
        storage.close()
        print("Module 4 Approval Service terminated cleanly.")


if __name__ == "__main__":
    main()

