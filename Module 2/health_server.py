"""
Health Server and Monitoring Endpoint for Module 2 (Unit AI).

Per the specification:
"Every module must expose one documented local start command, one health endpoint
and one command that runs its contract tests."

Endpoints:
- GET /health: Returns current service health status, model info, and version.
- GET /metrics: Returns latest benchmark latency percentiles and throughput.
- GET /health/history: Returns recorded ServiceHealth event records.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path
from typing import Optional

from detector import UnitDetector
from schemas import SCHEMA_VERSION

BASE_DIR = Path(__file__).resolve().parent
METRICS_DIR = BASE_DIR / "data" / "metrics"
HEALTH_DIR = BASE_DIR / "data" / "health"

START_TIME = time.time()


class HealthRequestHandler(BaseHTTPRequestHandler):
    def _send_json(self, data: dict, status_code: int = 200):
        body = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(status_code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        if self.path in ("/", "/health"):
            det = UnitDetector()
            uptime = round(time.time() - START_TIME, 1)
            response = {
                "service_id": "module2-unit-ai",
                "state": "healthy",
                "schema_version": SCHEMA_VERSION,
                "uptime_seconds": uptime,
                "detector": {
                    "model_id": det.model_id,
                    "model_hash": det.model_hash,
                    "device": det.device,
                },
                "approved_classes": ["box", "bag", "bottle", "chair", "lab_equipment"],
                "surveillance_restricted": True,
                "face_recognition_disabled": True,
            }
            self._send_json(response)

        elif self.path == "/metrics":
            eval_file = METRICS_DIR / "evaluation_report.json"
            if eval_file.exists():
                data = json.loads(eval_file.read_text(encoding="utf-8"))
                self._send_json(data)
            else:
                self._send_json({"error": "No metrics report generated yet. Run evaluate.py first."}, 404)

        elif self.path == "/health/history":
            history = []
            if HEALTH_DIR.exists():
                for f in sorted(HEALTH_DIR.glob("*.jsonl")):
                    for line in f.read_text(encoding="utf-8").splitlines():
                        if line.strip():
                            history.append(json.loads(line))
            self._send_json({"history_count": len(history), "events": history[-50:]})

        else:
            self._send_json({"error": "Not Found", "available_endpoints": ["/health", "/metrics", "/health/history"]}, 404)

    def log_message(self, format, *args):
        # Suppress noisy standard request logs
        return


def run_health_server(port: int = 8002):
    server = HTTPServer(("127.0.0.1", port), HealthRequestHandler)
    print(f"[Module 2 Health Server] Listening on http://127.0.0.1:{port}/health")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down health server.")
        server.server_close()


def check_health_cli(port: int = 8002):
    import urllib.request
    url = f"http://127.0.0.1:{port}/health"
    try:
        with urllib.request.urlopen(url, timeout=3) as resp:
            data = json.loads(resp.read().decode())
            print(f"Health Status: {data.get('state')} (Uptime: {data.get('uptime_seconds')}s)")
            print(json.dumps(data, indent=2))
            return 0
    except Exception as e:
        print(f"Health check failed against {url}: {e}")
        return 1


def main():
    parser = argparse.ArgumentParser(description="Module 2 Health Monitoring Server.")
    parser.add_argument("--port", type=int, default=8002, help="Port to listen on (default 8002)")
    parser.add_argument("--check", action="store_true", help="Check running health endpoint via CLI")
    args = parser.parse_args()

    if args.check:
        sys.exit(check_health_cli(args.port))
    else:
        run_health_server(args.port)


if __name__ == "__main__":
    main()
