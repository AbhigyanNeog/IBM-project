#!/usr/bin/env python3
"""Module 1 - Trusted Ingestion & Replay Service Runner.

Provides a standard one-command startup for Module 1.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Ensure src/ is on sys.path
SRC_DIR = Path(__file__).resolve().parent / "src"
if str(SRC_DIR) not in sys.path:
    sys.path.insert(0, str(SRC_DIR))

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Start Module 1 Trusted Ingestion Service")
    parser.add_argument(
        "--host",
        default=os.environ.get("MODULE1_HOST", "127.0.0.1"),
        help="Host interface (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MODULE1_PORT", "8001")),
        help="Port number (default: 8001)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reloading on code changes",
    )
    args = parser.parse_args()

    print("=" * 65)
    print("  NEXORA: MODULE 1 (DATA ACQUISITION & TRUSTED INGESTION)")
    print(f"  Service Address : http://{args.host}:{args.port}")
    print(f"  Health Endpoint : http://{args.host}:{args.port}/health")
    print(f"  Camera Capture  : http://{args.host}:{args.port}/")
    print(f"  API Docs        : http://{args.host}:{args.port}/docs")
    print("=" * 65)

    uvicorn.run("module1.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()

