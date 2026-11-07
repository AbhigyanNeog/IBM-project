"""FastAPI Service for Unit AI (Module 2).

Core Endpoints:
- GET  /health          : Status, uptime, model metadata, database stats
- POST /detect          : Run YOLOv8 detection on image upload or path
- POST /process-video   : Run ByteTrack tracking & UnitEvent pipeline on video
- POST /detect/frame    : Run live frame detection, tracking & annotation
- GET  /observations    : Query raw observations from SQLite
- GET  /tracks          : Query active / persisted tracks and kinematics
- GET  /events          : Query schema-compliant UnitEvents

Live Multi-Camera & NATS Endpoints:
- GET  /live/status             : Real-time consumer health, NATS state, total frames
- GET  /live/sources            : Discovered and active cameras with live FPS and tracks
- GET  /live/results/{source_id}: Latest detection and tracking results for camera
- GET  /live/metrics            : Inference latency percentiles (p50, p95), FPS, queue
- GET  /live/frame/{source_id}  : Real-time JPEG feed with bounding boxes & HUD
"""

from __future__ import annotations

from contextlib import asynccontextmanager
import logging
import os
import shutil
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

import cv2
from fastapi import FastAPI, File, Form, HTTPException, Query, Response, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from database import Database
from detector import UnitDetector
from live_consumer import LiveEventConsumer
from pipeline import UnitAIPipeline
from schemas import SCHEMA_VERSION, new_id, now_iso

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("module2.app")

BASE_DIR = Path(__file__).resolve().parent
UPLOAD_DIR = BASE_DIR / "data" / "uploads"
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
OUTPUT_DIR = BASE_DIR / "data" / "outputs"
OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

START_TIME = time.time()

# Initialize core AI pipeline and database
pipeline = UnitAIPipeline()
db = pipeline.db
detector = pipeline.detector

# Initialize live event consumer
live_consumer = LiveEventConsumer(detector=detector, db=db)


@asynccontextmanager
async def lifespan(app: FastAPI):
    """Manages background NATS subscriber and AI inference worker lifecycle."""
    logger.info("Initializing Module 2 Live Event Consumer...")
    await live_consumer.start()
    yield
    logger.info("Shutting down Module 2 Live Event Consumer...")
    await live_consumer.stop()


