import asyncio
import json
import logging
import os
import sys
from datetime import datetime, timezone
from typing import Callable, Dict, List, Optional
from uuid import uuid4

sys.path.insert(0, os.path.abspath(os.path.join(os.path.dirname(__file__), "..")))

try:
    from .models import (
        CommonEnvelope,
        UnitEventPayload,
        SourceHealthPayload,
        DomainAlertPayload,
        ServiceHealthPayload,
        ServiceHealthDetails,
        AlertStatus,
        RiskLevel
    )
    from .config import config
    from .entity_matcher import EntityMatcher, parse_iso_utc
    from .fusion_engine import FusionEngine
    from .risk_scorer import RiskScorer
    from .explainability import ExplainabilityGenerator
    from .expiry_manager import ExpiryManager
    from .osm_resolver import OSMResolver
    from .dataset_adapters import DatasetRegistry
except (ImportError, ValueError):
    from src.models import (
        CommonEnvelope,
        UnitEventPayload,
        SourceHealthPayload,
        DomainAlertPayload,
        ServiceHealthPayload,
        ServiceHealthDetails,
        AlertStatus,
        RiskLevel
    )
    from src.config import config
    from src.entity_matcher import EntityMatcher, parse_iso_utc
    from src.fusion_engine import FusionEngine
    from src.risk_scorer import RiskScorer
    from src.explainability import ExplainabilityGenerator
    from src.expiry_manager import ExpiryManager
    from src.osm_resolver import OSMResolver
    from src.dataset_adapters import DatasetRegistry

logger = logging.getLogger("domain_fusion_service")


