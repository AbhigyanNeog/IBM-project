"""Tests for Phase 2: Module 3 Contract Alignment in Module 4.

Verifies:
1. Parsing a full Module 3 DomainAlert with all 17 fields and extra fields.
2. Round-trip serialization without field loss.
3. Legacy DomainAlert backward compatibility (positional 7 fields).
4. Correct Module 3 canonical evidence hash calculation and verification.
5. Rejection of tampered upstream evidence.
6. Preservation of upstream evidence hashes in alerts and recommendations.
7. Composite evidence binding across multiple alerts.
8. RFC 4122 UUID compliance for outgoing message envelopes and events.
9. Upstream alert status handling (DOWNGRADED invalidation, inactive alert rejection).
10. Existing approval and audit ledger behavior remains unchanged.
"""

import uuid
import unittest
from services.approval.audit import verify_audit_ledger
from services.approval.auth import (
    ConfigurableAuthorizationPolicy,
    RolePermission,
)
from services.approval.contracts import (
    AlertStatus,
    AllowedAction,
    ApprovalDecision,
    DecisionType,
    DomainAlert,
    EventEnvelope,
    RecommendationStatus,
)
from services.approval.engine import rank_and_generate_recommendation
from services.approval.evidence import (
    compute_evidence_hash,
    compute_module3_evidence_hash,
    verify_module3_evidence_hash,
)
from services.approval.service import ApprovalService


