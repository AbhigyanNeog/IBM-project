import asyncio
import json
import logging
import os
import sys
import time
from datetime import datetime, timezone
from typing import Any, Callable, Dict, List, Optional, Tuple, Union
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
        RiskLevel,
        SpatialCoordinates,
    )
    from .config import config
    from .entity_matcher import EntityMatcher, parse_iso_utc
    from .fusion_engine import FusionEngine
    from .risk_scorer import RiskScorer
    from .explainability import ExplainabilityGenerator
    from .expiry_manager import ExpiryManager
    from .osm_resolver import OSMResolver
    from .dataset_adapters import DatasetRegistry
    from .camera_registry import CameraRegistry
    from .geolocalization import PhotogrammetricLocalizationEngine
    from .anomaly_fusion import (
        AnomalyFusionAdapter,
        FusionMethod,
        UnifiedAnomalyEvidence,
        parse_timestamp_safe,
        KINEMATIC_MODEL_NAME,
        KINEMATIC_MODEL_VERSION,
        DEFAULT_KINEMATIC_ONNX_HASH,
    )
    from .temporal_gating import TemporalAnomalyFilter
    from .anomaly_detector import TemporalAnomalyDetector, AnomalyResult
    from .shadow_observability import (
        StructuredShadowRecord,
        ShadowMetricsCollector,
        extract_contributing_signals,
        SHADOW_MODE_LABEL,
        SHADOW_OUTPUT_LABEL,
    )
except (ImportError, ValueError):
    from src.models import (
        CommonEnvelope,
        UnitEventPayload,
        SourceHealthPayload,
        DomainAlertPayload,
        ServiceHealthPayload,
        ServiceHealthDetails,
        AlertStatus,
        RiskLevel,
        SpatialCoordinates,
    )
    from src.config import config
    from src.entity_matcher import EntityMatcher, parse_iso_utc
    from src.fusion_engine import FusionEngine
    from src.risk_scorer import RiskScorer
    from src.explainability import ExplainabilityGenerator
    from src.expiry_manager import ExpiryManager
    from src.osm_resolver import OSMResolver
    from src.dataset_adapters import DatasetRegistry
    from src.camera_registry import CameraRegistry
    from src.geolocalization import PhotogrammetricLocalizationEngine
    from src.anomaly_fusion import (
        AnomalyFusionAdapter,
        FusionMethod,
        UnifiedAnomalyEvidence,
        parse_timestamp_safe,
        KINEMATIC_MODEL_NAME,
        KINEMATIC_MODEL_VERSION,
        DEFAULT_KINEMATIC_ONNX_HASH,
    )
    from src.temporal_gating import TemporalAnomalyFilter
    from src.anomaly_detector import TemporalAnomalyDetector, AnomalyResult
    from src.shadow_observability import (
        StructuredShadowRecord,
        ShadowMetricsCollector,
        extract_contributing_signals,
        SHADOW_MODE_LABEL,
        SHADOW_OUTPUT_LABEL,
    )

logger = logging.getLogger("domain_fusion_service")


