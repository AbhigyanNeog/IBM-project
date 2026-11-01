#!/usr/bin/env python3
"""Module 3 - Domain Fusion and Explainable Risk Service Runner.

Provides a standard one-command startup for Module 3 FastAPI microservice.
"""
from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

# Ensure Module 3 directory is on sys.path
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import uvicorn
from src.config import config


def main():
    parser = argparse.ArgumentParser(description="Start Module 3 Domain Fusion Service")
    parser.add_argument(
        "--host",
        default=os.environ.get("MODULE3_HOST", config.api_host),
        help=f"Host interface (default: {config.api_host})",
    )
    parser.add_argument(
        "--port",
        type=int,
        default=int(os.environ.get("MODULE3_PORT", str(config.api_port))),
        help=f"Port number (default: {config.api_port})",
    )
    parser.add_argument(
        "--reload",
        action="store_true",
        help="Enable auto-reloading on code changes",
    )
    args = parser.parse_args()

    print("=" * 65)
    print("  NEXORA: MODULE 3 (DOMAIN FUSION & EXPLAINABLE RISK)")
    print(f"  Service Address : http://{args.host}:{args.port}")
    print(f"  Health Endpoint : http://{args.host}:{args.port}/health")
    print(f"  Dataset Status  : http://{args.host}:{args.port}/datasets/status")
    print(f"  OSM Zones Query : http://{args.host}:{args.port}/osm/zones")
    print(f"  API Docs        : http://{args.host}:{args.port}/docs")
    print("=" * 65)

    uvicorn.run("src.main:app", host=args.host, port=args.port, reload=args.reload)


if __name__ == "__main__":
    main()

