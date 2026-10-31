import hashlib
import json
import os
import sys
from datetime import datetime, timedelta, timezone
from typing import Dict, Generator, List, Optional, Tuple
from uuid import uuid4

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .config import config
    from .models import (
        CommonEnvelope,
        UnitEventPayload,
        BoundingRegion,
        SpatialCoordinates
    )
    from .osm_resolver import meters_to_gps, OSMResolver
except (ImportError, ValueError):
    from src.config import config
    from src.models import (
        CommonEnvelope,
        UnitEventPayload,
        BoundingRegion,
        SpatialCoordinates
    )
    from src.osm_resolver import meters_to_gps, OSMResolver


class MOT17Adapter:
    """
    Adapter for MOT17 Benchmark (MOT17.zip & MOT17Labels.zip).
    Parses tracking groundtruth (gt.txt) and detections (det.txt) formatted as:
    <frame>,<id>,<bb_left>,<bb_top>,<bb_width>,<bb_height>,<conf>,<class>,<visibility>
    """
    def __init__(self, raw_dir: Optional[str] = None):
        self.raw_dir = raw_dir or config.mot17_path
        self.labels_dir = config.mot17_labels_path
        self.class_map = config.mot17_classes

    @staticmethod
    def parse_line(line: str) -> Optional[dict]:
        """Parses a comma-separated MOT17 annotation line."""
        parts = [p.strip() for p in line.split(",") if p.strip()]
        if len(parts) < 6:
            return None
        try:
            frame_idx = int(parts[0])
            track_id = int(parts[1])
            bb_left = float(parts[2])
            bb_top = float(parts[3])
            bb_width = float(parts[4])
            bb_height = float(parts[5])
            conf = float(parts[6]) if len(parts) > 6 and float(parts[6]) > 0 else 0.85
            cls_id = int(parts[7]) if len(parts) > 7 else 1
            visibility = float(parts[8]) if len(parts) > 8 else 1.0

            cls_name = config.mot17_classes.get(cls_id, "pedestrian")
            return {
                "frame": frame_idx,
                "track_id": f"mot17-tr-{track_id:04d}",
                "bbox": (bb_left, bb_top, bb_width, bb_height),
                "confidence": min(1.0, max(0.1, conf)),
                "class_name": cls_name,
                "visibility": visibility
            }
        except (ValueError, IndexError):
            return None

    def to_unit_event(
        self,
        record: dict,
        source_id: str = "mot17-cam-01",
        zone: str = "COMMON_CORRIDOR",
        base_time: Optional[datetime] = None,
        model_id: str = "yolov8m-mot17-edge"
    ) -> CommonEnvelope:
        """Converts an MOT17 record into a schema-compliant UnitEvent CommonEnvelope."""
        bb_left, bb_top, bb_width, bb_height = record["bbox"]
        frame_idx = record["frame"]
        t_base = base_time or datetime.now(timezone.utc)
        obs_dt = t_base + timedelta(milliseconds=frame_idx * 66.6)  # ~15 FPS
        obs_iso = obs_dt.isoformat().replace("+00:00", "Z")

        # Derive approximate ground coordinates in meters from bounding box center
        center_x = (bb_left + bb_width / 2.0) / 100.0
        center_y = (bb_top + bb_height) / 100.0
        lat, lon = meters_to_gps(center_x, center_y, config.osm_southern_zone_ref_lat, config.osm_southern_zone_ref_lon)

        event_payload = UnitEventPayload(
            event_id=str(uuid4()),
            source_id=source_id,
            parent_frame_id=f"mot17-frame-{frame_idx:06d}",
            model_id=model_id,
            model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            class_name=record["class_name"],
            track_id=record["track_id"],
            confidence=record["confidence"],
            region=BoundingRegion(
                x=bb_left,
                y=bb_top,
                width=bb_width,
                height=bb_height,
                zone=zone,
                spatial_coordinates=SpatialCoordinates(
                    x=round(center_x, 2),
                    y=round(center_y, 2),
                    z=0.0,
                    lat=lat,
                    lon=lon
                )
            ),
            observed_at=obs_iso,
            attributes={
                "dataset_source": "MOT17",
                "visibility": record.get("visibility", 1.0),
                "camera_type": "ground_fixed"
            }
        )

        return CommonEnvelope(
            message_type="UnitEvent",
            schema_version="1.0.0",
            run_id=f"run-mot17-{source_id}",
            producer="services/unit-ai/mot17",
            produced_at=obs_iso,
            payload=event_payload.model_dump(by_alias=True)
        )

    def load_from_lines(
        self,
        lines: List[str],
        source_id: str = "mot17-cam-01",
        zone: str = "COMMON_CORRIDOR"
    ) -> List[CommonEnvelope]:
        events = []
        base_time = datetime.now(timezone.utc)
        for line in lines:
            parsed = self.parse_line(line)
            if parsed:
                events.append(self.to_unit_event(parsed, source_id, zone, base_time))
        return events

    def generate_synthetic_mot17_fixture(
        self,
        num_frames: int = 15,
        num_tracks: int = 3,
        source_id: str = "mot17-cam-01",
        zone: str = "RESTRICTED_ZONE_ALPHA"
    ) -> List[CommonEnvelope]:
        """Generates realistic synthetic MOT17 benchmark events for offline replay."""
        events = []
        base_time = datetime.now(timezone.utc)
        classes = ["pedestrian", "person on bike", "car"]

        for f in range(1, num_frames + 1):
            for t in range(1, num_tracks + 1):
                rec = {
                    "frame": f,
                    "track_id": f"mot17-tr-{t:04d}",
                    "bbox": (100.0 + (t * 50) + (f * 2.5), 200.0 + (f * 1.5), 45.0, 90.0),
                    "confidence": round(0.82 + (t * 0.04), 2),
                    "class_name": classes[(t - 1) % len(classes)],
                    "visibility": 0.95
                }
                events.append(self.to_unit_event(rec, source_id=source_id, zone=zone, base_time=base_time))
        return events