class DomainFusionService:
    def __init__(self):
        self.entity_matcher = EntityMatcher()
        self.fusion_engine = FusionEngine()
        self.risk_scorer = RiskScorer()
        self.explainability_gen = ExplainabilityGenerator()
        self.expiry_manager = ExpiryManager()
        self.osm_resolver = OSMResolver()
        self.camera_registry = CameraRegistry()
        self.localization_engine = PhotogrammetricLocalizationEngine(camera_registry=self.camera_registry)

        # Stage 1 & 2: Kinematic Shadow-Mode Anomaly Pipeline (Disabled by default)
        self.enable_shadow_mode: bool = getattr(config, "enable_shadow_anomaly_fusion", False)
        self.shadow_max_drift_seconds: float = getattr(config, "shadow_temporal_drift_seconds", 5.0)
        self.fusion_adapter = AnomalyFusionAdapter(max_temporal_drift_seconds=self.shadow_max_drift_seconds)
        self.temporal_filter = TemporalAnomalyFilter()
        self.shadow_metrics = ShadowMetricsCollector()
        try:
            self.anomaly_detector: Optional[TemporalAnomalyDetector] = TemporalAnomalyDetector()
        except Exception as exc:
            logger.warning("Could not initialize TemporalAnomalyDetector: %s. Using heuristic fallback.", exc)
            self.anomaly_detector = None
            self.shadow_metrics.record_detector_init_failure()

        self.shadow_evidence_history: List[Dict[str, Any]] = []
        self.latest_shadow_by_track: Dict[str, Dict[str, Any]] = {}
        self.latest_shadow_by_event: Dict[str, Dict[str, Any]] = {}
        self.max_shadow_history: int = 1000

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

        # 0. Photogrammetric Georeferencing & Ground Projection
        loc_res = self.localization_engine.localize_unit_event(unit_event)
        if loc_res.status in ("localized", "estimated") and loc_res.latitude is not None and loc_res.longitude is not None:
            unit_event.region.spatial_coordinates = SpatialCoordinates(
                x=loc_res.relative_east_m or 0.0,
                y=loc_res.relative_north_m or 0.0,
                z=0.0,
                lat=loc_res.latitude,
                lon=loc_res.longitude,
                alt=loc_res.altitude,
            )

        # Attach geolocalization outcome to event attributes
        if not unit_event.attributes:
            unit_event.attributes = {}
        unit_event.attributes["geolocalization"] = loc_res.to_dict()

        # SHADOW-MODE: Execute Stage 1 Kinematic Anomaly Pipeline (Non-blocking, fails safe)
        shadow_evidence_record = self._run_shadow_kinematic_anomaly(unit_event, envelope, loc_res)
        if shadow_evidence_record:
            unit_event.attributes["shadow_anomaly_evidence"] = shadow_evidence_record

        # 1. OpenStreetMap Southern Zone Geofence Resolution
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
            status=AlertStatus.ACTIVE,
            shadow_evidence=shadow_evidence_record,
        )

        # Register with Expiry Manager
        self.expiry_manager.register_alert(domain_alert)
        self.alerts_generated_count += 1
        self.alert_history.append(domain_alert)

        # Publish via NATS or Mock if configured
        if self.publish_callback:
            corr_id = (
                envelope.correlation_id
                if (envelope.correlation_id and str(envelope.correlation_id).strip())
                else (supporting_ids[0] if supporting_ids else domain_alert.alert_id)
            )
            cause_id = (
                envelope.message_id
                if (envelope.message_id and str(envelope.message_id).strip())
                else (supporting_ids[0] if supporting_ids else domain_alert.alert_id)
            )
            out_envelope = CommonEnvelope(
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id=envelope.run_id or "run-domain-fusion",
                correlation_id=corr_id,
                causation_id=cause_id,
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
                corr_id = (
                    envelope.correlation_id
                    if (envelope.correlation_id and str(envelope.correlation_id).strip())
                    else alert.alert_id
                )
                cause_id = (
                    envelope.message_id
                    if (envelope.message_id and str(envelope.message_id).strip())
                    else alert.alert_id
                )
                out_envelope = CommonEnvelope(
                    message_type="DomainAlert",
                    schema_version="1.0.0",
                    run_id=envelope.run_id or "run-domain-fusion",
                    correlation_id=corr_id,
                    causation_id=cause_id,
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

    # --------------------------------------------------------------------------
    # Stage 1: Kinematic Shadow-Mode Anomaly Pipeline
    # --------------------------------------------------------------------------

    def _run_shadow_kinematic_anomaly(
        self,
        unit_event: UnitEventPayload,
        envelope: CommonEnvelope,
        loc_res: Optional[Any] = None,
    ) -> Optional[Dict[str, Any]]:
        """
        Executes Module 3 kinematic anomaly scoring in strictly non-blocking shadow mode.
        Fails safely without interrupting baseline event processing.
        """
        if not getattr(self, "enable_shadow_mode", False):
            try:
                self.shadow_metrics.record_event_skipped()
            except Exception:
                pass
            return None

        t_start = time.perf_counter()
        source_id = unit_event.source_id or "unknown-source"
        track_id = unit_event.track_id or "unknown-track"
        event_id = unit_event.event_id

        try:
            self.shadow_metrics.record_event_processed()
        except Exception:
            pass

        try:
            # 1. Check kinematic features presence & extract contributing signals
            attributes = unit_event.attributes or {}
            kinematics_data = attributes.get("kinematics")
            contributing_signals = extract_contributing_signals(kinematics_data)

            failure_reason: Optional[str] = None
            suppression_reason: Optional[str] = None

            if not kinematics_data:
                failure_reason = "Missing kinematics in attributes"
                try:
                    self.shadow_metrics.record_missing_or_invalid_input()
                except Exception:
                    pass
            elif not isinstance(kinematics_data, dict):
                failure_reason = "Invalid kinematics attribute format (expected dict)"
                try:
                    self.shadow_metrics.record_missing_or_invalid_input()
                except Exception:
                    pass

            # 2. Extract timestamp and drift check
            ref_iso, ref_epoch = parse_timestamp_safe(unit_event.observed_at or envelope.produced_at)
            now_epoch = time.time()
            temporal_drift = abs(now_epoch - ref_epoch)
            is_stale = temporal_drift > self.shadow_max_drift_seconds
            staleness_reason = (
                f"Temporal drift {temporal_drift:.2f}s exceeds threshold {self.shadow_max_drift_seconds:.1f}s"
                if is_stale
                else None
            )
            if is_stale:
                suppression_reason = staleness_reason
                try:
                    self.shadow_metrics.record_gated_event()
                except Exception:
                    pass

            # 3. Score kinematic trajectory via TemporalAnomalyDetector if available
            kinematic_score: Optional[float] = None
            anomaly_result: Optional[AnomalyResult] = None
            inference_latency_ms: Optional[float] = None
            model_version = KINEMATIC_MODEL_VERSION
            model_backend = "unknown"

            if self.anomaly_detector is not None and kinematics_data and isinstance(kinematics_data, dict):
                try:
                    event_dict = unit_event.model_dump(by_alias=True)
                    anomaly_result = self.anomaly_detector.score_kinematic_trajectory(event_dict)
                    kinematic_score = anomaly_result.anomaly_score
                    inference_latency_ms = anomaly_result.latency_ms
                    model_version = anomaly_result.model_version
                    model_backend = anomaly_result.model_backend
                except Exception as det_err:
                    logger.debug("Shadow anomaly detector inference failure on %s: %s", track_id, det_err)
                    kinematic_score = None
                    inference_latency_ms = None
                    failure_reason = f"Detector error: {det_err}"
                    try:
                        self.shadow_metrics.record_inference_failure()
                    except Exception:
                        pass
            elif self.anomaly_detector is None:
                failure_reason = "Anomaly detector not initialized"
                try:
                    self.shadow_metrics.record_detector_init_failure()
                except Exception:
                    pass

            # 4. Temporal Gating & Hysteresis Filtering
            gating_status = "STALE_GATED" if is_stale else ("UNAVAILABLE" if kinematic_score is None else "UNFILTERED")
            is_confirmed = False
            consecutive_count = 0
            track_duration = 0.0

            if self.temporal_filter is not None and kinematic_score is not None and not is_stale:
                try:
                    is_stat = False
                    if isinstance(kinematics_data, dict):
                        is_stat = bool(kinematics_data.get("is_stationary", False))
                    gated = self.temporal_filter.evaluate(
                        source_id=source_id,
                        track_id=track_id,
                        epoch_seconds=ref_epoch,
                        raw_anomaly_score=kinematic_score,
                        is_stationary=is_stat,
                    )
                    gating_status = gated.gating_status
                    is_confirmed = gated.is_confirmed_anomaly
                    consecutive_count = gated.consecutive_count
                    track_duration = gated.duration_seconds

                    if not is_confirmed and gating_status != "UNFILTERED":
                        try:
                            self.shadow_metrics.record_gated_event()
                        except Exception:
                            pass
                        if not suppression_reason:
                            suppression_reason = f"Temporal gating: {gating_status} (consecutive: {consecutive_count})"
                except Exception as gate_err:
                    logger.debug("Shadow temporal filter error on %s: %s", track_id, gate_err)

            # 5. Execute Unified Evidence Fusion via AnomalyFusionAdapter
            det_rules = []
            if unit_event.local_condition:
                det_rules.append(unit_event.local_condition)
            if attributes.get("restricted_access"):
                det_rules.append("restricted_access")
            if attributes.get("speed_anomaly"):
                det_rules.append("speed_anomaly")
            if attributes.get("unattended"):
                det_rules.append("unattended")

            # In shadow mode, video signal is None (no live C3D feature extraction)
            evidence = self.fusion_adapter.fuse(
                video_input=None,
                kinematic_input=(kinematic_score if (kinematics_data and not is_stale) else None),
                deterministic_input=det_rules,
                source_id=source_id,
                event_id=event_id,
                track_id=track_id,
                active_tracks_count=1,
                reference_time=ref_epoch,
                fusion_method=FusionMethod.RULE_WEIGHTED_HEURISTIC,
            )

            total_latency_ms = (time.perf_counter() - t_start) * 1000.0

            # Record latencies to metrics
            try:
                self.shadow_metrics.record_latency(
                    inference_ms=inference_latency_ms,
                    total_ms=total_latency_ms,
                )
            except Exception:
                pass

            model_hash = (
                getattr(evidence.kinematic_provenance, "model_hash_sha256", DEFAULT_KINEMATIC_ONNX_HASH)
                if evidence.kinematic_provenance
                else DEFAULT_KINEMATIC_ONNX_HASH
            )

            # Construct structured diagnostic record
            structured_record = StructuredShadowRecord(
                event_id=event_id,
                source_id=source_id,
                track_id=track_id,
                timestamp_iso=ref_iso,
                epoch_timestamp=ref_epoch,
                model_id=KINEMATIC_MODEL_NAME,
                model_version=model_version,
                model_backend=model_backend,
                model_hash_sha256=model_hash,
                anomaly_score=kinematic_score,
                fused_ranking_score=evidence.fused_ranking_score,
                output_label=evidence.output_label,
                alert_tier=evidence.alert_tier.value if hasattr(evidence.alert_tier, "value") else str(evidence.alert_tier),
                gating_status=gating_status,
                is_gated_confirmed=is_confirmed,
                consecutive_anomalies=consecutive_count,
                track_duration_seconds=track_duration,
                is_available=(evidence.kinematic_provenance.is_available if evidence.kinematic_provenance else False),
                is_stale=is_stale or (evidence.kinematic_provenance.is_stale if evidence.kinematic_provenance else False),
                staleness_reason=staleness_reason or (evidence.kinematic_provenance.staleness_reason if evidence.kinematic_provenance else None),
                inference_latency_ms=inference_latency_ms,
                total_shadow_latency_ms=total_latency_ms,
                contributing_signals=contributing_signals,
                suppression_reason=suppression_reason,
                failure_reason=failure_reason,
                evidence_id=evidence.evidence_id,
                evidence=evidence.to_dict(),
            )

            shadow_dict = structured_record.to_dict()
            self._record_shadow_evidence(shadow_dict)
            self._log_shadow_event(shadow_dict)

            return shadow_dict

        except Exception as exc:
            # Absolute failure isolation: never let shadow errors crash the live pipeline
            logger.warning("Shadow anomaly processing caught exception for event %s (track %s): %s", event_id, track_id, exc)
            try:
                self.shadow_metrics.record_inference_failure()
            except Exception:
                pass

            fail_record = StructuredShadowRecord(
                event_id=event_id,
                source_id=source_id,
                track_id=track_id,
                timestamp_iso=parse_timestamp_safe(None)[0],
                epoch_timestamp=time.time(),
                model_id=KINEMATIC_MODEL_NAME,
                model_version=KINEMATIC_MODEL_VERSION,
                model_backend="exception_fallback",
                model_hash_sha256=DEFAULT_KINEMATIC_ONNX_HASH,
                anomaly_score=None,
                fused_ranking_score=None,
                output_label=SHADOW_OUTPUT_LABEL,
                alert_tier="NOMINAL",
                gating_status="EXCEPTION_SUPPRESSED",
                is_gated_confirmed=False,
                consecutive_anomalies=0,
                track_duration_seconds=0.0,
                is_available=False,
                is_stale=False,
                staleness_reason=None,
                inference_latency_ms=None,
                total_shadow_latency_ms=(time.perf_counter() - t_start) * 1000.0,
                contributing_signals=[],
                suppression_reason=None,
                failure_reason=str(exc),
                evidence_id=None,
                evidence=None,
            )
            fail_dict = fail_record.to_dict()
            self._record_shadow_evidence(fail_dict)
            return fail_dict

    def _record_shadow_evidence(self, shadow_record: Dict[str, Any]) -> None:
        """Stores shadow evidence in internal bounded history."""
        self.shadow_evidence_history.append(shadow_record)
        if len(self.shadow_evidence_history) > self.max_shadow_history:
            self.shadow_evidence_history.pop(0)

        track_id = shadow_record.get("track_id")
        if track_id:
            self.latest_shadow_by_track[str(track_id)] = shadow_record
            if len(self.latest_shadow_by_track) > self.max_shadow_history:
                del self.latest_shadow_by_track[next(iter(self.latest_shadow_by_track))]

        event_id = shadow_record.get("event_id")
        if event_id:
            self.latest_shadow_by_event[str(event_id)] = shadow_record
            if len(self.latest_shadow_by_event) > self.max_shadow_history:
                del self.latest_shadow_by_event[next(iter(self.latest_shadow_by_event))]

    def _log_shadow_event(self, record: Dict[str, Any]) -> None:
        """Emits structured, concise single-line shadow-mode log without terminal flooding."""
        score_val = record.get("anomaly_score") if record.get("anomaly_score") is not None else record.get("kinematic_anomaly_score")
        score_str = f"{score_val:.3f}" if score_val is not None else "None"
        fused_val = record.get("fused_ranking_score")
        fused_str = f"{fused_val:.3f}" if fused_val is not None else "None"
        stale_note = f" [stale: {record['staleness_reason']}]" if record.get("is_stale") else ""
        fail_note = f" [fail: {record['failure_reason']}]" if record.get("failure_reason") else ""
        supp_note = f" [supp: {record['suppression_reason']}]" if record.get("suppression_reason") else ""
        hash_val = str(record.get("model_hash_sha256", ""))[:16]
        lat_val = record.get("inference_latency_ms")
        lat_str = f"{lat_val:.2f}ms" if lat_val is not None else "None"

        logger.info(
            "[SHADOW-ANOMALY] src=%s evt=%s trk=%s score=%s fused=%s tier=%s gating=%s avail=%s lat=%s hash=%s...%s%s%s",
            record.get("source_id"),
            record.get("event_id"),
            record.get("track_id"),
            score_str,
            fused_str,
            record.get("alert_tier"),
            record.get("gating_status"),
            "YES" if record.get("is_available") else "NO",
            lat_str,
            hash_val,
            stale_note,
            supp_note,
            fail_note,
        )

    def get_latest_shadow_evidence(
        self, track_id: Optional[str] = None, event_id: Optional[str] = None
    ) -> Optional[Dict[str, Any]]:
        """Retrieves most recent shadow evidence record by track or event ID."""
        if track_id and str(track_id) in self.latest_shadow_by_track:
            return self.latest_shadow_by_track[str(track_id)]
        if event_id and str(event_id) in self.latest_shadow_by_event:
            return self.latest_shadow_by_event[str(event_id)]
        return self.shadow_evidence_history[-1] if self.shadow_evidence_history else None

    def get_shadow_evidence_history(self, limit: int = 50) -> List[Dict[str, Any]]:
        """Returns recent shadow evidence records up to limit."""
        return self.shadow_evidence_history[-limit:]

    def clear_shadow_evidence(self) -> None:
        """Clears shadow evidence history."""
        self.shadow_evidence_history.clear()
        self.latest_shadow_by_track.clear()
        self.latest_shadow_by_event.clear()

    def get_shadow_metrics(self) -> Dict[str, Any]:
        """Returns isolated telemetry and diagnostic metrics for kinematic shadow mode."""
        return self.shadow_metrics.get_metrics(shadow_enabled=getattr(self, "enable_shadow_mode", False))

    def reset_shadow_metrics(self) -> None:
        """Resets shadow metrics counters and latency buffers."""
        self.shadow_metrics.reset()

