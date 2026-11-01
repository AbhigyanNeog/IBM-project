"""Unit and integration tests for Upstream Adapters and Collector (Stage 1).

Verifies:
1. Normalization adapters preserve all original IDs, timestamps, evidence hashes, and provenance.
2. No fake coordinates are generated for logical entities.
3. Real georeferenced coordinates from Module 3 (Bangalore OSM geofence) are preserved.
4. UpstreamCollector aggregates real data from Modules 1-4 with full offline resilience.
5. De-duplication prevents duplicate StateDeltas and version increments.
6. Integration REST endpoints (/api/v1/integrations/status and /api/v1/integrations/poll).
"""

import pytest
from fastapi.testclient import TestClient

from app.adapters.upstream_adapters import (
    extract_entity_from_module3_alert,
    normalize_module1_event,
    normalize_module1_source,
    normalize_module2_event,
    normalize_module3_alert,
    normalize_module4_recommendation,
)
from app.integrations.upstream_collector import UpstreamCollector
from app.main import create_app
from app.models.internal_state import EntityStatus, StateOperation
from app.projector.state_projector import StateProjector


def test_normalize_module1_source() -> None:
    source_sample = {
        "source_id": "replay-lab-01",
        "type": "replay",
        "owner": "module1",
        "permitted_purpose": "controlled Module 1 replay testing",
        "expected_location": "local-test-lab",
        "enabled": True,
        "retention": "test-only",
        "registration_timestamp": "2026-11-01T06:10:30.747377+00:00",
    }
    health_sample = {
        "event_id": "1525d8fd-6ff2-4331-ae27-55f8967d4ce1",
        "source_id": "replay-lab-01",
        "state": "active",
        "last_seen": "2026-09-25T09:26:22.247357Z",
        "frame_rate": 1.0,
        "time_offset_ms": -229909.692,
        "drop_count": 0,
        "reason": None,
    }

    entity = normalize_module1_source(source_sample, latest_health=health_sample)
    assert entity.entity_id == "sensor-replay-lab-01"
    assert entity.entity_type == "sensor"
    assert entity.source_id == "replay-lab-01"
    assert entity.status == EntityStatus.ACTIVE
    assert entity.confidence == 1.0
    assert entity.coordinates is None  # Zero fake coordinates
    assert entity.attributes["source_module"] == "Module 1"
    assert entity.attributes["owner"] == "module1"
    assert entity.attributes["latest_health"]["frame_rate"] == 1.0
    assert "event:1525d8fd-6ff2-4331-ae27-55f8967d4ce1" in entity.evidence_hashes


def test_normalize_module1_event() -> None:
    frame_sample = {
        "event_id": "2b8a60f3-5b9f-4b5a-a43c-ffbaf25630aa",
        "source_id": "replay-lab-01",
        "captured_at": "2026-09-25T09:30:12.123456Z",
        "received_at": "2026-09-25T09:26:22.213764Z",
        "frame_ref": "data/frames/replay-lab-01/000001.jpg",
        "sequence": 1,
        "checksum": "sha256:a2267a1945e21de4216e1f274c6e676e614d1ca8addcc3bd77f6074afa4df5ed",
        "authorization_status": "authorized",
        "schema_version": "v1",
    }
    entity = normalize_module1_event(frame_sample)
    assert entity.entity_id == "frame-replay-lab-01-2b8a60f3-5b9f-4b5a-a43c-ffbaf25630aa"
    assert entity.entity_type == "frame"
    assert entity.source_id == "replay-lab-01"
    assert entity.status == EntityStatus.ACTIVE
    assert entity.confidence == 1.0
    assert entity.coordinates is None
    assert entity.evidence_hashes == ["sha256:a2267a1945e21de4216e1f274c6e676e614d1ca8addcc3bd77f6074afa4df5ed"]
    assert entity.attributes["source_module"] == "Module 1"
    assert entity.attributes["sequence"] == 1


