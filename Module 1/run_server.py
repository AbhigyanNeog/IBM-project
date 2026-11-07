#!/usr/bin/env python3
"""Module 1 - Trusted Ingestion & Replay Service Runner.

Provides standard one-command startup for Module 1, featuring:
  - Dual Server Mode (HTTP on port 8001 + HTTPS on port 8443 by default)
  - Automatic X.509 v3 self-signed certificate generation with LAN IP SAN extensions
  - Non-blocking concurrent execution via asyncio
  - Zero disruption to internal container microservices or mobile camera clients
"""
from __future__ import annotations

import argparse
import asyncio
import logging
import os
import signal
import sys
from pathlib import Path

# Ensure src/ is on sys.path
SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import uvicorn
from module1.main import get_local_ip
from module1.ssl_cert import ensure_ssl_certificates

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(message)s")
logger = logging.getLogger("module1.runner")


async def run_dual_servers(
    host: str,
    http_port: int,
    ssl_port: int,
    ssl_certfile: str,
    ssl_keyfile: str,
    reload: bool = False,
) -> None:
    """Runs simultaneous HTTP and HTTPS servers in a single asyncio event loop."""
    config_http = uvicorn.Config(
        "module1.main:app",
        host=host,
        port=http_port,
        reload=reload,
        log_level="info",
    )
    config_https = uvicorn.Config(
        "module1.main:app",
        host=host,
        port=ssl_port,
        ssl_certfile=ssl_certfile,
        ssl_keyfile=ssl_keyfile,
        reload=False,  # reload is not compatible with multiple server configs
        log_level="info",
    )

    server_http = uvicorn.Server(config_http)
    server_https = uvicorn.Server(config_https)

    loop = asyncio.get_running_loop()

    def handle_exit(*_args):
        logger.info("Shutdown signal received; stopping Module 1 servers...")
        server_http.should_exit = True
        server_https.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            loop.add_signal_handler(sig, handle_exit)
        except (NotImplementedError, RuntimeError):
            # Windows or non-main thread fallback
            pass

    try:
        await asyncio.gather(server_http.serve(), server_https.serve())
    except (asyncio.CancelledError, KeyboardInterrupt):
        logger.info("Module 1 servers stopped cleanly.")


def main():
    parser = argparse.ArgumentParser(description="Start Module 1 Trusted Ingestion Service")
    parser.add_argument(
        "--host",
        default=os.environ.get("MODULE1_HOST", "0.0.0.0"),
        help="Host interface (default: 0.0.0.0)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MODULE1_PORT", "8001")),
        help="Primary HTTP port number (default: 8001)",
    )
    parser.add_argument(
        "--ssl-port",
        type=int,
        default=int(os.environ.get("MODULE1_SSL_PORT", "8443")),
        help="Secure HTTPS port number for mobile camera streaming (default: 8443)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reloading on code changes (HTTP single server only)",
    )
    parser.add_argument(
        "--ssl",
        action="store_true",
        help="Enable HTTPS mode (enabled by default in dual server mode)",
    )
    parser.add_argument(
        "--ssl-only",
        action="store_true",
        help="Run ONLY HTTPS on --port (disables dual HTTP/HTTPS mode)",
    )
    parser.add_argument(
        "--no-ssl",
        action="store_true",
        help="Disable HTTPS server entirely; run HTTP only on --port",
    )
    parser.add_argument(
        "--ssl-cert",
        default=None,
        help="Custom path to SSL certificate file (default: data/certs/cert.pem)",
    )
    parser.add_argument(
        "--ssl-key",
        default=None,
        help="Custom path to SSL private key file (default: data/certs/key.pem)",
    )
    args = parser.parse_args()

    local_ip = get_local_ip()

    # Determine SSL configuration
    ssl_certfile = None
    ssl_keyfile = None
    enable_ssl = not args.no_ssl

    if enable_ssl:
        try:
            ssl_certfile, ssl_keyfile = ensure_ssl_certificates(
                cert_path=args.ssl_cert,
                key_path=args.ssl_key,
                target_ip=local_ip,
            )
        except Exception as exc:
            logger.error("Failed to prepare SSL certificates: %s", exc)
            if args.ssl_only:
                sys.exit(1)
            enable_ssl = False

    print("=" * 76)
    print("  NEXORA: MODULE 1 (LIVE MULTI-CAMERA ACQUISITION & SECURE MOBILE STREAMING)")
    print(f"  Host Interface       : {args.host}")
    print(f"  Primary HTTP Port    : {args.port}")
    if enable_ssl:
        print(f"  Secure HTTPS Port    : {args.port if args.ssl_only else args.ssl_port}")
        print(f"  SSL Certificate SAN  : IP:{local_ip}, IP:127.0.0.1, DNS:localhost, DNS:module1")
    print("-" * 76)
    print(f"  [Internal HTTP] C2 Console     : http://{local_ip}:{args.port}/console")
    print(f"  [Internal HTTP] Health Check   : http://{args.host}:{args.port}/health")
    if enable_ssl:
        phone_port = args.port if args.ssl_only else args.ssl_port
        print(f"  [Secure HTTPS] Smartphone 1    : https://{local_ip}:{phone_port}/camera?source_id=phone-cam-01")
        print(f"  [Secure HTTPS] Smartphone 2    : https://{local_ip}:{phone_port}/camera?source_id=phone-cam-02")
        print(f"  [Secure HTTPS] Cert Instructions: Tap 'Advanced' -> 'Proceed to {local_ip}' on phone")
    else:
        print(f"  [Fallback HTTP] Smartphone 1   : http://{local_ip}:{args.port}/camera?source_id=phone-cam-01")
        print(f"  [Fallback HTTP] Smartphone 2   : http://{local_ip}:{args.port}/camera?source_id=phone-cam-02")
    print("=" * 76)

    # 1. Single Server HTTPS mode
    if args.ssl_only:
        uvicorn.run(
            "module1.main:app",
            host=args.host,
            port=args.port,
            ssl_certfile=ssl_certfile,
            ssl_keyfile=ssl_keyfile,
            reload=args.reload,
        )
    # 2. HTTP Only mode
    elif not enable_ssl:
        uvicorn.run(
            "module1.main:app",
            host=args.host,
            port=args.port,
            reload=args.reload,
        )
    # 3. Dual Server Mode (HTTP on args.port + HTTPS on args.ssl_port)
    else:
        try:
            asyncio.run(
                run_dual_servers(
                    host=args.host,
                    http_port=args.port,
                    ssl_port=args.ssl_port,
                    ssl_certfile=ssl_certfile,
                    ssl_keyfile=ssl_keyfile,
                    reload=args.reload,
                )
            )
        except KeyboardInterrupt:
            logger.info("Module 1 runner exited via keyboard interrupt.")


if __name__ == "__main__":
    main()
