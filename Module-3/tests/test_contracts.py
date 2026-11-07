import json
import os
import jsonschema
import pytest
from src.models import (
    CommonEnvelope,
    DomainAlertPayload,
    UnitEventPayload,
    SourceHealthPayload,
    ServiceHealthPayload,
    RiskLevel,
    SpatialEstimate
)


def load_schema(schema_name: str) -> dict:
    candidates = [
        os.path.abspath(os.path.join(os.path.dirname(__file__), "../contracts", schema_name)),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "../../contracts", schema_name)),
        os.path.abspath(os.path.join(os.path.dirname(__file__), "../../../contracts", schema_name)),
    ]
    for path in candidates:
        if os.path.exists(path):
            with open(path, "r") as f:
                return json.load(f)
    raise FileNotFoundError(f"Schema {schema_name} not found in candidate paths: {candidates}")


def test_domain_alert_schema_conformance():
    schema = load_schema("domain_alert.schema.json")

    alert = DomainAlertPayload(
        alert_id="a0000000-0000-4000-8000-000000000001",
        fusion_run_id="r0000000-0000-4000-8000-000000000001",
        primary_class="backpack",
        zone="RESTRICTED_ZONE_ALPHA",
        risk_level=RiskLevel.HIGH,
        risk_score=0.78,
        confidence=0.86,
        supporting_event_ids=["e0000000-0000-4000-8000-000000000001"],
        contradicting_event_ids=[],
        participating_sources=["cam-01"],
        spatial_estimate=SpatialEstimate(x=2.5, y=3.0, z=0.0, zone="RESTRICTED_ZONE_ALPHA", uncertainty_radius_m=0.4),
        explanation="Detected BACKPACK in RESTRICTED_ZONE_ALPHA.",
        missing_evidence=[],
        evidence_hash="sha256:e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855",
        created_at="2026-09-25T10:00:00Z",
        valid_until="2026-09-25T10:00:30Z"
    )

    alert_dict = alert.model_dump()
    # Must not raise jsonschema.ValidationError
    jsonschema.validate(instance=alert_dict, schema=schema)


def test_envelope_schema_conformance():
    schema = load_schema("envelope.schema.json")

    env = CommonEnvelope(
        message_id="m0000000-0000-4000-8000-000000000001",
        message_type="DomainAlert",
        schema_version="1.0.0",
        run_id="r0000000-0000-4000-8000-000000000001",
        producer="services/domain-fusion",
        produced_at="2026-09-25T10:00:00Z",
        correlation_id="c0000000-0000-4000-8000-000000000001",
        causation_id="f0000000-0000-4000-8000-000000000001",
        payload={"alert_id": "test"}
    )

    env_dict = env.model_dump()
    jsonschema.validate(instance=env_dict, schema=schema)


def test_envelope_correlation_id_validation():
    schema = load_schema("envelope.schema.json")
    env = CommonEnvelope(
        message_id="m0000000-0000-4000-8000-000000000001",
        message_type="DomainAlert",
        schema_version="1.0.0",
        run_id="r0000000-0000-4000-8000-000000000001",
        producer="services/domain-fusion",
        produced_at="2026-09-25T10:00:00Z",
        correlation_id=None,
        causation_id=None,
        payload={"alert_id": "test"}
    )
    assert env.correlation_id is not None
    assert isinstance(env.correlation_id, str)
    assert len(env.correlation_id) > 0
    assert env.causation_id is not None
    assert isinstance(env.causation_id, str)
    assert len(env.causation_id) > 0
    env_dict = env.model_dump()
    jsonschema.validate(instance=env_dict, schema=schema)