def test_normalize_module2_event() -> None:
    unit_evt = {
        "event_id": "c95c6588-f7b3-47de-9244-246a8a5563cb",
        "parent_frame_id": "frame-001",
        "model_id": "yolov8n",
        "model_hash": "sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        "class": "chair",
        "track_id": "track-12",
        "confidence": 0.88,
        "region": {"x": 0.68, "y": 0.29, "width": 0.18, "height": 0.45},
        "observed_at": "2026-09-28T05:36:23.518Z",
        "source_id": "tabletop-demo",
    }
    entity = normalize_module2_event(unit_evt)
    assert entity.entity_id == "track-track-12"
    assert entity.entity_type == "chair"
    assert entity.source_id == "tabletop-demo"
    assert entity.confidence == 0.88
    assert entity.status == EntityStatus.ACTIVE
    assert entity.coordinates == {"x": 0.68, "y": 0.29}  # Image coordinates preserved, not fake lat/lon
    assert entity.evidence_hashes == ["sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855"]
    assert entity.attributes["source_module"] == "Module 2"


def test_normalize_module3_alert_and_spatial_threat() -> None:
    alert_sample = {
        "alert_id": "ALT-OSM-SZ-001",
        "fusion_run_id": "77777777-0000-4000-8000-000000000004",
        "primary_class": "van",
        "zone": "OSM_MILITARY_RESTRICTED",
        "risk_level": "HIGH",
        "risk_score": 0.88,
        "confidence": 0.90,
        "supporting_event_ids": ["e4444444-0001-4000-8000-000000000001"],
        "contradicting_event_ids": [],
        "participating_sources": ["drone-cam-alpha"],
        "spatial_estimate": {
            "x": 200.0,
            "y": 200.0,
            "z": 20.0,
            "zone": "OSM_MILITARY_RESTRICTED",
            "uncertainty_radius_m": 0.5,
            "lat": 12.973397,
            "lon": 77.596443,
            "alt": 20.0,
            "geodetic_crs": "EPSG:4326",
        },
        "explanation": "Multi-source corroboration of unauthorized vehicle.",
        "missing_evidence": [],
        "evidence_hash": "sha256:d8a2130e52b2f6942ad70c4b77f8846983ff82c2b3e80e9df77cb01956f1dc79",
        "created_at": "2026-09-25T11:30:02.000Z",
        "valid_until": "2026-09-25T12:30:00.000Z",
        "status": "ACTIVE",
    }
    alert = normalize_module3_alert(alert_sample)
    assert alert.alert_id == "ALT-OSM-SZ-001"
    assert alert.risk_level == "HIGH"
    assert alert.confidence == 0.90
    assert alert.evidence_hash == "sha256:d8a2130e52b2f6942ad70c4b77f8846983ff82c2b3e80e9df77cb01956f1dc79"
    assert alert.attributes["source_module"] == "Module 3"
    assert alert.attributes["zone"] == "OSM_MILITARY_RESTRICTED"

    # Verify spatial threat extraction with real Bangalore coordinates
    spatial_entity = extract_entity_from_module3_alert(alert_sample)
    assert spatial_entity is not None
    assert spatial_entity.entity_id == "threat-ALT-OSM-SZ-001"
    assert spatial_entity.entity_type == "van"
    assert spatial_entity.coordinates == {"lat": 12.973397, "lon": 77.596443, "alt": 20.0}
    assert spatial_entity.confidence == 0.90
    assert spatial_entity.attributes["zone"] == "OSM_MILITARY_RESTRICTED"


