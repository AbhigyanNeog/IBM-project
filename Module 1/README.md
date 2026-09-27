# IBM Module 1 — Data Acquisition and Trusted Ingestion

## 1. What Module 1 does

Module 1 is the local ingestion layer for the hierarchical AI research prototype. It handles:

- local camera and replay acquisition
- source registration and authorization
- input validation
- capture and receipt timestamps
- SHA-256 integrity checks
- duplicate and out-of-order detection
- trusted SourceFrame generation
- SourceHealth generation
- local storage and replay manifests
- simple metrics and recent event history

It does not perform object detection, AI reasoning, fusion, dashboards, maps, or NATS integration. Those belong to other modules.

## 2. Module boundary

Module 1 intentionally does NOT do:

- face recognition or personal surveillance
- object detection/tracking
- risk scoring or recommendation generation
- dashboards or operator maps
- NATS server deployment or cloud integration
- database-backed production systems

## 3. Architecture and data flow

```text
Camera / Replay
      |
      v
Source Registry --> Authorization Check --> Validation
      |                                          |
      v                                          v
Timestamp Handling --> Checksum --> Sequence / Duplicate / Order Validation
      |
      v
Frame Storage --> SourceFrame --> LocalPublisher --> Metrics + SourceHealth
```

## 4. Requirements

Python version:

- Python 3.12 or 3.14 is acceptable for this local MVP.

Packages used:

- FastAPI 0.141.1
- Uvicorn 0.54.0
- Pydantic 2.13.5
- Pytest 9.1.1
- Httpx 0.28.1
- OpenCV 5.0.0.93
- python-multipart 0.0.32

## 5. Windows PowerShell setup

```powershell
cd "C:\Users\jessi\OneDrive\Desktop\IBM-Module 1"

py -3.12 -m venv .venv

.\.venv\Scripts\Activate.ps1

python --version

pip install -r requirements.txt
```

## 6. Run the API

From the project root:

```powershell
$env:PYTHONPATH = "src"
python -m uvicorn module1.main:app --host 127.0.0.1 --port 8000 --reload
```

Then open:

- http://127.0.0.1:8000/health
- http://127.0.0.1:8000/
- http://127.0.0.1:8000/camera

## 7. Register a source

```powershell
$body = @{
  source_id = "replay-lab-01"
  type = "replay"
  owner = "module1"
  permitted_purpose = "controlled Module 1 replay testing"
  expected_location = "local-test-lab"
  enabled = $true
  retention = "test-only"
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/sources" -ContentType "application/json" -Body $body
```

## 8. Run replay

```powershell
$body = @{
  source_id = "replay-lab-01"
  replay_file = "data/replay"
  replay_rate = 1
} | ConvertTo-Json

Invoke-RestMethod -Method Post -Uri "http://127.0.0.1:8000/replay/start" -ContentType "application/json" -Body $body
```

## 9. Camera capture

Open:

```text
http://127.0.0.1:8000/
```

Then click Start Camera and allow browser permission. The page uses navigator.mediaDevices.getUserMedia() and sends JPEG frames to POST /ingest/frame at a local, controlled rate. This is a local MVP and should not be treated as a production deployment.

## 10. Run tests

```powershell
pytest -q
```

## 11. Metrics

```powershell
Invoke-RestMethod -Uri "http://127.0.0.1:8000/metrics"
```

## 12. SourceFrame schema

The SourceFrame contract is:

```json
{
  "event_id": "UUID",
  "source_id": "string",
  "captured_at": "UTC ISO-8601 timestamp",
  "received_at": "UTC ISO-8601 timestamp",
  "frame_ref": "string",
  "sequence": "integer",
  "checksum": "sha256:<64 lowercase hex chars>",
  "authorization_status": "string",
  "schema_version": "string"
}
```

Example:

```json
{
  "event_id": "8dfc6df8-2c21-4af5-9e0b-9b5e7ecb8ff9",
  "source_id": "replay-lab-01",
  "captured_at": "2026-09-25T09:30:12.123456Z",
  "received_at": "2026-09-25T09:30:12.456789Z",
  "frame_ref": "data/frames/replay-lab-01/000001.jpg",
  "sequence": 1,
  "checksum": "sha256:0123456789abcdef0123456789abcdef0123456789abcdef0123456789abcdef",
  "authorization_status": "authorized",
  "schema_version": "v1"
}
```

## 13. SourceHealth schema

```json
{
  "event_id": "UUID",
  "source_id": "string",
  "state": "string",
  "last_seen": "UTC ISO-8601 timestamp",
  "frame_rate": "number",
  "time_offset_ms": "number",
  "drop_count": "integer",
  "reason": "string or null"
}
```

## 14. NATS integration point

> NATS is NOT implemented in Module 1 MVP. Module 1 exposes a publisher abstraction and local publisher so Student 6 can connect the NATS Integration Bus later without rewriting Module 1.

## 15. Security and privacy limitations

This is a local-only MVP.

- no public exposure
- no personal data
- no face recognition
- no named-person search
- no credentials in the repo
- no production authentication or HTTPS in this local MVP
- controlled synthetic fixtures only

## 16. Known limitations

This MVP is intentionally local and lightweight.

- browser camera capture depends on local browser permission and environment
- replay speed is controlled and deterministic for local fixtures
- no real NATS bus is implemented
- no production-grade authentication or TLS is added

## 17. Fixture information

The replay fixtures in data/replay are controlled local test inputs for Module 1 validation and replay testing. They are not ML training data, not surveillance footage, and not real-world personal data.

## 18. API endpoints

- GET /health
- GET /sources
- POST /sources
- GET /sources/{source_id}
- POST /ingest/frame
- POST /replay/start
- GET /metrics
- GET /events/recent
- GET /
- GET /camera

## 19. Local storage

The project stores accepted frames, rejected files, registry data, manifests, and event streams under the local project folders:

- data/frames/
- data/rejected/
- data/manifests/
- data/registry.json
- data/events.jsonl
- data/source_health.jsonl
- logs/

## 20. Security note

The .env file is preserved as a local configuration file and must not be committed or printed. Use .env.example as the safe template for local setup.