class DomainFusionService:
    def __init__(self):
        self.entity_matcher = EntityMatcher()
        self.fusion_engine = FusionEngine()
        self.risk_scorer = RiskScorer()
        self.explainability_gen = ExplainabilityGenerator()
        self.expiry_manager = ExpiryManager()
        self.osm_resolver = OSMResolver()

        self.events_processed_count: int = 0
        self.alerts_generated_count: int = 0
        self.start_time: datetime = datetime.now(timezone.utc)
        self.publish_callback: Optional[Callable[[str, dict], None]] = None
        self.alert_history: List[DomainAlertPayload] = []

    def set_publisher(self, callback: Callable[[str, dict], None]):
        """Sets the publisher callback (NATS or Mock dispatcher)."""
        self.publish_callback = callback

    def process_unit_event(self, envelope: CommonEnvelope) -> Optional[DomainAlertPayload]:
        """
        Main pipeline entrypoint for UnitEvent messages.
        Ingests events from MOT17 ground sensors, VisDrone aerial drones, or lab streams.
        """
        self.events_processed_count += 1
        unit_event = UnitEventPayload(**envelope.payload)

        # 0. OpenStreetMap Southern Zone Geofence Resolution
        if unit_event.region.zone in [None, "", "ZONE_DEFAULT"]:
            resolved_zone = self.osm_resolver.resolve_from_spatial(
                unit_event.region.spatial_coordinates,
                fallback_zone="ZONE_DEFAULT"
            )
            unit_event.region.zone = resolved_zone

        # 1. Spatiotemporal Entity Matching & Clustering
        cluster = self.entity_matcher.match_and_cluster(unit_event)

        # 2. Multi-Source Evidence Fusion
        now_dt = datetime.now(timezone.utc)
        fused_conf, spatial_est, sources = self.fusion_engine.fuse_provenance_weighted(
            cluster, current_time=now_dt
        )

        # 3. Decoupled Operational Risk Scoring
        risk_lvl, risk_score = self.risk_scorer.calculate_risk(cluster, current_time=now_dt)

        # 4. Filter out very low confidence noise
        if fused_conf < config.min_confidence_to_alert:
            return None

        # 5. Explainable Lineage Generation
        explanation, missing = self.explainability_gen.generate_explanation(
            cluster=cluster,
            risk_level=risk_lvl,
            risk_score=risk_score,
            fused_confidence=fused_conf,
            participating_sources=sources,
            source_health_registry=self.fusion_engine.source_health
        )

        # 6. Build Supporting & Contradicting IDs
        supporting_ids = [ev.event_id for ev in cluster.supporting_events]
        contradicting_ids = [ev.event_id for ev in cluster.contradicting_events]

        # 7. Calculate Canonical Evidence Hash
        ev_hash = DomainAlertPayload.calculate_evidence_hash(
            supporting_event_ids=supporting_ids,
            contradicting_event_ids=contradicting_ids,
            risk_score=risk_score,
            confidence=fused_conf
        )

        # 8. Alert Creation & Lifecycle
        alert_id = str(uuid4())
        created_at_iso = now_dt.isoformat().replace("+00:00", "Z")
        valid_until_iso = self.expiry_manager.compute_valid_until(now_dt)

        domain_alert = DomainAlertPayload(
            alert_id=alert_id,
            fusion_run_id=envelope.run_id,
            primary_class=cluster.primary_class,
            zone=cluster.zone,
            risk_level=risk_lvl,
            risk_score=risk_score,
            confidence=fused_conf,
            supporting_event_ids=supporting_ids,
            contradicting_event_ids=contradicting_ids,
            participating_sources=sources,
            spatial_estimate=spatial_est,
            explanation=explanation,
            missing_evidence=missing,
            evidence_hash=ev_hash,
            created_at=created_at_iso,
            valid_until=valid_until_iso,
            status=AlertStatus.ACTIVE
        )

        # Register with Expiry Manager
        self.expiry_manager.register_alert(domain_alert)
        self.alerts_generated_count += 1
        self.alert_history.append(domain_alert)

        # Publish via NATS or Mock if configured
        if self.publish_callback:
            out_envelope = CommonEnvelope(
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id=envelope.run_id,
                correlation_id=envelope.correlation_id,
                causation_id=envelope.message_id,
                payload=domain_alert.model_dump(mode="json")
            )
            self.publish_callback(config.domain_alert_subject, out_envelope.model_dump(mode="json"))

        return domain_alert

    def ingest_dataset_batch(self, events: List[CommonEnvelope]) -> List[DomainAlertPayload]:
        """Ingests a series of events from a dataset adapter and returns generated alerts."""
        alerts = []
        for ev in events:
            alert = self.process_unit_event(ev)
            if alert:
                alerts.append(alert)
        return alerts

    def process_source_health(self, envelope: CommonEnvelope) -> List[DomainAlertPayload]:
        """
        Updates camera status and handles degradation of active alerts.
        """
        health_payload = SourceHealthPayload(**envelope.payload)
        self.fusion_engine.update_source_health(health_payload)

        # Downgrade any alerts that relied on this degraded source
        affected = self.expiry_manager.handle_source_degradation(health_payload)
        for alert in affected:
            if self.publish_callback:
                out_envelope = CommonEnvelope(
                    message_type="DomainAlert",
                    schema_version="1.0.0",
                    run_id=envelope.run_id,
                    correlation_id=envelope.correlation_id,
                    causation_id=envelope.message_id,
                    payload=alert.model_dump(mode="json")
                )
                self.publish_callback(config.domain_alert_subject, out_envelope.model_dump(mode="json"))
        return affected

    def get_service_health(self) -> ServiceHealthPayload:
        uptime = (datetime.now(timezone.utc) - self.start_time).total_seconds()
        details = ServiceHealthDetails(
            active_alerts_count=len(self.expiry_manager.active_alerts),
            registered_sources=list(self.fusion_engine.source_health.keys()),
            events_processed=self.events_processed_count,
            uptime_seconds=round(uptime, 2),
            fusion_engine_mode="PROVENANCE_WEIGHTED",
            datasets_configured=[
                "MOT17.zip",
                "MOT17Labels.zip",
                "VisDrone-DET",
                "VisDrone-MOT",
                "OpenStreetMap-Geofabrik-Southern-Zone"
            ]
        )
        return ServiceHealthPayload(
            state="HEALTHY",
            version=config.version,
            details=details
        )

    def get_dataset_status(self) -> dict:
        """Returns provenance and storage status for all 4 project datasets."""
        return DatasetRegistry.get_status_report()