class VisDroneDETAdapter:
    """
    Adapter for VisDrone-DET (Task 1: Object Detection in Images - trainset 1.44 GB, valset 0.07 GB).
    Format per line:
    <bbox_left>,<bbox_top>,<bbox_width>,<bbox_height>,<score>,<category>,<truncation>,<occlusion>
    Categories: 1: pedestrian, 2: people, 3: bicycle, 4: car, 5: van, 6: truck, 7: tricycle, 8: awning-tricycle, 9: bus, 10: motor
    """
    def __init__(self, raw_dir: Optional[str] = None):
        self.raw_dir = raw_dir or config.visdrone_det_path
        self.class_map = config.visdrone_classes

    @staticmethod
    def parse_line(line: str) -> Optional[dict]:
        parts = [p.strip() for p in line.split(",") if p.strip()]
        if len(parts) < 6:
            return None
        try:
            bb_left = float(parts[0])
            bb_top = float(parts[1])
            bb_width = float(parts[2])
            bb_height = float(parts[3])
            score = float(parts[4])
            cat_id = int(parts[5])
            truncation = int(parts[6]) if len(parts) > 6 else 0
            occlusion = int(parts[7]) if len(parts) > 7 else 0

            # Ignore non-target categories (0 = ignored)
            if cat_id not in config.visdrone_classes:
                return None

            cls_name = config.visdrone_classes[cat_id]
            conf = score if score > 0.0 else 0.85
            return {
                "bbox": (bb_left, bb_top, bb_width, bb_height),
                "confidence": min(1.0, max(0.1, conf)),
                "class_name": cls_name,
                "truncation": truncation,
                "occlusion": occlusion
            }
        except (ValueError, IndexError):
            return None

    def to_unit_event(
        self,
        record: dict,
        frame_idx: int = 1,
        source_id: str = "drone-cam-alpha",
        zone: str = "OSM_MILITARY_RESTRICTED",
        base_time: Optional[datetime] = None
    ) -> CommonEnvelope:
        bb_left, bb_top, bb_width, bb_height = record["bbox"]
        t_base = base_time or datetime.now(timezone.utc)
        obs_dt = t_base + timedelta(milliseconds=frame_idx * 100.0)
        obs_iso = obs_dt.isoformat().replace("+00:00", "Z")

        # Aerial projection: Drone bounding box centers converted to metric coordinates
        center_x = (bb_left + bb_width / 2.0) / 10.0
        center_y = (bb_top + bb_height / 2.0) / 10.0
        lat, lon = meters_to_gps(center_x, center_y, config.osm_southern_zone_ref_lat, config.osm_southern_zone_ref_lon)

        event_payload = UnitEventPayload(
            event_id=str(uuid4()),
            source_id=source_id,
            parent_frame_id=f"visdrone-det-{frame_idx:06d}",
            model_id="yolov8-visdrone-det",
            model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            class_name=record["class_name"],
            track_id=f"visdrone-det-{frame_idx}-{int(bb_left)}",
            confidence=record["confidence"],
            region=BoundingRegion(
                x=bb_left,
                y=bb_top,
                width=bb_width,
                height=bb_height,
                zone=zone,
                spatial_coordinates=SpatialCoordinates(
                    x=round(center_x, 2),
                    y=round(center_y, 2),
                    z=15.0,  # Aerial altitude in meters
                    lat=lat,
                    lon=lon,
                    alt=15.0
                )
            ),
            observed_at=obs_iso,
            attributes={
                "dataset_source": "VisDrone-DET",
                "task": "Object Detection",
                "occlusion": record.get("occlusion", 0),
                "aerial_recon": True
            }
        )

        return CommonEnvelope(
            message_type="UnitEvent",
            schema_version="1.0.0",
            run_id=f"run-visdrone-det-{source_id}",
            producer="services/unit-ai/visdrone-det",
            produced_at=obs_iso,
            payload=event_payload.model_dump(by_alias=True)
        )