app = FastAPI(
    title="Module 2: Unit AI & Local Event Production Service",
    description="Edge Computer Vision Microservice providing YOLOv8 detection, ByteTrack tracking, UnitEvent publishing, and persistent storage.",
    version=SCHEMA_VERSION,
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# ------------------------------------------------------------------------------
# Request Models
# ------------------------------------------------------------------------------

class DetectRequest(BaseModel):
    image_path: Optional[str] = Field(None, description="Local path to image file")
    source_id: str = Field("api-source-1", description="Camera or source ID")
    conf_threshold: Optional[float] = Field(0.35, description="Confidence threshold [0.0, 1.0]")
    filter_approved: bool = Field(True, description="Strictly filter to approved non-surveillance classes")


class VideoProcessRequest(BaseModel):
    video_path: Optional[str] = Field(None, description="Local path to video file")
    source_id: str = Field("api-video-1", description="Camera or video source ID")
    conf_threshold: Optional[float] = Field(0.35, description="Confidence threshold")
    max_frames: Optional[int] = Field(50, description="Max frames to process")


class LiveFrameDetectRequest(BaseModel):
    source_id: str = Field("laptop-webcam-01", description="Camera or source ID")
    image_base64: Optional[str] = Field(None, description="Base64 encoded image frame")
    frame_base64: Optional[str] = Field(None, description="Alias for image_base64")
    conf_threshold: Optional[float] = Field(0.35, description="Confidence threshold")


# ------------------------------------------------------------------------------
# Live Multi-Camera & NATS Endpoints
# ------------------------------------------------------------------------------

@app.get("/live/status")
def get_live_status() -> dict:
    """Returns overall consumer status, NATS bus connection, and processed counts."""
    return live_consumer.get_status()


@app.get("/live/sources")
def get_live_sources() -> dict:
    """Returns all discovered and active camera sources with metrics and stream status."""
    return live_consumer.get_sources()


@app.get("/live/results/{source_id}")
def get_live_results(source_id: str) -> dict:
    """Returns latest detection and tracking kinematics for a specific camera source."""
    return live_consumer.get_results(source_id)


@app.get("/live/metrics")
def get_live_metrics() -> dict:
    """Returns CPU inference latency percentiles (p50, p95), FPS, and queue telemetry."""
    return live_consumer.get_metrics()


@app.get("/live/pipeline")
async def get_live_pipeline() -> dict:
    """Returns complete C2 pipeline summary from Module 1 input to Module 3 consumption."""
    return await live_consumer.get_pipeline_summary()


@app.get("/live/detections")
def get_live_detections(
    source_id: Optional[str] = Query(None, description="Filter by camera source ID"),
    class_name: Optional[str] = Query(None, description="Filter by object class"),
    limit: int = Query(50, ge=1, le=200, description="Max detections to return"),
) -> dict:
    """Returns live detection records with bounding boxes, confidence, kinematics, and latencies."""
    dets = live_consumer.get_recent_detections(source_id=source_id, class_name=class_name, limit=limit)
    return {
        "count": len(dets),
        "source_id": source_id,
        "class_name": class_name,
        "detections": dets,
    }


@app.get("/live/latest-event")
def get_latest_unit_event() -> dict:
    """Returns the latest authoritative UnitEvent envelope and payload published to NATS."""
    return live_consumer.get_latest_unit_event()


@app.get("/live/frame/{source_id}")
def get_live_frame(source_id: str) -> Response:
    """Returns real-time JPEG image with bounding boxes, ByteTrack IDs, and HUD overlay."""
    jpeg_bytes = live_consumer.get_latest_frame_jpeg(source_id)
    return Response(
        content=jpeg_bytes,
        media_type="image/jpeg",
        headers={
            "Cache-Control": "no-cache, no-store, must-revalidate",
            "Pragma": "no-cache",
            "Expires": "0",
        },
    )


# ------------------------------------------------------------------------------
# Real-Time Frame Detection & Ingestion Endpoint
# ------------------------------------------------------------------------------

@app.post("/detect/frame")
async def detect_live_frame(req: LiveFrameDetectRequest) -> dict:
    """Run real-time YOLOv8n detection and ByteTrack tracking on a base64 camera frame."""
    raw_b64 = req.image_base64 or req.frame_base64
    if not raw_b64:
        raise HTTPException(status_code=400, detail="Either image_base64 or frame_base64 must be provided")
    if "," in raw_b64:
        raw_b64 = raw_b64.split(",", 1)[1]

    try:
        import base64
        frame_bytes = base64.b64decode(raw_b64)
    except Exception as exc:
        raise HTTPException(status_code=400, detail=f"Invalid base64 image: {str(exc)}")

    # Route through the unified live consumer pipeline
    res = await live_consumer.process_frame_direct(
        source_id=req.source_id,
        frame_bytes=frame_bytes,
        conf_threshold=req.conf_threshold,
    )

    # Encode annotated frame to base64 for backwards compatibility with test_api.py and frontend
    annotated_jpeg = live_consumer.get_latest_frame_jpeg(req.source_id)
    annotated_b64 = ""
    if annotated_jpeg:
        annotated_b64 = "data:image/jpeg;base64," + base64.b64encode(annotated_jpeg).decode("ascii")

    return {
        "status": "success",
        "source_id": req.source_id,
        "inference_latency_ms": res.get("inference_latency_ms", 0.0),
        "total_latency_ms": res.get("total_latency_ms", 0.0),
        "objects_detected": res.get("detections_count", 0),
        "active_tracks_count": res.get("active_tracks_count", 0),
        "detections": res.get("tracks", []),
        "annotated_base64": annotated_b64,
        "model_id": detector.model_id,
    }


# ------------------------------------------------------------------------------
# Core Service & Health Endpoints
# ------------------------------------------------------------------------------

@app.get("/health")
def health() -> dict:
    uptime_sec = round(time.time() - START_TIME, 2)
    db_stats = db.get_stats()
    return {
        "service_id": "module2-unit-ai",
        "status": "healthy",
        "version": SCHEMA_VERSION,
        "uptime_seconds": uptime_sec,
        "model": {
            "model_id": detector.model_id,
            "model_hash": detector.model_hash,
            "device": detector.device,
            "conf_threshold": detector.conf_threshold,
        },
        "database": db_stats,
        "live_consumer": {
            "status": "running" if live_consumer._is_running else "stopped",
            "nats_connected": live_consumer.is_nats_connected,
            "processed_frames": live_consumer.total_processed,
            "active_sources": len(live_consumer.sources),
        },
    }


@app.post("/detect")
async def detect_image(
    file: Optional[UploadFile] = File(None),
    image_path: Optional[str] = Form(None),
    source_id: str = Form("api-source-1"),
    conf_threshold: float = Form(0.35),
) -> dict:
    """Run detection on uploaded image file or local image_path."""
    target_path: Optional[Path] = None

    if file and file.filename:
        filename = f"{new_id()[:8]}_{file.filename}"
        target_path = UPLOAD_DIR / filename
        with target_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    elif image_path:
        p = Path(image_path)
        if not p.is_absolute():
            p = BASE_DIR / p
        if not p.exists():
            raise HTTPException(status_code=404, detail=f"Image path '{image_path}' not found")
        target_path = p
    else:
        raise HTTPException(status_code=400, detail="Provide either a file upload or 'image_path'.")

    annotated_out = OUTPUT_DIR / f"annotated_{target_path.stem}.jpg"
    try:
        res = pipeline.process_image(
            image_path=str(target_path),
            source_id=source_id,
            save_annotated_path=str(annotated_out),
            conf_threshold=conf_threshold,
        )
        return {
            "status": "success",
            "source_id": source_id,
            "parent_frame_id": res["parent_frame_id"],
            "image_size": res["image_size"],
            "latency_ms": res["latency_ms"],
            "objects_detected": res["objects_detected"],
            "events_emitted": res["events_emitted"],
            "annotated_path": str(annotated_out),
            "unit_events": res["unit_events"],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Inference error: {str(e)}")


@app.post("/process-video")
async def process_video(
    file: Optional[UploadFile] = File(None),
    video_path: Optional[str] = Form(None),
    source_id: str = Form("api-video-1"),
    conf_threshold: float = Form(0.35),
    max_frames: int = Form(50),
) -> dict:
    """Run tracking and UnitEvent pipeline on uploaded video or local video_path."""
    target_path: Optional[Path] = None

    if file and file.filename:
        filename = f"{new_id()[:8]}_{file.filename}"
        target_path = UPLOAD_DIR / filename
        with target_path.open("wb") as buffer:
            shutil.copyfileobj(file.file, buffer)
    elif video_path:
        p = Path(video_path)
        if not p.is_absolute():
            p = BASE_DIR / p
        if not p.exists():
            raise HTTPException(status_code=404, detail=f"Video path '{video_path}' not found")
        target_path = p
    else:
        raise HTTPException(status_code=400, detail="Provide either a video file upload or 'video_path'.")

    annotated_out = OUTPUT_DIR / f"annotated_{target_path.stem}.mp4"
    try:
        res = pipeline.process_video(
            video_path=str(target_path),
            source_id=source_id,
            output_annotated_path=str(annotated_out),
            conf_threshold=conf_threshold,
            max_frames=max_frames,
        )
        return {
            "status": "success",
            "source_id": source_id,
            "video_path": str(target_path),
            "output_annotated_path": str(annotated_out),
            "processed_frames": res["processed_frames"],
            "total_unit_events_emitted": res["total_unit_events_emitted"],
            "unique_tracks_count": res["unique_tracks_count"],
            "throughput_fps": res["throughput_fps"],
            "average_latency_ms": res["average_latency_ms"],
            "sample_unit_events": res["sample_unit_events"],
        }
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"Video pipeline error: {str(e)}")


@app.get("/observations")
def get_observations(
    source_id: Optional[str] = Query(None, description="Filter by source ID"),
    limit: int = Query(50, ge=1, le=500, description="Max records to return"),
) -> dict:
    rows = db.get_observations(source_id=source_id, limit=limit)
    return {
        "count": len(rows),
        "source_id": source_id,
        "observations": rows,
    }


@app.get("/tracks")
def get_tracks(
    source_id: Optional[str] = Query(None, description="Filter by source ID"),
    limit: int = Query(50, ge=1, le=500, description="Max records to return"),
) -> dict:
    rows = db.get_tracks(source_id=source_id, limit=limit)
    return {
        "count": len(rows),
        "source_id": source_id,
        "tracks": rows,
    }


@app.get("/events")
def get_events(
    source_id: Optional[str] = Query(None, description="Filter by source ID"),
    track_id: Optional[str] = Query(None, description="Filter by track ID"),
    limit: int = Query(50, ge=1, le=500, description="Max records to return"),
) -> dict:
    rows = db.get_events(source_id=source_id, track_id=track_id, limit=limit)
    return {
        "count": len(rows),
        "source_id": source_id,
        "track_id": track_id,
        "events": rows,
    }
