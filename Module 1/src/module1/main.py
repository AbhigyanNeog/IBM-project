from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

from fastapi import FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse

from .checksum import compute_bytes_checksum, is_valid_checksum
from .config import DEFAULT_REPLAY_FPS, EVENTS_PATH, HEALTH_PATH, METRICS_PATH, REGISTRY_PATH, REPLAY_DIR, SCHEMA_VERSION
from .publisher import LocalPublisher
from .replay import run_replay
from .schemas import MetricsSnapshot, SourceFrame, SourceHealth
from .source_health import build_source_health
from .source_registry import SourceRegistry
from .storage import append_jsonl, save_frame_bytes, save_rejected_file, write_json
from .validator import decode_base64_image, validate_checksum, validate_frame_bytes, validate_sequence_number, validate_timestamp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("module1")


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def percentile(values: list[float], percent: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    index = max(0, min(len(ordered) - 1, int(round(percent * len(ordered) / 100.0))))
    return float(ordered[index])


def load_metrics_file(path: Path) -> dict[str, Any]:
    if not path.exists():
        return {
            "accepted_frames": 0,
            "rejected_frames": 0,
            "effective_frame_rate": 0.0,
            "dropped_frames": 0,
            "frame_loss_percentage": 0.0,
            "ingestion_delay_ms": 0.0,
            "p50_ingestion_latency_ms": 0.0,
            "p95_ingestion_latency_ms": 0.0,
            "delay_samples": [],
            "last_seen": {},
        }
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


def update_metrics(path: Path, accepted: bool, delay_ms: float | None = None, drop_reason: str | None = None) -> dict[str, Any]:
    metrics = load_metrics_file(path)
    if accepted:
        metrics["accepted_frames"] = int(metrics.get("accepted_frames", 0)) + 1
        if delay_ms is not None:
            samples = metrics.setdefault("delay_samples", [])
            samples.append(float(delay_ms))
    else:
        metrics["rejected_frames"] = int(metrics.get("rejected_frames", 0)) + 1
        if drop_reason:
            metrics["dropped_frames"] = int(metrics.get("dropped_frames", 0)) + 1
    total = int(metrics.get("accepted_frames", 0)) + int(metrics.get("rejected_frames", 0))
    metrics["effective_frame_rate"] = round(float(metrics.get("accepted_frames", 0)) / max(1.0, float(total) / 10.0), 3)
    dropped = int(metrics.get("dropped_frames", 0))
    if total > 0:
        metrics["frame_loss_percentage"] = round((dropped / total) * 100.0, 3)
    else:
        metrics["frame_loss_percentage"] = 0.0
    delays = metrics.get("delay_samples", [])
    if delays:
        metrics["ingestion_delay_ms"] = round(float(sum(delays)) / float(len(delays)), 3)
        metrics["p50_ingestion_latency_ms"] = round(float(median(delays)), 3)
        metrics["p95_ingestion_latency_ms"] = round(float(percentile(delays, 95)), 3)
    else:
        metrics["ingestion_delay_ms"] = 0.0
        metrics["p50_ingestion_latency_ms"] = 0.0
        metrics["p95_ingestion_latency_ms"] = 0.0
    path.write_text(json.dumps(metrics, indent=2), encoding="utf-8")
    return metrics


def create_app(registry_path: str | Path = REGISTRY_PATH, metrics_path: str | Path = METRICS_PATH) -> FastAPI:
    app = FastAPI(title="Module 1 Ingestion API", version="1.0.0")
    app.state.registry = SourceRegistry(path=registry_path)
    app.state.registry.create_default_source()
    app.state.metrics_path = Path(metrics_path)
    app.state.metrics_path.parent.mkdir(parents=True, exist_ok=True)
    app.state.publisher = LocalPublisher()
    app.state.latest_sequences: dict[str, int] = {}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "module": "module1", "version": "1.0.0"}

    @app.get("/sources")
    async def list_sources() -> list[dict[str, Any]]:
        return [source.model_dump() if hasattr(source, "model_dump") else source for source in app.state.registry.list()]

    @app.post("/sources")
    async def register_source(request: Request) -> dict[str, Any]:
        payload = await request.json()
        try:
            source = app.state.registry.register(payload)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc
        logger.info("Registered source %s", source.source_id)
        return source.model_dump() if hasattr(source, "model_dump") else source

    @app.get("/sources/{source_id}")
    async def get_source(source_id: str) -> dict[str, Any]:
        source = app.state.registry.get(source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="Source not found")
        return source.model_dump() if hasattr(source, "model_dump") else source

    @app.get("/")
    async def camera_page() -> HTMLResponse:
        html = """
        <!doctype html>
        <html>
        <head><title>Module 1 Camera Capture</title></head>
        <body>
          <h1>Module 1 Camera Capture MVP</h1>
          <p>This is a local-only camera capture page for Module 1. No public exposure is used.</p>
          <video id="video" autoplay playsinline width="640" height="480"></video>
          <button id="start">Start Camera</button>
          <script>
            const startBtn = document.getElementById('start');
            const video = document.getElementById('video');
            startBtn.onclick = async () => {
              const stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: false });
              video.srcObject = stream;
              setInterval(async () => {
                const canvas = document.createElement('canvas');
                canvas.width = video.videoWidth || 640;
                canvas.height = video.videoHeight || 480;
                const ctx = canvas.getContext('2d');
                ctx.drawImage(video, 0, 0, canvas.width, canvas.height);
                const dataUrl = canvas.toDataURL('image/jpeg', 0.9);
                const payload = {
                  source_id: 'replay-lab-01',
                  sequence: Date.now() % 100000,
                  captured_at: new Date().toISOString(),
                  image_base64: dataUrl,
                  filename: 'camera_capture.jpg'
                };
                fetch('/ingest/frame', {
                  method: 'POST',
                  headers: { 'Content-Type': 'application/json' },
                  body: JSON.stringify(payload)
                }).catch(err => console.log(err));
              }, 1000);
            };
          </script>
        </body>
        </html>
        """
        return HTMLResponse(content=html)

    @app.post("/ingest/frame")
    async def ingest_frame(request: Request) -> dict[str, Any]:
        payload = await request.json()
        source_id = payload.get("source_id")
        if not source_id:
            logger.warning("Rejected frame: missing source_id")
            update_metrics(app.state.metrics_path, False, drop_reason="missing source_id")
            raise HTTPException(status_code=400, detail={"error": "source_id is required"})

        source = app.state.registry.get(source_id)
        if source is None:
            logger.warning("Unknown source requested: %s", source_id)
            update_metrics(app.state.metrics_path, False, drop_reason="unknown source")
            raise HTTPException(status_code=404, detail={"error": "unknown source"})
        if source.get("enabled") is not True:
            logger.warning("Disabled source rejected: %s", source_id)
            update_metrics(app.state.metrics_path, False, drop_reason="disabled source")
            raise HTTPException(status_code=403, detail={"error": "source is disabled"})

        if "image_base64" in payload:
            raw_frame = decode_base64_image(payload["image_base64"])
            file_name = payload.get("filename", "capture.jpg")
        elif "file" in payload:
            raw_frame = payload["file"]
            file_name = payload.get("filename", "capture.jpg")
        else:
            logger.warning("Invalid frame payload for %s", source_id)
            update_metrics(app.state.metrics_path, False, drop_reason="missing image payload")
            raise HTTPException(status_code=400, detail={"error": "image_base64 or file is required"})

        try:
            validated_bytes, file_ext = validate_frame_bytes(raw_frame, file_name=file_name)
        except ValueError as exc:
            logger.warning("Rejected invalid frame for source %s: %s", source_id, exc)
            update_metrics(app.state.metrics_path, False, drop_reason=str(exc))
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc

        sequence = payload.get("sequence")
        try:
            validate_sequence_number(sequence, app.state.latest_sequences.get(source_id))
        except ValueError as exc:
            logger.warning("Rejected sequence anomaly for %s: %s", source_id, exc)
            update_metrics(app.state.metrics_path, False, drop_reason=str(exc))
            raise HTTPException(status_code=409, detail={"error": str(exc)}) from exc

        if sequence is None:
            next_sequence = int(app.state.latest_sequences.get(source_id, 0)) + 1
        else:
            next_sequence = int(sequence)

        captured_at = payload.get("captured_at") or utc_now_iso()
        try:
            validate_timestamp(captured_at)
        except ValueError as exc:
            raise HTTPException(status_code=400, detail={"error": "captured_at must be a valid ISO-8601 UTC timestamp"}) from exc
        received_at = utc_now_iso()

        try:
            captured_dt = datetime.strptime(captured_at.replace("Z", "+00:00"), "%Y-%m-%dT%H:%M:%S.%f%z")
            received_dt = datetime.strptime(received_at.replace("Z", "+00:00"), "%Y-%m-%dT%H:%M:%S.%f%z")
            delay_ms = (received_dt - captured_dt).total_seconds() * 1000.0
        except ValueError:
            delay_ms = 0.0

        checksum = compute_bytes_checksum(validated_bytes)
        if not validate_checksum(checksum):
            raise HTTPException(status_code=400, detail={"error": "invalid checksum"})

        frame_ref = save_frame_bytes(source_id, next_sequence, validated_bytes, extension=file_ext or ".jpg")
        event = SourceFrame(
            source_id=source_id,
            captured_at=captured_at,
            received_at=received_at,
            frame_ref=frame_ref,
            sequence=next_sequence,
            checksum=checksum,
            authorization_status="authorized",
            schema_version=SCHEMA_VERSION,
        )

        app.state.latest_sequences[source_id] = next_sequence
        app.state.publisher.publish_source_frame(event)
        health = build_source_health(source_id, state="active", frame_rate=1.0, time_offset_ms=delay_ms, drop_count=0, reason=None)
        app.state.publisher.publish_source_health(health)
        update_metrics(app.state.metrics_path, True, delay_ms)

        logger.info("Accepted frame for %s sequence %s", source_id, next_sequence)
        return {"status": "accepted", "event": event.model_dump(mode="json"), "health": health.model_dump(mode="json")}

    @app.post("/replay/start")
    async def replay_start(request: Request) -> dict[str, Any]:
        payload = await request.json()
        source_id = payload.get("source_id")
        replay_file = payload.get("replay_file") or payload.get("input_path")
        replay_rate = float(payload.get("replay_rate", DEFAULT_REPLAY_FPS))
        if not source_id:
            raise HTTPException(status_code=400, detail={"error": "source_id is required"})
        source = app.state.registry.get(source_id)
        if source is None:
            raise HTTPException(status_code=404, detail={"error": "unknown source"})
        if source.get("enabled") is not True:
            raise HTTPException(status_code=403, detail={"error": "source is disabled"})
        if not replay_file:
            raise HTTPException(status_code=400, detail={"error": "replay_file is required"})
        path = Path(replay_file)
        if not path.exists():
            raise HTTPException(status_code=400, detail={"error": "replay file not found"})
        try:
            manifest = await run_in_threadpool(run_replay, source_id, path, replay_rate)
        except ValueError as exc:
            logger.warning("Replay rejected for %s: %s", source_id, exc)
            raise HTTPException(status_code=400, detail={"error": str(exc)}) from exc
        logger.info("Replay started for %s", source_id)
        return {"status": "started", "source_id": source_id, "manifest": manifest}

    @app.get("/metrics")
    async def metrics() -> dict[str, Any]:
        data = load_metrics_file(app.state.metrics_path)
        return {
            "accepted_frames": int(data.get("accepted_frames", 0)),
            "rejected_frames": int(data.get("rejected_frames", 0)),
            "effective_frame_rate": float(data.get("effective_frame_rate", 0.0)),
            "dropped_frames": int(data.get("dropped_frames", 0)),
            "frame_loss_percentage": float(data.get("frame_loss_percentage", 0.0)),
            "ingestion_delay_ms": float(data.get("ingestion_delay_ms", 0.0)),
            "p50_ingestion_latency_ms": float(data.get("p50_ingestion_latency_ms", 0.0)),
            "p95_ingestion_latency_ms": float(data.get("p95_ingestion_latency_ms", 0.0)),
        }

    @app.get("/events/recent")
    async def recent_events() -> dict[str, Any]:
        events: list[dict[str, Any]] = []
        if EVENTS_PATH.exists():
            for line in EVENTS_PATH.read_text(encoding="utf-8").splitlines()[-20:]:
                if line.strip():
                    events.append(json.loads(line))
        health_events: list[dict[str, Any]] = []
        if HEALTH_PATH.exists():
            for line in HEALTH_PATH.read_text(encoding="utf-8").splitlines()[-20:]:
                if line.strip():
                    health_events.append(json.loads(line))
        return {"events": events, "health_events": health_events}

    return app


app = create_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run("module1.main:app", host="127.0.0.1", port=8000, reload=True)
