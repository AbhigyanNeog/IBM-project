"""Run Module 6 Dedicated API Gateway and NEXORA Operations Dashboard.

Launches the unified REST & Server-Sent Events API Gateway connected to
NATS JetStream and hosts the NEXORA single page application.

Usage:
    python Module-6/scripts/run_gateway.py [--host 127.0.0.1] [--port 5000] [--nats-url nats://127.0.0.1:4222] [--no-nats]
"""

import argparse
import logging
from pathlib import Path
import sys
import uvicorn

# Ensure module6 is importable
SCRIPT_DIR = Path(__file__).resolve().parent
candidates = [
    SCRIPT_DIR.parent / "src",
    SCRIPT_DIR.parent.parent / "Module-6" / "src",
]
for candidate in candidates:
    if candidate.exists() and str(candidate) not in sys.path:
        sys.path.insert(0, str(candidate))

from module6.gateway import ApiGateway, create_app
from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME


def main() -> int:
    parser = argparse.ArgumentParser(description="Module 6 Dedicated API Gateway & NEXORA Dashboard")
    parser.add_argument("--host", default="127.0.0.1", help="Host interface to bind (default: 127.0.0.1)")
    parser.add_argument("--port", type=int, default=5000, help="Port to listen on (default: 5000)")
    parser.add_argument("--nats-url", default=DEFAULT_NATS_URL, help=f"NATS URL (default: {DEFAULT_NATS_URL})")
    parser.add_argument("--stream", default=DEFAULT_STREAM_NAME, help=f"JetStream stream name (default: {DEFAULT_STREAM_NAME})")
    parser.add_argument("--no-nats", action="store_true", help="Disable NATS connectivity (standalone REST/static mode)")
    parser.add_argument("--log-level", default="info", choices=["debug", "info", "warning", "error"], help="Logging level")

    args = parser.parse_args()

    logging.basicConfig(
        level=getattr(logging, args.log_level.upper()),
        format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
    )

    gateway = ApiGateway(
        nats_url=args.nats_url,
        stream_name=args.stream,
        enable_nats=not args.no_nats,
    )
    app = create_app(gateway=gateway)

    print("=" * 65)
    print("NEXORA — MODULE 6 INTEGRATION API GATEWAY")
    print("=" * 65)
    print(f"HTTP Server : http://{args.host}:{args.port}/")
    print(f"Probes      : http://{args.host}:{args.port}/health, /ready")
    print(f"Overview API: http://{args.host}:{args.port}/api/overview")
    print(f"Datasets API: http://{args.host}:{args.port}/api/datasets")
    print(f"SSE Stream  : http://{args.host}:{args.port}/api/stream")
    print(f"NATS Status : {'DISABLED (--no-nats)' if args.no_nats else args.nats_url}")
    print("=" * 65)

    uvicorn.run(
        app,
        host=args.host,
        port=args.port,
        log_level=args.log_level.lower(),
        access_log=False,
    )
    return 0


if __name__ == "__main__":
    sys.exit(main())