class VisDroneMOTAdapter:
    """
    Adapter for VisDrone-MOT (Task 4: Multi-Object Tracking - trainset 7.53 GB, valset 1.48 GB).
    Format per line:
    <frame_index>,<target_id>,<bbox_left>,<bbox_top>,<bbox_width>,<bbox_height>,<score>,<category>,<truncation>,<occlusion>
    """
    def __init__(self, raw_dir: Optional[str] = None):
        self.raw_dir = raw_dir or config.visdrone_mot_path
        self.class_map = config.visdrone_classes

    @staticmethod
    def parse_line(line: str) -> Optional[dict]:
        parts = [p.strip() for p in line.split(",") if p.strip()]
        if len(parts) < 8:
            return None
        try:
            frame_idx = int(parts[0])
            target_id = int(parts[1])
            bb_left = float(parts[2])
            bb_top = float(parts[3])
            bb_width = float(parts[4])
            bb_height = float(parts[5])
            score = float(parts[6])
            cat_id = int(parts[7])

            if cat_id not in config.visdrone_classes:
                return None

            cls_name = config.visdrone_classes[cat_id]
            conf = score if score > 0.0 else 0.88
            return {
                "frame": frame_idx,
                "target_id": f"visdrone-tr-{target_id:04d}",
                "bbox": (bb_left, bb_top, bb_width, bb_height),
                "confidence": min(1.0, max(0.1, conf)),
                "class_name": cls_name
            }
        except (ValueError, IndexError):
            return None

    def to_unit_event(
        self,
        record: dict,
        source_id: str = "drone-cam-alpha",
        zone: str = "OSM_AEROWAY_SECURE",
        base_time: Optional[datetime] = None
    ) -> CommonEnvelope:
        bb_left, bb_top, bb_width, bb_height = record["bbox"]
        frame_idx = record["frame"]
        t_base = base_time or datetime.now(timezone.utc)
        obs_dt = t_base + timedelta(milliseconds=frame_idx * 100.0)
        obs_iso = obs_dt.isoformat().replace("+00:00", "Z")

        # Aerial spatial center
        center_x = (bb_left + bb_width / 2.0) / 10.0
        center_y = (bb_top + bb_height / 2.0) / 10.0
        lat, lon = meters_to_gps(center_x, center_y, config.osm_southern_zone_ref_lat, config.osm_southern_zone_ref_lon)

        event_payload = UnitEventPayload(
            event_id=str(uuid4()),
            source_id=source_id,
            parent_frame_id=f"visdrone-mot-frame-{frame_idx:06d}",
            model_id="yolov8-visdrone-mot",
            model_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
            class_name=record["class_name"],
            track_id=record["target_id"],
            confidence=record["confidence"],
            region=BoundingRegion(
                x=bb_left,
                y=bb_top,
                width=bb_width,
                height=bb_height,
                zone=zone,
                spatial_coordinates=SpatialCoordinates(
                    x=round(center_x, 2),
                    y=round(center_y, 2),
                    z=25.0,  # Drone altitude
                    lat=lat,
                    lon=lon,
                    alt=25.0
                )
            ),
            observed_at=obs_iso,
            attributes={
                "dataset_source": "VisDrone-MOT",
                "task": "Multi-Object Tracking",
                "aerial_recon": True
            }
        )

        return CommonEnvelope(
            message_type="UnitEvent",
            schema_version="1.0.0",
            run_id=f"run-visdrone-mot-{source_id}",
            producer="services/unit-ai/visdrone-mot",
            produced_at=obs_iso,
            payload=event_payload.model_dump(by_alias=True)
        )

    def generate_synthetic_visdrone_mot_fixture(
        self,
        num_frames: int = 12,
        source_id: str = "drone-cam-alpha",
        zone: str = "OSM_AEROWAY_SECURE"
    ) -> List[CommonEnvelope]:
        """Generates realistic synthetic VisDrone aerial drone tracking events."""
        events = []
        base_time = datetime.now(timezone.utc)
        targets = [
            {"id": 1, "cls": "van", "x0": 200.0, "y0": 150.0, "w": 65.0, "h": 50.0, "dx": 5.0, "dy": 2.0},
            {"id": 2, "cls": "pedestrian", "x0": 180.0, "y0": 220.0, "w": 25.0, "h": 55.0, "dx": 1.2, "dy": 0.5},
            {"id": 3, "cls": "truck", "x0": 350.0, "y0": 120.0, "w": 85.0, "h": 60.0, "dx": -4.0, "dy": 1.0}
        ]

        for f in range(1, num_frames + 1):
            for t in targets:
                rec = {
                    "frame": f,
                    "target_id": f"visdrone-tr-{t['id']:04d}",
                    "bbox": (t["x0"] + (f * t["dx"]), t["y0"] + (f * t["dy"]), t["w"], t["h"]),
                    "confidence": 0.89,
                    "class_name": t["cls"]
                }
                events.append(self.to_unit_event(rec, source_id=source_id, zone=zone, base_time=base_time))
        return events


