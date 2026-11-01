#!/usr/bin/env python3
"""Module 2 - Unit AI and Local Event Production Service Runner.

Provides a standard one-command startup for Module 2 FastAPI edge service.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Ensure Module 2 directory is on sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import uvicorn


def main():
    parser = argparse.ArgumentParser(description="Start Module 2 Unit AI Edge Service")
    parser.add_argument(
        "--host",
        default=os.environ.get("MODULE2_HOST", "127.0.0.1"),
        help="Host interface (default: 127.0.0.1)",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MODULE2_PORT", "8002")),
        help="Port number (default: 8002)",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reloading on code changes",
    )
    args = parser.parse_args()

    print("=" * 65)
    print("  NEXORA: MODULE 2 (UNIT AI & LOCAL EVENT PRODUCTION)")
    print(f"  Service Address : http://{args.host}:{args.port}")
    print(f"  Health Endpoint : http://{args.host}:{args.port}/health")
    print(f"  Detection API   : http://{args.host}:{args.port}/detect")
    print(f"  API Docs        : http://{args.host}:{args.port}/docs")
    print("=" * 65)

    uvicorn.run("app:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()

