import json
import pytest
from pathlib import Path
from uuid import UUID

from module1.schemas import SourceFrame, SourceHealth
from module1.config import SCHEMA_VERSION


def test_module6_consumer_contract_validation():
    """
    Simulates a Module 6 consumer validating incoming Module 1 events against
    expected fields, data types, UUID formats, UTC ISO-8601 timestamps,
    and SHA-256 pattern constraints without modifying Module 6.
    """
    # 1. Test SourceFrame Consumption & Contract Validation
    raw_source_frame = {
        "event_id": "7baf81da-c26e-4296-914c-74875722aaaf",
        "source_id": "replay-lab-01",
        "captured_at": "2026-11-01T06:06:35.000000Z",
        "received_at": "2026-11-01T06:06:35.551756Z",
        "frame_ref": "data/frames/replay-lab-01/000001.jpg",
        "sequence": 1,
        "checksum": "sha256:a2267a1945e21de4216e1f274c6e676e614d1ca8addcc3bd77f6074afa4df5ed",
        "authorization_status": "authorized",
        "schema_version": "v1",
    }

    # Module 6 parses the frame using schema validation
    frame = SourceFrame(**raw_source_frame)
    assert isinstance(frame.event_id, UUID)
    assert frame.source_id == "replay-lab-01"
    assert frame.sequence == 1
    assert frame.checksum.startswith("sha256:")
    assert len(frame.checksum) == 71
    assert frame.authorization_status == "authorized"
    assert frame.schema_version == SCHEMA_VERSION

    # Confirm JSON schema compliance (required keys)
    schema_path = Path(__file__).resolve().parents[1] / "schemas" / "source_frame.schema.json"
    schema_data = json.loads(schema_path.read_text(encoding="utf-8"))
    required_keys = set(schema_data["required"])
    assert required_keys.issubset(frame.model_dump().keys())

    # 2. Test SourceHealth Consumption & Contract Validation
    raw_source_health = {
        "event_id": "6b8ec9ff-caa9-4f38-ade4-e8529040ff86",
        "source_id": "replay-lab-01",
        "state": "active",
        "last_seen": "2026-11-01T06:16:48.084351Z",
        "frame_rate": 1.0,
        "time_offset_ms": 15.2,
        "drop_count": 0,
        "reason": None,
    }

    health = SourceHealth(**raw_source_health)
    assert isinstance(health.event_id, UUID)
    assert health.state == "active"
    assert health.is_healthy is True
    assert health.drop_count == 0

    health_schema_path = Path(__file__).resolve().parents[1] / "schemas" / "source_health.schema.json"
    health_schema_data = json.loads(health_schema_path.read_text(encoding="utf-8"))
    required_health_keys = set(health_schema_data["required"])
    assert required_health_keys.issubset(health.model_dump().keys())