class DatasetRegistry:
    """
    Central inspector and registry for all 4 project datasets:
    1. MOT17.zip / MOT17Labels.zip
    2. VisDrone-DET (Task 1: Object Detection in Images)
    3. VisDrone-MOT (Task 4: Multi-Object Tracking)
    4. OpenStreetMap Southern Zone (.osm.pbf)
    """
    @classmethod
    def get_status_report(cls) -> dict:
        osm_resolver = OSMResolver()
        osm_meta = osm_resolver.get_dataset_metadata()

        return {
            "datasets": {
                "mot17": {
                    "archives": ["MOT17.zip", "MOT17Labels.zip"],
                    "role": "Ground-level pedestrian & vehicle multi-object tracking benchmark",
                    "license": "CC BY-NC-SA 4.0",
                    "path": config.mot17_path,
                    "is_present": os.path.exists(config.mot17_path),
                    "supported_classes": list(config.mot17_classes.values())
                },
                "visdrone_det": {
                    "archive": "VisDrone2019-DET",
                    "subsets": {
                        "trainset": "1.44 GB",
                        "valset": "0.07 GB"
                    },
                    "task": "Task 1: Object Detection in Images",
                    "license": "Non-commercial Research / Academic",
                    "path": config.visdrone_det_path,
                    "is_present": os.path.exists(config.visdrone_det_path),
                    "supported_classes": list(config.visdrone_classes.values())
                },
                "visdrone_mot": {
                    "archive": "VisDrone2019-MOT",
                    "subsets": {
                        "trainset": "7.53 GB",
                        "valset": "1.48 GB"
                    },
                    "task": "Task 4: Multi-Object Tracking",
                    "license": "Non-commercial Research / Academic",
                    "path": config.visdrone_mot_path,
                    "is_present": os.path.exists(config.visdrone_mot_path),
                    "supported_classes": list(config.visdrone_classes.values())
                },
                "openstreetmap_southern_zone": {
                    "file": "southern-zone.osm.pbf",
                    "expected_size_mb": 532.0,
                    "source": "Geofabrik Regional Extract (Southern Zone)",
                    "role": "Geospatial zone boundaries, coordinates projection & operational geofences",
                    "license": "ODbL",
                    "path": config.osm_southern_zone_path,
                    "is_present": osm_meta["is_present"],
                    "reference_origin": osm_meta["reference_origin"],
                    "geofence_zones": osm_meta["geofence_zones"]
                }
            },
            "status": "CONFIGURED_FOR_AIR_GAP_INGESTION"
        }

