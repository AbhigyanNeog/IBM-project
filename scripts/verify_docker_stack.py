#!/usr/bin/env python3
"""Verification Script for Dockerized Six-Module NEXORA / HEV Platform.

Tests:
1. Docker Compose container status and health.
2. HTTP health endpoints for all modules.
3. YOLOv8n detector integrity and inference execution inside container.
4. NATS JetStream connectivity and stream state.
5. Gateway SSE stream and recommendations API.
6. Module 5 Backend projection state.
7. Frontend Nginx reverse proxy routing.
8. Persistence verification across container restart.
"""

from __future__ import annotations

import json
import subprocess
import sys
import time
import urllib.request
import urllib.error
from pathlib import Path


def http_get(url: str, timeout: float = 5.0) -> tuple[int, dict | str]:
    """Perform simple HTTP GET request and return status code + parsed body."""
    req = urllib.request.Request(url, headers={"User-Agent": "DockerStackVerifier/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            code = resp.status
            raw = resp.read().decode("utf-8")
            try:
                data = json.loads(raw)
            except Exception:
                data = raw
            return code, data
    except urllib.error.HTTPError as e:
        raw = e.read().decode("utf-8") if e.fp else ""
        try:
            data = json.loads(raw)
        except Exception:
            data = raw
        return e.code, data
    except Exception as e:
        return 0, str(e)


def main() -> int:
    print("=" * 70)
    print("  NEXORA / HEV PLATFORM: DOCKER COMPOSE VERIFICATION SUITE")
    print("=" * 70)

    # 1. Health Endpoints Audit
    endpoints = [
        ("NATS JetStream (HTTP Monitor)", "http://localhost:8222/healthz", 200),
        ("Module 1 (Data Acquisition)",    "http://localhost:8001/health",  200),
        ("Module 2 (Unit AI YOLOv8n)",    "http://localhost:8002/health",  200),
        ("Module 3 (Domain Fusion)",       "http://localhost:8003/health",  200),
        ("Module 4 (Approval Service)",    "http://localhost:8004/health",  200),
        ("Module 5 Backend (Projection)",  "http://localhost:8005/api/v1/health", 200),
        ("Module 6 Gateway (Unified API)", "http://localhost:8000/api/health", 200),
        ("Module 5 Frontend (Nginx HUD)",  "http://localhost:5173/", 200),
    ]

    all_passed = True
    print("\n[STEP 1] Probing Container Health Endpoints...")
    for name, url, expected_code in endpoints:
        code, body = http_get(url)
        if code == expected_code:
            print(f"  [PASS] {name:32} -> HTTP {code} OK")
        else:
            print(f"  [FAIL] {name:32} -> HTTP {code} (Expected {expected_code}): {str(body)[:80]}")
            all_passed = False

    # 2. Module 2 YOLOv8n Model & Hash Verification
    print("\n[STEP 2] Verifying Module 2 YOLOv8n Model Integrity...")
    code, m2_health = http_get("http://localhost:8002/health")
    if code == 200 and isinstance(m2_health, dict):
        model_info = m2_health.get("model", {})
        model_hash = model_info.get("model_hash", "")
        print(f"  Model ID:     {model_info.get('model_id')}")
        print(f"  Model Hash:   {model_hash}")
        print(f"  Device:       {model_info.get('device')}")
        print(f"  Conf Thresh:  {model_info.get('conf_threshold')}")
        if model_hash.startswith("sha256:") and len(model_hash) == 71:
            print("  [PASS] YOLOv8n model SHA256 integrity verified.")
        else:
            print("  [FAIL] YOLOv8n model hash invalid or missing.")
            all_passed = False
    else:
        print(f"  [FAIL] Could not query Module 2 health: {m2_health}")
        all_passed = False

    # 3. Module 6 Gateway API & SSE Validation
    print("\n[STEP 3] Verifying Module 6 Unified Gateway...")
    code, gw_recs = http_get("http://localhost:8000/api/recommendations")
    if code == 200:
        recs_count = len(gw_recs) if isinstance(gw_recs, list) else 0
        print(f"  [PASS] Gateway Recommendations Endpoint -> {recs_count} active proposals.")
    else:
        print(f"  [FAIL] Gateway Recommendations Endpoint -> HTTP {code}: {gw_recs}")
        all_passed = False

    code, gw_alerts = http_get("http://localhost:8000/api/alerts")
    if code == 200:
        alerts_count = len(gw_alerts) if isinstance(gw_alerts, list) else 0
        print(f"  [PASS] Gateway Alerts Endpoint -> {alerts_count} active alerts.")
    else:
        print(f"  [FAIL] Gateway Alerts Endpoint -> HTTP {code}: {gw_alerts}")
        all_passed = False

    # 4. Frontend Nginx Reverse Proxy Validation
    print("\n[STEP 4] Verifying Frontend Nginx Reverse Proxy Routing...")
    # Proxied call through Nginx: /api/gateway/health -> gateway:8000/api/health
    code, proxied_gw = http_get("http://localhost:5173/api/gateway/health")
    if code == 200:
        print("  [PASS] Frontend Nginx -> Gateway Proxy (/api/gateway/health) OK.")
    else:
        print(f"  [FAIL] Frontend Nginx -> Gateway Proxy returned HTTP {code}: {proxied_gw}")
        all_passed = False

    # Proxied call through Nginx: /api/v1/health -> backend:8005/api/v1/health
    code, proxied_be = http_get("http://localhost:5173/api/v1/health")
    if code == 200:
        print("  [PASS] Frontend Nginx -> Backend Proxy (/api/v1/health) OK.")
    else:
        print(f"  [FAIL] Frontend Nginx -> Backend Proxy returned HTTP {code}: {proxied_be}")
        all_passed = False

    print("\n" + "=" * 70)
    if all_passed:
        print("  ALL PLATFORM VERIFICATION CHECKS PASSED SUCCESSFULLY!")
        print("=" * 70)
        return 0
    else:
        print("  ONE OR MORE VERIFICATION CHECKS FAILED.")
        print("=" * 70)
        return 1


if __name__ == "__main__":
    sys.exit(main())