def test_normalize_module4_recommendation() -> None:
    rec_sample = {
        "recommendation_id": "REC-OSM-SZ-001",
        "alert_ids": ["ALT-OSM-SZ-001"],
        "proposed_task": "inspect area",
        "rationale": "High-risk vehicle in restricted sector.",
        "evidence_hash": "sha256:d8a2130e52b2f6942ad70c4b77f8846983ff82c2b3e80e9df77cb01956f1dc79",
        "policy_version": "1.0.0",
        "status": "Pending Review",
        "valid_until": "2026-09-25T12:00:00.000Z",
        "created_at": "2026-09-25T11:30:05.000Z",
        "upstream_evidence_hashes": [
            "sha256:d8a2130e52b2f6942ad70c4b77f8846983ff82c2b3e80e9df77cb01956f1dc79"
        ],
    }
    rec = normalize_module4_recommendation(rec_sample)
    assert rec.recommendation_id == "REC-OSM-SZ-001"
    assert rec.alert_ids == ["ALT-OSM-SZ-001"]
    assert rec.proposed_task == "inspect area"
    assert rec.status == "Pending Review"
    assert rec.attributes["gate_status"] == "LOCKED (Stage 1 Read-Only)"
    assert rec.attributes["source_module"] == "Module 4"


@pytest.mark.asyncio
async def test_upstream_collector_orchestration_and_deduplication() -> None:
    projector = StateProjector(operational_mode="offline")
    collector = UpstreamCollector(projector=projector)

    # 1. First collection run
    summary1 = await collector.collect_all()
    assert summary1["total_entities"] > 0
    assert summary1["total_alerts"] > 0
    assert summary1["total_recommendations"] > 0

    first_version = projector.stream_version
    assert first_version > 0

    snapshot1 = projector.get_snapshot()
    # Module 1 sensors
    assert "sensor-replay-lab-01" in snapshot1.entities
    # Module 2 tracks or tabletop detections
    m2_entities = [e for e in snapshot1.entities.values() if e.attributes.get("source_module") == "Module 2"]
    assert len(m2_entities) > 0
    # Module 3 spatial threat with Bangalore coordinates
    assert "threat-ALT-OSM-SZ-001" in snapshot1.entities
    bangalore_threat = snapshot1.entities["threat-ALT-OSM-SZ-001"]
    assert bangalore_threat.coordinates["lat"] == 12.973397
    assert bangalore_threat.coordinates["lon"] == 77.596443

    # Module 3 alerts
    assert "ALT-OSM-SZ-001" in snapshot1.alerts
    # Module 4 recommendations
    assert "REC-OSM-SZ-001" in snapshot1.recommendations

    # 2. Second collection run must be de-duplicated: stream version does not advance
    initial_ver = projector.stream_version
    summary2 = await collector.collect_all()
    second_ver = projector.stream_version
    if second_ver != initial_ver:
        deltas = projector.get_deltas_since(initial_ver)
        print("\nUnexpected deltas in second run:")
        for d in (deltas or []):
            print(f"  entity_type={d.entity_type}, entity_id={d.entity_id}")
    assert second_ver == initial_ver
    assert summary2["total_entities"] == summary1["total_entities"]


def test_integrations_rest_api() -> None:
    app_instance = create_app()
    client = TestClient(app_instance)

    # 1. Initial status before polling
    res_status = client.get("/api/v1/integrations/status")
    assert res_status.status_code == 200
    status_data = res_status.json()
    assert "modules" in status_data
    assert "module1" in status_data["modules"]

    # 2. Trigger poll via POST endpoint
    res_poll = client.post("/api/v1/integrations/poll")
    assert res_poll.status_code == 200
    poll_data = res_poll.json()
    assert poll_data["status"] == "SUCCESS"
    assert poll_data["summary"]["total_entities"] > 0

    # 3. Snapshot endpoint now reflects populated operational picture
    res_snap = client.get("/api/v1/state/snapshot")
    assert res_snap.status_code == 200
    snap_data = res_snap.json()
    assert snap_data["stream_version"] > 0
    assert len(snap_data["entities"]) > 0
    assert len(snap_data["alerts"]) > 0
    assert len(snap_data["recommendations"]) > 0
