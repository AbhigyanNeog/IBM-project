import asyncio
import json
import logging
import os
import sys
from contextlib import asynccontextmanager
from typing import Dict, List, Optional
from fastapi import FastAPI, HTTPException, status
import uvicorn

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import (
        CommonEnvelope,
        UnitEventPayload,
        SourceHealthPayload,
        DomainAlertPayload,
        ServiceHealthPayload
    )
    from .config import config
    from .service import DomainFusionService
    from .dataset_adapters import (
        MOT17Adapter,
        VisDroneDETAdapter,
        VisDroneMOTAdapter,
        DatasetRegistry
    )
except (ImportError, ValueError):
    from src.models import (
        CommonEnvelope,
        UnitEventPayload,
        SourceHealthPayload,
        DomainAlertPayload,
        ServiceHealthPayload
    )
    from src.config import config
    from src.service import DomainFusionService
    from src.dataset_adapters import (
        MOT17Adapter,
        VisDroneDETAdapter,
        VisDroneMOTAdapter,
        DatasetRegistry
    )

import socket
from urllib.parse import urlparse

logging.basicConfig(level=logging.INFO, format="%(asctime)s [%(levelname)s] %(name)s: %(message)s")
logger = logging.getLogger("domain_fusion_api")

# Silence third-party nats connection warnings when server is offline
logging.getLogger("nats").setLevel(logging.CRITICAL)
logging.getLogger("nats.aio.client").setLevel(logging.CRITICAL)

service = DomainFusionService()


def is_nats_reachable(nats_url: str) -> bool:
    """Fast socket check to see if NATS port is open without triggering noisy client timeouts."""
    try:
        parsed = urlparse(nats_url if "://" in nats_url else f"nats://{nats_url}")
        host = parsed.hostname or "localhost"
        port = parsed.port or 4222
        with socket.create_connection((host, port), timeout=0.2):
            return True
    except (OSError, Exception):
        return False


async def try_connect_nats():
    """Attempts to connect to NATS JetStream if available."""
    if not is_nats_reachable(config.nats_url):
        logger.info(f"NATS bus offline at {config.nats_url} -> Running in standalone REST/Mock bus mode.")
        return

    try:
        import nats

        nc = await nats.connect(
            config.nats_url,
            connect_timeout=1,
            max_reconnect_attempts=0,
            allow_reconnect=False
        )
        js = nc.jetstream()
        logger.info(f"Connected to NATS bus at {config.nats_url}")

        # Set publisher callback
        def nats_publish(subject: str, data: dict):
            asyncio.create_task(nc.publish(subject, json.dumps(data).encode("utf-8")))

        service.set_publisher(nats_publish)

        # Subscribe to UnitEvent
        async def unit_event_handler(msg):
            try:
                data = json.loads(msg.data.decode())
                env = CommonEnvelope(**data)
                service.process_unit_event(env)
                await msg.ack()
            except Exception as e:
                logger.error(f"Error handling UnitEvent on NATS: {e}")

        # Subscribe to SourceHealth
        async def source_health_handler(msg):
            try:
                data = json.loads(msg.data.decode())
                env = CommonEnvelope(**data)
                service.process_source_health(env)
                await msg.ack()
            except Exception as e:
                logger.error(f"Error handling SourceHealth on NATS: {e}")

        await js.subscribe(config.unit_event_subject, cb=unit_event_handler, durable="domain_fusion_unit_sub")
        await js.subscribe(config.source_health_subject, cb=source_health_handler, durable="domain_fusion_health_sub")
        logger.info("NATS subscriptions established for UnitEvents and SourceHealth.")
    except Exception as e:
        logger.info(f"NATS connection skipped ({e}) -> Running in standalone REST/Mock bus mode.")


async def periodic_expiry_loop():
    """Background task to prune expired alerts every 5 seconds."""
    while True:
        try:
            expired = service.expiry_manager.prune_and_expire()
            if expired:
                logger.info(f"Pruned {len(expired)} expired alert(s)")
        except Exception as e:
            logger.error(f"Error in expiry loop: {e}")
        await asyncio.sleep(5)


@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Starting Domain Fusion Service (Module 3 - Neal Sebastian)...")
    nats_task = asyncio.create_task(try_connect_nats())
    expiry_task = asyncio.create_task(periodic_expiry_loop())
    yield
    # Shutdown
    nats_task.cancel()
    expiry_task.cancel()
    logger.info("Domain Fusion Service shutdown complete.")