class TestModule3ContractAlignment(unittest.TestCase):

    def setUp(self):
        self.auth_policy = ConfigurableAuthorizationPolicy(
            role_permissions={
                "VALID_OPERATOR": RolePermission(can_approve=True, can_reject=True),
            },
            default_allow=False,
        )
        self.service = ApprovalService(auth_policy=self.auth_policy)

        # Canonical synthetic Module 3 payload based on domain_alert.schema.json
        self.sup_ids = ["e3b0c442-98fc-1c14-9afb-f4c8996fb924", "f4b0c442-98fc-1c14-9afb-f4c8996fb925"]
        self.con_ids = ["a1b0c442-98fc-1c14-9afb-f4c8996fb921"]
        self.risk_score = 0.85
        self.confidence = 0.90
        self.valid_hash = compute_module3_evidence_hash(
            supporting_event_ids=self.sup_ids,
            contradicting_event_ids=self.con_ids,
            risk_score=self.risk_score,
            confidence=self.confidence,
        )

        self.full_module3_payload = {
            "alert_id": "b1b0c442-98fc-1c14-9afb-f4c8996fb930",
            "fusion_run_id": "c1b0c442-98fc-1c14-9afb-f4c8996fb931",
            "primary_class": "equipment",
            "zone": "zone_compressor_alpha",
            "risk_level": "HIGH",
            "risk_score": self.risk_score,
            "confidence": self.confidence,
            "supporting_event_ids": self.sup_ids,
            "contradicting_event_ids": self.con_ids,
            "participating_sources": ["cam-north-01", "cam-south-02"],
            "spatial_estimate": {
                "x": 12.5,
                "y": 4.2,
                "z": 1.0,
                "zone": "zone_compressor_alpha",
                "uncertainty_radius_m": 0.35,
            },
            "explanation": "Elevated thermal signature on compressor C-1 with optical corroboration.",
            "missing_evidence": ["acoustic_vibration_log"],
            "evidence_hash": self.valid_hash,
            "created_at": "2026-11-01T02:00:00Z",
            "valid_until": "2026-11-01T04:00:00Z",
            "status": "ACTIVE",
            "custom_telemetry_tag": "TELEMETRY-SENSOR-42",
        }

    # 1. Parsing a full Module 3 DomainAlert
    def test_parse_full_module3_domain_alert(self):
        alert = DomainAlert.from_dict(self.full_module3_payload)

        self.assertEqual(alert.alert_id, "b1b0c442-98fc-1c14-9afb-f4c8996fb930")
        self.assertEqual(alert.fusion_run_id, "c1b0c442-98fc-1c14-9afb-f4c8996fb931")
        self.assertEqual(alert.primary_class, "equipment")
        self.assertEqual(alert.zone, "zone_compressor_alpha")
        self.assertEqual(alert.risk_level, "HIGH")
        self.assertEqual(alert.risk_score, 0.85)
        self.assertEqual(alert.confidence, 0.90)
        self.assertEqual(alert.supporting_event_ids, self.sup_ids)
        self.assertEqual(alert.contradicting_event_ids, self.con_ids)
        self.assertEqual(alert.participating_sources, ["cam-north-01", "cam-south-02"])
        self.assertIsNotNone(alert.spatial_estimate)
        self.assertEqual(alert.spatial_estimate["x"], 12.5)
        self.assertEqual(alert.evidence_hash, self.valid_hash)
        self.assertEqual(alert.status, "ACTIVE")
        self.assertEqual(alert.created_at, "2026-11-01T02:00:00Z")
        self.assertEqual(alert.extra_fields.get("custom_telemetry_tag"), "TELEMETRY-SENSOR-42")

    # 2. Round-trip serialization without field loss
    def test_roundtrip_serialization_without_loss(self):
        alert = DomainAlert.from_dict(self.full_module3_payload)
        serialized = alert.to_dict()

        self.assertEqual(serialized, self.full_module3_payload)

    # 3. Legacy DomainAlert backward compatibility
    def test_legacy_domain_alert_compatibility(self):
        # Initialized with the original 7 positional parameters
        legacy_alert = DomainAlert(
            "ALT-LEGACY-001",
            ["EVT-01"],
            "MEDIUM",
            0.75,
            "Legacy test explanation",
            ["missing_log"],
            "2026-11-01T03:00:00Z",
        )
        self.assertIsNone(legacy_alert.evidence_hash)
        self.assertIsNone(legacy_alert.risk_score)
        self.assertIsNone(legacy_alert.fusion_run_id)

        # Serialized dict contains strictly the original 7 keys
        serialized = legacy_alert.to_dict()
        expected_keys = {
            "alert_id",
            "supporting_event_ids",
            "risk_level",
            "confidence",
            "explanation",
            "missing_evidence",
            "valid_until",
        }
        self.assertEqual(set(serialized.keys()), expected_keys)

    # 4. Correct Module 3 evidence hash verification
    def test_module3_evidence_hash_verification(self):
        alert = DomainAlert.from_dict(self.full_module3_payload)
        is_valid, msg = verify_module3_evidence_hash(alert)
        self.assertTrue(is_valid)
        self.assertIn("successfully verified", msg)

        # Legacy alert with no hash passes seamlessly
        legacy_alert = DomainAlert(
            "ALT-LEGACY-002",
            ["EVT-02"],
            "LOW",
            0.50,
            "Legacy alert",
            [],
            "2026-11-01T03:00:00Z",
        )
        is_leg_valid, _ = verify_module3_evidence_hash(legacy_alert)
        self.assertTrue(is_leg_valid)

    # 5. Rejection of tampered evidence
    def test_rejection_of_tampered_evidence(self):
        tampered_payload = dict(self.full_module3_payload)
        # Maliciously altered risk_score without updating evidence_hash
        tampered_payload["risk_score"] = 0.20

        tampered_envelope = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id=str(uuid.uuid4()),
            producer="services/domain-fusion",
            produced_at="2026-11-01T02:00:00Z",
            correlation_id=str(uuid.uuid4()),
            causation_id=str(uuid.uuid4()),
            payload=tampered_payload,
        )

        with self.assertRaises(ValueError) as ctx:
            self.service.process_domain_alert(tampered_envelope)
        self.assertIn("Invalid upstream evidence hash", str(ctx.exception))

    # 6. Preservation of upstream evidence hashes
    def test_preservation_of_upstream_evidence_hashes(self):
        envelope = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id=str(uuid.uuid4()),
            producer="services/domain-fusion",
            produced_at="2026-11-01T02:00:00Z",
            correlation_id=str(uuid.uuid4()),
            causation_id=str(uuid.uuid4()),
            payload=self.full_module3_payload,
        )
        out_env = self.service.process_domain_alert(envelope)
        rec = out_env.payload

        # Upstream evidence hash preserved on Recommendation
        self.assertEqual(rec["upstream_evidence_hashes"], [self.valid_hash])

        # Active internal alert retains the hash
        stored_alerts = self.service._alerts[rec["recommendation_id"]]
        self.assertEqual(stored_alerts[0].evidence_hash, self.valid_hash)

    # 7. Composite evidence binding
    def test_composite_evidence_binding(self):
        alert_1 = DomainAlert.from_dict(self.full_module3_payload)

        # Create second distinct alert
        payload_2 = dict(self.full_module3_payload)
        payload_2["alert_id"] = "d1b0c442-98fc-1c14-9afb-f4c8996fb940"
        payload_2["risk_score"] = 0.70
        payload_2["evidence_hash"] = compute_module3_evidence_hash(
            supporting_event_ids=self.sup_ids,
            contradicting_event_ids=self.con_ids,
            risk_score=0.70,
            confidence=self.confidence,
        )
        alert_2 = DomainAlert.from_dict(payload_2)

        composite_hash = compute_evidence_hash([alert_1, alert_2])
        self.assertTrue(composite_hash.startswith("sha256:"))
        self.assertNotEqual(composite_hash, alert_1.evidence_hash)
        self.assertNotEqual(composite_hash, alert_2.evidence_hash)

        # Altering upstream hash of alert 1 changes the composite hash
        altered_alert_1 = DomainAlert.from_dict(dict(self.full_module3_payload, evidence_hash="sha256:" + "0" * 64))
        altered_composite = compute_evidence_hash([altered_alert_1, alert_2])
        self.assertNotEqual(composite_hash, altered_composite)

    # 8. UUID-compliant outgoing envelopes
    def test_uuid_compliant_outgoing_envelopes(self):
        in_msg_id = str(uuid.uuid4())
        envelope = EventEnvelope(
            message_id=in_msg_id,
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id=str(uuid.uuid4()),
            producer="services/domain-fusion",
            produced_at="2026-11-01T02:00:00Z",
            correlation_id=str(uuid.uuid4()),
            causation_id=str(uuid.uuid4()),
            payload=self.full_module3_payload,
        )
        rec_env = self.service.process_domain_alert(envelope)

        # Assert outgoing Recommendation message_id is a valid UUID4
        parsed_rec_uuid = uuid.UUID(rec_env.message_id)
        self.assertEqual(parsed_rec_uuid.version, 4)
        self.assertEqual(rec_env.causation_id, in_msg_id)

        # Submit human approval decision
        dec_env = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id=envelope.run_id,
            producer="module-5-operator-console",
            produced_at="2026-11-01T02:30:00Z",
            correlation_id=envelope.correlation_id,
            causation_id=rec_env.message_id,
            payload={
                "decision_id": str(uuid.uuid4()),
                "recommendation_id": rec_env.payload["recommendation_id"],
                "evidence_hash": rec_env.payload["evidence_hash"],
                "operator_id": "OPR-SARAH",
                "role": "VALID_OPERATOR",
                "decision": DecisionType.APPROVED.value,
                "reason": "Confirmed physical readings.",
                "signed_at": "2026-11-01T02:30:00Z",
            },
        )
        status_env = self.service.process_approval_decision(dec_env)

        # Assert outgoing DecisionStatus message_id and event_id are valid UUID4s
        parsed_stat_uuid = uuid.UUID(status_env.message_id)
        self.assertEqual(parsed_stat_uuid.version, 4)
        parsed_evt_uuid = uuid.UUID(status_env.payload["event_id"])
        self.assertEqual(parsed_evt_uuid.version, 4)

    # 9. Upstream alert status handling (DOWNGRADED invalidation, inactive alert rejection)
    def test_upstream_alert_status_handling(self):
        envelope = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id=str(uuid.uuid4()),
            producer="services/domain-fusion",
            produced_at="2026-11-01T02:00:00Z",
            correlation_id=str(uuid.uuid4()),
            causation_id=str(uuid.uuid4()),
            payload=self.full_module3_payload,
        )
        rec_env = self.service.process_domain_alert(envelope)
        rec_id = rec_env.payload["recommendation_id"]

        # Approve recommendation
        dec_env = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id=envelope.run_id,
            producer="module-5-operator-console",
            produced_at="2026-11-01T02:30:00Z",
            correlation_id=envelope.correlation_id,
            causation_id=rec_env.message_id,
            payload={
                "decision_id": str(uuid.uuid4()),
                "recommendation_id": rec_id,
                "evidence_hash": rec_env.payload["evidence_hash"],
                "operator_id": "OPR-SARAH",
                "role": "VALID_OPERATOR",
                "decision": DecisionType.APPROVED.value,
                "reason": "Approved before camera drop.",
                "signed_at": "2026-11-01T02:30:00Z",
            },
        )
        self.service.process_approval_decision(dec_env)
        self.assertEqual(self.service.get_recommendation(rec_id).status, RecommendationStatus.APPROVED.value)

        # Camera degrades: Module 3 emits DOWNGRADED alert
        downgraded_payload = dict(self.full_module3_payload)
        downgraded_payload["status"] = "DOWNGRADED"
        downgraded_payload["confidence"] = 0.585
        downgraded_payload["evidence_hash"] = compute_module3_evidence_hash(
            supporting_event_ids=self.sup_ids,
            contradicting_event_ids=self.con_ids,
            risk_score=self.risk_score,
            confidence=0.585,
        )
        downgraded_alert = DomainAlert.from_dict(downgraded_payload)

        inv_result = self.service.check_and_apply_invalidation(
            rec_id,
            current_alerts=[downgraded_alert],
        )
        self.assertTrue(inv_result.is_invalidated)
        self.assertEqual(self.service.get_recommendation(rec_id).status, RecommendationStatus.INVALIDATED.value)
        self.assertIn("DOWNGRADED", inv_result.reason)

        # Inactive alert rejection: EXPIRED and SUPERSEDED
        for bad_status in ["EXPIRED", "SUPERSEDED", "INVALIDATED"]:
            bad_payload = dict(self.full_module3_payload, status=bad_status)
            bad_env = EventEnvelope(
                message_id=str(uuid.uuid4()),
                message_type="DomainAlert",
                schema_version="1.0.0",
                run_id=str(uuid.uuid4()),
                producer="services/domain-fusion",
                produced_at="2026-11-01T02:00:00Z",
                correlation_id=str(uuid.uuid4()),
                causation_id=str(uuid.uuid4()),
                payload=bad_payload,
            )
            with self.assertRaises(ValueError) as ctx:
                self.service.process_domain_alert(bad_env)
            self.assertIn("Cannot process inactive upstream alert", str(ctx.exception))

    # 10. Existing approval and audit behavior remains unchanged
    def test_existing_approval_and_audit_behavior_with_module3_alert(self):
        envelope = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="DomainAlert",
            schema_version="1.0.0",
            run_id=str(uuid.uuid4()),
            producer="services/domain-fusion",
            produced_at="2026-11-01T02:00:00Z",
            correlation_id=str(uuid.uuid4()),
            causation_id=str(uuid.uuid4()),
            payload=self.full_module3_payload,
        )
        rec_env = self.service.process_domain_alert(envelope)
        rec = rec_env.payload

        dec_env = EventEnvelope(
            message_id=str(uuid.uuid4()),
            message_type="ApprovalDecision",
            schema_version="1.0.0",
            run_id=envelope.run_id,
            producer="module-5-operator-console",
            produced_at="2026-11-01T02:30:00Z",
            correlation_id=envelope.correlation_id,
            causation_id=rec_env.message_id,
            payload={
                "decision_id": str(uuid.uuid4()),
                "recommendation_id": rec["recommendation_id"],
                "evidence_hash": rec["evidence_hash"],
                "operator_id": "OPR-SARAH",
                "role": "VALID_OPERATOR",
                "decision": DecisionType.APPROVED.value,
                "reason": "Verified telemetry and camera feed.",
                "signed_at": "2026-11-01T02:30:00Z",
            },
        )
        status_env = self.service.process_approval_decision(dec_env)
        self.assertEqual(status_env.payload["status"], RecommendationStatus.APPROVED.value)

        # Audit ledger recorded the event
        self.assertEqual(len(self.service.audit_ledger), 1)
        entry = self.service.audit_ledger[0]
        self.assertEqual(entry.decision, "APPROVED")
        self.assertEqual(entry.entry_hash, status_env.payload["audit_ref"])

        # Ledger cryptographic verification succeeds with 0 errors
        ver = self.service.verify_audit()
        self.assertTrue(ver.is_valid)
        self.assertEqual(len(ver.errors), 0)


if __name__ == "__main__":
    unittest.main()
