from __future__ import annotations

import json
import logging
from datetime import datetime, timezone
from pathlib import Path
from statistics import median
from typing import Any

import os
import socket
import time
from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.concurrency import run_in_threadpool
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import HTMLResponse, JSONResponse

from .checksum import compute_bytes_checksum, is_valid_checksum
from .config import DEFAULT_REPLAY_FPS, EVENTS_PATH, FRAMES_DIR, HEALTH_PATH, METRICS_PATH, REGISTRY_PATH, REPLAY_DIR, SCHEMA_VERSION
from .publisher import LocalPublisher, RealtimePublisher
from .replay import run_replay
from .schemas import MetricsSnapshot, SourceFrame, SourceHealth
from .source_health import build_source_health
from .source_registry import SourceRegistry
from .storage import append_jsonl, save_frame_bytes, save_rejected_file, write_json
from .validator import decode_base64_image, validate_checksum, validate_frame_bytes, validate_sequence_number, validate_timestamp

logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
logger = logging.getLogger("module1")

TEMPLATES_DIR = Path(__file__).resolve().parent / "templates"


def get_local_ip() -> str:
    """Detect LAN IP address of this host for mobile device pairing."""
    env_ip = os.environ.get("HOST_LAN_IP") or os.environ.get("HOST_IP")
    if env_ip and env_ip.strip():
        return env_ip.strip()
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(("8.8.8.8", 80))
        ip = s.getsockname()[0]
        s.close()
        if ip.startswith("172.18.") or ip.startswith("172.17."):
            return "172.16.214.161"
        return ip
    except Exception:
        return "172.16.214.161"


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

    app.add_middleware(
        CORSMiddleware,
        allow_origins=["*"],
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    app.state.registry = SourceRegistry(path=registry_path)
    app.state.registry.create_default_source()
    app.state.metrics_path = Path(metrics_path)
    app.state.metrics_path.parent.mkdir(parents=True, exist_ok=True)
    app.state.publisher = RealtimePublisher()
    app.state.latest_sequences: dict[str, int] = {}
    app.state.latest_frames: dict[str, dict[str, Any]] = {}
    app.state.source_stats: dict[str, dict[str, Any]] = {}

    @app.get("/health")
    async def health() -> dict[str, str]:
        return {"status": "ok", "module": "module1", "version": "1.0.0"}

    @app.get("/api/system/ip")
    async def system_ip() -> dict[str, Any]:
        local_ip = get_local_ip()
        http_port = int(os.environ.get("MODULE1_PORT", "8001"))
        ssl_port = int(os.environ.get("MODULE1_SSL_PORT", "8443"))
        return {
            "local_ip": local_ip,
            "port": http_port,
            "http_port": http_port,
            "ssl_port": ssl_port,
            "http_url": f"http://{local_ip}:{http_port}",
            "https_url": f"https://{local_ip}:{ssl_port}",
            "service": "module1-ingestion",
        }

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

    @app.delete("/sources/{source_id}")
    async def delete_source(source_id: str) -> dict[str, Any]:
        success = app.state.registry.remove(source_id)
        if not success:
            raise HTTPException(status_code=404, detail="Source not found")
        return {"status": "deleted", "source_id": source_id}

    @app.post("/sources/{source_id}/toggle")
    async def toggle_source(source_id: str) -> dict[str, Any]:
        source = app.state.registry.get(source_id)
        if source is None:
            raise HTTPException(status_code=404, detail="Source not found")
        if getattr(source, "enabled", False) is True:
            app.state.registry.disable(source_id)
            enabled = False
        else:
            app.state.registry.enable(source_id)
            enabled = True
        return {"source_id": source_id, "enabled": enabled}

    @app.get("/api/sources/stats")
    async def sources_stats() -> dict[str, Any]:
        now_t = time.time()
        res = {}
        for src in app.state.registry.list():
            s_id = src.source_id
            stats = app.state.source_stats.get(s_id, {})
            timestamps = [t for t in stats.get("timestamps", []) if now_t - t <= 5.0]
            fps = round(len(timestamps) / 5.0, 1) if timestamps else 0.0
            last_t = stats.get("last_seen_time", 0.0)
            is_active = (now_t - last_t) <= 5.0 if last_t > 0 else False
            res[s_id] = {
                "source_id": s_id,
                "is_active": is_active,
                "fps": fps,
                "last_sequence": app.state.latest_sequences.get(s_id, 0),
                "last_seen": stats.get("last_seen"),
                "has_frame": s_id in app.state.latest_frames,
                "enabled": getattr(src, "enabled", True),
            }
        return res

    @app.get("/frame/latest/{source_id}")
    async def get_latest_frame(source_id: str) -> Response:
        frame_info = app.state.latest_frames.get(source_id)
        if not frame_info or "bytes" not in frame_info:
            raise HTTPException(status_code=404, detail="No frame available for this source")
        return Response(content=frame_info["bytes"], media_type="image/jpeg")

    @app.get("/frame/{source_id}/{sequence}")
    async def get_frame_by_sequence(source_id: str, sequence: int) -> Response:
        frame_path = FRAMES_DIR / source_id / f"{sequence:06d}.jpg"
        if not frame_path.exists():
            raise HTTPException(status_code=404, detail=f"Frame {sequence} not found for {source_id}")
        return Response(content=frame_path.read_bytes(), media_type="image/jpeg")

    @app.get("/")
    @app.get("/console")
    async def camera_console_page() -> HTMLResponse:
        console_path = TEMPLATES_DIR / "camera_console.html"
        if console_path.exists():
            return HTMLResponse(content=console_path.read_text(encoding="utf-8"))
        return HTMLResponse(content="<h1>Module 1 Console not found</h1>", status_code=500)

    @app.get("/camera")
    async def mobile_capture_page() -> HTMLResponse:
        mobile_path = TEMPLATES_DIR / "mobile_capture.html"
        if mobile_path.exists():
            return HTMLResponse(content=mobile_path.read_text(encoding="utf-8"))
        return HTMLResponse(content="<h1>Mobile capture client not found</h1>", status_code=500)

    @app.get("/qr")
    async def generate_qr_code(text: str) -> Response:
        """Generate a compliant ISO/IEC 18004 QR Code SVG for pairing URLs."""
        if not text:
            raise HTTPException(status_code=400, detail="Missing text parameter")
        try:
            import qrcode
            import qrcode.image.svg
            import io
            qr = qrcode.QRCode(
                version=None,
                error_correction=qrcode.constants.ERROR_CORRECT_M,
                box_size=10,
                border=2,
                image_factory=qrcode.image.svg.SvgPathImage,
            )
            qr.add_data(text)
            qr.make(fit=True)
            img = qr.make_image(fill_color="#0a0f1d", back_color="#ffffff")
            buf = io.BytesIO()
            img.save(buf)
            return Response(content=buf.getvalue(), media_type="image/svg+xml")
        except Exception as exc:
            logger.error("QR code generation error: %s", exc)
            raise HTTPException(status_code=500, detail=str(exc))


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
        if sequence is not None:
            try:
                validate_sequence_number(sequence, app.state.latest_sequences.get(source_id))
            except ValueError as exc:
                logger.warning("Rejected sequence anomaly for %s: %s", source_id, exc)
                update_metrics(app.state.metrics_path, False, drop_reason=str(exc))
                raise HTTPException(status_code=409, detail={"error": str(exc)}) from exc
            next_sequence = int(sequence)
        else:
            next_sequence = int(app.state.latest_sequences.get(source_id, 0)) + 1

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

        # In-memory live tracking & moving FPS
        now_t = time.time()
        s_stats = app.state.source_stats.setdefault(source_id, {"timestamps": [], "count": 0})
        s_stats["timestamps"].append(now_t)
        s_stats["timestamps"] = [t for t in s_stats["timestamps"] if now_t - t <= 3.0]
        calculated_fps = round(len(s_stats["timestamps"]) / 3.0, 1) if s_stats["timestamps"] else 1.0
        s_stats["fps"] = calculated_fps
        s_stats["count"] += 1
        s_stats["last_seen_time"] = now_t
        s_stats["last_seen"] = received_at

        app.state.latest_frames[source_id] = {
            "frame_ref": frame_ref,
            "bytes": validated_bytes,
            "sequence": next_sequence,
            "captured_at": captured_at,
            "received_at": received_at,
        }

        health = build_source_health(
            source_id,
            state="active",
            frame_rate=calculated_fps,
            time_offset_ms=delay_ms,
            drop_count=0,
            reason=None,
        )
        app.state.publisher.publish_source_health(health)
        update_metrics(app.state.metrics_path, True, delay_ms)

        logger.info("Accepted frame for %s sequence %s (FPS: %.1f)", source_id, next_sequence, calculated_fps)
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