app = FastAPI(
    title="HEV Module 3: Domain Fusion and Explainable Risk",
    description="Combines Unit AI observations, performs provenance-weighted multi-source fusion, calculates decoupled operational risk, and produces explainable domain alerts across MOT17, VisDrone, and OpenStreetMap Southern Zone data sources.",
    version="1.0.0",
    lifespan=lifespan
)


@app.get("/health", response_model=ServiceHealthPayload, tags=["Health"])
def get_health():
    """Returns the standardized Module 3 health status."""
    return service.get_service_health()


@app.get("/alerts", response_model=List[DomainAlertPayload], tags=["Alerts"])
def get_alerts(status_filter: Optional[str] = None):
    """Returns active or historical domain alerts."""
    if status_filter:
        return [a for a in service.alert_history if a.status.value == status_filter.upper()]
    return list(service.expiry_manager.active_alerts.values())


@app.get("/alerts/{alert_id}", response_model=DomainAlertPayload, tags=["Alerts"])
def get_alert_by_id(alert_id: str):
    """Returns specific alert details and evidence hash."""
    for alert in service.alert_history:
        if alert.alert_id == alert_id:
            return alert
    raise HTTPException(status_code=404, detail="Alert ID not found")


@app.post("/events/unit", response_model=Optional[DomainAlertPayload], tags=["Ingestion"])
def ingest_unit_event(envelope: CommonEnvelope):
    """Ingests a UnitEvent, runs fusion and risk scoring, and returns generated DomainAlert."""
    return service.process_unit_event(envelope)


@app.post("/events/source-health", response_model=List[DomainAlertPayload], tags=["Ingestion"])
def ingest_source_health(envelope: CommonEnvelope):
    """Ingests a SourceHealth update and triggers alert downgrading if required."""
    return service.process_source_health(envelope)


# --- DATASET MANAGEMENT & REPLAY ENDPOINTS ---

@app.get("/datasets/status", tags=["Datasets"])
def get_datasets_status():
    """
    Returns discovery status, paths, licenses, and configured parameters for:
    - MOT17 (MOT17.zip, MOT17Labels.zip)
    - VisDrone-DET (Task 1: Object Detection in Images)
    - VisDrone-MOT (Task 4: Multi-Object Tracking)
    - OpenStreetMap Geofabrik Southern Zone (.osm.pbf)
    """
    return service.get_dataset_status()


@app.get("/osm/zones", tags=["OpenStreetMap"])
def get_osm_zones():
    """Returns all active OpenStreetMap Southern Zone geofences and sensitivity weights."""
    zones = []
    for zid, gf in service.osm_resolver.geofences.items():
        zones.append({
            "zone_id": zid,
            "zone_name": gf.zone_name,
            "sensitivity_weight": gf.sensitivity_weight,
            "description": gf.description,
            "bounding_box": {
                "min_lat": gf.min_lat,
                "max_lat": gf.max_lat,
                "min_lon": gf.min_lon,
                "max_lon": gf.max_lon
            }
        })
    return {
        "reference_origin": {
            "latitude": service.osm_resolver.ref_lat,
            "longitude": service.osm_resolver.ref_lon,
            "region": "Southern Zone Regional Operational Center"
        },
        "zones_count": len(zones),
        "zones": zones
    }


@app.post("/datasets/replay/mot17", response_model=List[DomainAlertPayload], tags=["Datasets"])
def replay_mot17_fixture(num_frames: int = 10, num_tracks: int = 3):
    """Generates and replays synthetic MOT17 benchmark tracking events through Domain Fusion."""
    adapter = MOT17Adapter()
    events = adapter.generate_synthetic_mot17_fixture(
        num_frames=num_frames,
        num_tracks=num_tracks,
        source_id="mot17-cam-01",
        zone="RESTRICTED_ZONE_ALPHA"
    )
    return service.ingest_dataset_batch(events)


@app.post("/datasets/replay/visdrone", response_model=List[DomainAlertPayload], tags=["Datasets"])
def replay_visdrone_fixture(num_frames: int = 10):
    """Generates and replays synthetic VisDrone aerial drone tracking events through Domain Fusion."""
    adapter = VisDroneMOTAdapter()
    events = adapter.generate_synthetic_visdrone_mot_fixture(
        num_frames=num_frames,
        source_id="drone-cam-alpha",
        zone="OSM_MILITARY_RESTRICTED"
    )
    return service.ingest_dataset_batch(events)


def start_server():
    """Local single-command startup entrypoint."""
    uvicorn.run("src.main:app", host=config.api_host, port=config.api_port, reload=False)


if __name__ == "__main__":
    start_server()
