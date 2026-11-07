"""Persistent and In-Memory Storage layer for Module 4 (Approval Service).

Provides:
- ApprovalStorageProtocol: Interface defining the storage contract.
- SQLiteApprovalStorage: Full SQLite implementation supporting WAL mode,
  foreign key constraints, explicit atomic transactions, immutable audit triggers,
  and recovery across application restarts.
- InMemoryApprovalStorage: Ephemeral in-memory implementation for legacy tests.
"""

from __future__ import annotations

import json
import sqlite3
import threading
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterator, Optional, Protocol, Sequence, Set

from services.approval.audit import AuditEntry, export_audit_ledger_to_jsonl
from services.approval.contracts import (
    ApprovalDecision,
    DomainAlert,
    Recommendation,
    RecommendationStatus,
)
from services.approval.invalidation import InvalidationRecord


class ApprovalStorageProtocol(Protocol):
    """Protocol defining the storage operations required by ApprovalService."""

    def initialize(self) -> None:
        """Initialize tables, triggers, and configuration."""
        ...

    def save_alerts_and_recommendation(
        self,
        alerts: Sequence[DomainAlert],
        recommendation: Recommendation,
        received_at: str,
    ) -> None:
        """Persist incoming DomainAlerts and generated Recommendation atomically."""
        ...

    def get_recommendation(self, recommendation_id: str) -> Optional[Recommendation]:
        """Retrieve a recommendation by ID."""
        ...

    def update_recommendation(self, recommendation: Recommendation) -> None:
        """Update existing recommendation state."""
        ...

    def get_all_recommendations(self) -> dict[str, Recommendation]:
        """Retrieve all recommendations mapped by recommendation_id."""
        ...

    def get_alerts_for_recommendation(self, recommendation_id: str) -> list[DomainAlert]:
        """Retrieve constituent alerts bound to a recommendation."""
        ...

    def get_all_alerts(self) -> dict[str, list[DomainAlert]]:
        """Retrieve all alerts grouped by recommendation_id."""
        ...

    def save_domain_alert(self, alert: DomainAlert, received_at: str) -> None:
        """Persist a standalone DomainAlert."""
        ...

    def get_domain_alert(self, alert_id: str) -> Optional[DomainAlert]:
        """Retrieve a domain alert by its alert_id."""
        ...

    def get_all_domain_alerts(self) -> dict[str, DomainAlert]:
        """Retrieve all domain alerts keyed by alert_id."""
        ...

    def commit_approval_decision(
        self,
        decision: ApprovalDecision,
        updated_recommendation: Optional[Recommendation],
        audit_entry: AuditEntry,
        is_accepted: bool,
        received_at: str,
    ) -> None:
        """Atomically record decision, state transition, replay record, and audit entry."""
        ...

    def get_approval(self, recommendation_id: str) -> Optional[ApprovalDecision]:
        """Retrieve approved decision for a recommendation."""
        ...

    def get_all_approvals(self) -> dict[str, ApprovalDecision]:
        """Retrieve all approval decisions mapped by recommendation_id."""
        ...

    def append_audit_entry(self, audit_entry: AuditEntry) -> None:
        """Append an immutable audit entry."""
        ...

    def get_audit_entries(self) -> list[AuditEntry]:
        """Retrieve all audit entries in sequence order."""
        ...

    def get_last_audit_entry(self) -> Optional[AuditEntry]:
        """Retrieve the most recent audit entry in sequence order."""
        ...

    def export_audit_to_jsonl(self, output_path: str | Path) -> int:
        """Export all audit entries to a JSONL file."""
        ...

    def record_invalidation(
        self,
        invalidation_record: InvalidationRecord,
        updated_recommendation: Recommendation,
        audit_entry: AuditEntry,
    ) -> None:
        """Atomically record invalidation history, updated recommendation, and audit entry."""
        ...

    def get_invalidation_history(self, recommendation_id: str) -> list[InvalidationRecord]:
        """Retrieve invalidation history for a recommendation."""
        ...

    def get_all_invalidation_history(self) -> dict[str, list[InvalidationRecord]]:
        """Retrieve all invalidation records grouped by recommendation_id."""
        ...

    def is_decision_processed(self, decision_id: str) -> bool:
        """Check if a decision ID has been processed previously."""
        ...

    def load_processed_decision_ids(self) -> set[str]:
        """Load all processed decision IDs."""
        ...

    def close(self) -> None:
        """Close storage connections."""
        ...


class InMemoryApprovalStorage:
    """In-memory storage implementation for lightweight ephemeral operations."""

    def __init__(self) -> None:
        self._recommendations: dict[str, Recommendation] = {}
        self._alerts: dict[str, list[DomainAlert]] = {}
        self._domain_alerts: dict[str, DomainAlert] = {}
        self._approvals: dict[str, ApprovalDecision] = {}
        self._audit_entries: list[AuditEntry] = []
        self._invalidation_history: dict[str, list[InvalidationRecord]] = {}
        self._processed_decision_ids: set[str] = set()

    def initialize(self) -> None:
        pass

    def save_alerts_and_recommendation(
        self,
        alerts: Sequence[DomainAlert],
        recommendation: Recommendation,
        received_at: str,
    ) -> None:
        rec_id = recommendation.recommendation_id
        existing = self._recommendations.get(rec_id)
        if existing is None or existing.status == RecommendationStatus.PENDING_REVIEW.value:
            self._recommendations[rec_id] = recommendation
        # If existing recommendation is in terminal or approved state
        # (Approved, Rejected, Completed, Expired, Invalidated), preserve it intact.

        self._alerts[rec_id] = list(alerts)
        for a in alerts:
            self._domain_alerts[a.alert_id] = a

    def save_domain_alert(self, alert: DomainAlert, received_at: str) -> None:
        self._domain_alerts[alert.alert_id] = alert

    def get_domain_alert(self, alert_id: str) -> Optional[DomainAlert]:
        return self._domain_alerts.get(alert_id)

    def get_all_domain_alerts(self) -> dict[str, DomainAlert]:
        return dict(self._domain_alerts)

    def get_recommendation(self, recommendation_id: str) -> Optional[Recommendation]:
        return self._recommendations.get(recommendation_id)

    def update_recommendation(self, recommendation: Recommendation) -> None:
        self._recommendations[recommendation.recommendation_id] = recommendation

    def get_all_recommendations(self) -> dict[str, Recommendation]:
        return dict(self._recommendations)

    def get_alerts_for_recommendation(self, recommendation_id: str) -> list[DomainAlert]:
        return list(self._alerts.get(recommendation_id, []))

    def get_all_alerts(self) -> dict[str, list[DomainAlert]]:
        return {k: list(v) for k, v in self._alerts.items()}

    def commit_approval_decision(
        self,
        decision: ApprovalDecision,
        updated_recommendation: Optional[Recommendation],
        audit_entry: AuditEntry,
        is_accepted: bool,
        received_at: str,
    ) -> None:
        self._processed_decision_ids.add(decision.decision_id)
        if is_accepted and updated_recommendation is not None:
            self._recommendations[decision.recommendation_id] = updated_recommendation
            self._approvals[decision.recommendation_id] = decision
        self._audit_entries.append(audit_entry)

    def get_approval(self, recommendation_id: str) -> Optional[ApprovalDecision]:
        return self._approvals.get(recommendation_id)

    def get_all_approvals(self) -> dict[str, ApprovalDecision]:
        return dict(self._approvals)

    def append_audit_entry(self, audit_entry: AuditEntry) -> None:
        self._audit_entries.append(audit_entry)

    def get_audit_entries(self) -> list[AuditEntry]:
        return list(self._audit_entries)

    def get_last_audit_entry(self) -> Optional[AuditEntry]:
        return self._audit_entries[-1] if self._audit_entries else None

    def export_audit_to_jsonl(self, output_path: str | Path) -> int:
        return export_audit_ledger_to_jsonl(self._audit_entries, output_path)

    def record_invalidation(
        self,
        invalidation_record: InvalidationRecord,
        updated_recommendation: Recommendation,
        audit_entry: AuditEntry,
    ) -> None:
        rec_id = updated_recommendation.recommendation_id
        self._recommendations[rec_id] = updated_recommendation
        self._invalidation_history.setdefault(rec_id, []).append(invalidation_record)
        self._audit_entries.append(audit_entry)

    def get_invalidation_history(self, recommendation_id: str) -> list[InvalidationRecord]:
        return list(self._invalidation_history.get(recommendation_id, []))

    def get_all_invalidation_history(self) -> dict[str, list[InvalidationRecord]]:
        return {k: list(v) for k, v in self._invalidation_history.items()}

    def is_decision_processed(self, decision_id: str) -> bool:
        return decision_id in self._processed_decision_ids

    def load_processed_decision_ids(self) -> set[str]:
        return set(self._processed_decision_ids)

    def close(self) -> None:
        pass


class SQLiteApprovalStorage:
    """Full SQLite implementation with WAL mode and engine-level append-only triggers."""

    def __init__(self, db_path: str | Path) -> None:
        self.db_path = str(db_path)
        self._lock = threading.RLock()
        self._conn: Optional[sqlite3.Connection] = None
        self.initialize()

    def _get_connection(self) -> sqlite3.Connection:
        with self._lock:
            if self._conn is None:
                self._conn = sqlite3.connect(
                    self.db_path,
                    check_same_thread=False,
                    isolation_level=None,  # Explicit transaction control
                )
                self._conn.row_factory = sqlite3.Row
                # Apply authoritative PRAGMAs
                self._conn.execute("PRAGMA foreign_keys = ON;")
                if self.db_path != ":memory:":
                    self._conn.execute("PRAGMA journal_mode = WAL;")
                self._conn.execute("PRAGMA synchronous = FULL;")
            return self._conn

    @contextmanager
    def transaction(self) -> Iterator[sqlite3.Cursor]:
        """Provide an explicit atomic transaction context."""
        conn = self._get_connection()
        with self._lock:
            conn.execute("BEGIN IMMEDIATE;")
            cursor = conn.cursor()
            try:
                yield cursor
                conn.execute("COMMIT;")
            except Exception:
                conn.execute("ROLLBACK;")
                raise

    def initialize(self) -> None:
        """Create tables, indexes, and immutability triggers."""
        conn = self._get_connection()
        with self._lock:
            with conn:
                conn.executescript(
                    """
                    -- 1. Domain Alerts Table
                    CREATE TABLE IF NOT EXISTS domain_alerts (
                        alert_id TEXT PRIMARY KEY,
                        upstream_evidence_hash TEXT,
                        risk_level TEXT NOT NULL,
                        risk_score REAL,
                        confidence REAL NOT NULL,
                        status TEXT NOT NULL DEFAULT 'ACTIVE',
                        valid_until TEXT NOT NULL,
                        created_at TEXT,
                        received_at TEXT NOT NULL,
                        payload_json TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_domain_alerts_status ON domain_alerts(status);
                    CREATE INDEX IF NOT EXISTS idx_domain_alerts_valid_until ON domain_alerts(valid_until);

                    -- 2. Recommendations Table
                    CREATE TABLE IF NOT EXISTS recommendations (
                        recommendation_id TEXT PRIMARY KEY,
                        proposed_task TEXT NOT NULL,
                        status TEXT NOT NULL,
                        evidence_hash TEXT NOT NULL,
                        policy_version TEXT NOT NULL,
                        valid_until TEXT NOT NULL,
                        created_at TEXT NOT NULL,
                        rationale TEXT NOT NULL,
                        upstream_hashes_json TEXT NOT NULL DEFAULT '[]',
                        payload_json TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_recommendations_status ON recommendations(status);
                    CREATE INDEX IF NOT EXISTS idx_recommendations_evidence_hash ON recommendations(evidence_hash);

                    -- 3. Recommendation to Alerts Junction Table
                    CREATE TABLE IF NOT EXISTS recommendation_alerts (
                        recommendation_id TEXT NOT NULL,
                        alert_id TEXT NOT NULL,
                        PRIMARY KEY (recommendation_id, alert_id),
                        FOREIGN KEY (recommendation_id) REFERENCES recommendations(recommendation_id) ON DELETE CASCADE,
                        FOREIGN KEY (alert_id) REFERENCES domain_alerts(alert_id) ON DELETE RESTRICT
                    );

                    -- 4. Approval Decisions Table
                    CREATE TABLE IF NOT EXISTS approval_decisions (
                        decision_id TEXT PRIMARY KEY,
                        recommendation_id TEXT NOT NULL,
                        operator_id TEXT NOT NULL,
                        role TEXT NOT NULL,
                        decision TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        evidence_hash TEXT NOT NULL,
                        signed_at TEXT NOT NULL,
                        received_at TEXT NOT NULL,
                        payload_json TEXT NOT NULL,
                        FOREIGN KEY (recommendation_id) REFERENCES recommendations(recommendation_id) ON DELETE RESTRICT
                    );

                    CREATE INDEX IF NOT EXISTS idx_approval_decisions_rec_id ON approval_decisions(recommendation_id);

                    -- 5. Audit Entries Table (Append-Only)
                    CREATE TABLE IF NOT EXISTS audit_entries (
                        sequence_number INTEGER PRIMARY KEY,
                        operator_id TEXT NOT NULL,
                        role TEXT NOT NULL,
                        decision TEXT NOT NULL,
                        timestamp TEXT NOT NULL,
                        recommendation_id TEXT NOT NULL,
                        decision_id TEXT NOT NULL,
                        evidence_hash TEXT NOT NULL,
                        state_transition TEXT NOT NULL,
                        reason TEXT NOT NULL,
                        prev_audit_hash TEXT NOT NULL,
                        entry_hash TEXT NOT NULL UNIQUE,
                        payload_json TEXT NOT NULL
                    );

                    CREATE INDEX IF NOT EXISTS idx_audit_entries_rec_id ON audit_entries(recommendation_id);
                    CREATE INDEX IF NOT EXISTS idx_audit_entries_entry_hash ON audit_entries(entry_hash);

                    -- Append-Only Engine-Level Triggers
                    CREATE TRIGGER IF NOT EXISTS prevent_audit_update
                    BEFORE UPDATE ON audit_entries
                    BEGIN
                        SELECT RAISE(ABORT, 'audit_entries table is strictly append-only; UPDATE is prohibited.');
                    END;

                    CREATE TRIGGER IF NOT EXISTS prevent_audit_delete
                    BEFORE DELETE ON audit_entries
                    BEGIN
                        SELECT RAISE(ABORT, 'audit_entries table is strictly append-only; DELETE is prohibited.');
                    END;

                    -- 6. Invalidation History Table
                    CREATE TABLE IF NOT EXISTS invalidation_history (
                        id INTEGER PRIMARY KEY AUTOINCREMENT,
                        recommendation_id TEXT NOT NULL,
                        invalidation_reason TEXT NOT NULL,
                        invalidated_at TEXT NOT NULL,
                        original_evidence_hash TEXT NOT NULL,
                        new_evidence_hash TEXT,
                        original_recommendation_hash TEXT NOT NULL,
                        new_recommendation_hash TEXT NOT NULL,
                        previous_approval_json TEXT NOT NULL,
                        FOREIGN KEY (recommendation_id) REFERENCES recommendations(recommendation_id) ON DELETE RESTRICT
                    );

                    CREATE INDEX IF NOT EXISTS idx_invalidation_rec_id ON invalidation_history(recommendation_id);

                    -- 7. Processed Decisions Table (Replay Prevention)
                    CREATE TABLE IF NOT EXISTS processed_decisions (
                        decision_id TEXT PRIMARY KEY,
                        recommendation_id TEXT NOT NULL,
                        processed_at TEXT NOT NULL,
                        outcome TEXT NOT NULL
                    );
                    """
                )

    def save_alerts_and_recommendation(
        self,
        alerts: Sequence[DomainAlert],
        recommendation: Recommendation,
        received_at: str,
    ) -> None:
        rec_dict = recommendation.to_dict()
        rec_id = recommendation.recommendation_id

        with self.transaction() as cur:
            # 1. Upsert domain_alerts
            for alert in alerts:
                a_dict = alert.to_dict()
                cur.execute(
                    """
                    INSERT INTO domain_alerts (
                        alert_id, upstream_evidence_hash, risk_level, risk_score,
                        confidence, status, valid_until, created_at, received_at, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                    ON CONFLICT(alert_id) DO UPDATE SET
                        status = excluded.status,
                        confidence = excluded.confidence,
                        risk_score = excluded.risk_score,
                        upstream_evidence_hash = excluded.upstream_evidence_hash,
                        payload_json = excluded.payload_json;
                    """,
                    (
                        alert.alert_id,
                        alert.evidence_hash,
                        alert.risk_level,
                        alert.risk_score,
                        alert.confidence,
                        alert.status or "ACTIVE",
                        alert.valid_until,
                        alert.created_at,
                        received_at,
                        json.dumps(a_dict),
                    ),
                )

            # 2. Insert or update recommendation safely without resetting advanced/terminal states
            cur.execute(
                "SELECT status, payload_json FROM recommendations WHERE recommendation_id = ?;",
                (rec_id,),
            )
            existing_row = cur.fetchone()
            if existing_row is None:
                cur.execute(
                    """
                    INSERT INTO recommendations (
                        recommendation_id, proposed_task, status, evidence_hash,
                        policy_version, valid_until, created_at, rationale,
                        upstream_hashes_json, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        rec_id,
                        recommendation.proposed_task,
                        recommendation.status,
                        recommendation.evidence_hash,
                        recommendation.policy_version,
                        recommendation.valid_until,
                        received_at,
                        recommendation.rationale,
                        json.dumps(recommendation.upstream_evidence_hashes),
                        json.dumps(rec_dict),
                    ),
                )
            else:
                existing_status = existing_row["status"]
                # Only update if the existing status is 'Pending Review'.
                # Terminal or advanced states ('Approved', 'Rejected', 'Completed', 'Expired', 'Invalidated')
                # must NEVER be overwritten or reset to Pending Review.
                if existing_status == RecommendationStatus.PENDING_REVIEW.value:
                    cur.execute(
                        """
                        UPDATE recommendations SET
                            valid_until = ?,
                            payload_json = ?
                        WHERE recommendation_id = ?;
                        """,
                        (
                            recommendation.valid_until,
                            json.dumps(rec_dict),
                            rec_id,
                        ),
                    )

            # 3. Insert recommendation_alerts links
            for alert in alerts:
                cur.execute(
                    """
                    INSERT OR IGNORE INTO recommendation_alerts (recommendation_id, alert_id)
                    VALUES (?, ?);
                    """,
                    (rec_id, alert.alert_id),
                )

    def get_recommendation(self, recommendation_id: str) -> Optional[Recommendation]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute(
                "SELECT payload_json FROM recommendations WHERE recommendation_id = ?;",
                (recommendation_id,),
            )
            row = cur.fetchone()
            if row:
                return Recommendation.from_dict(json.loads(row["payload_json"]))
            return None

    def update_recommendation(self, recommendation: Recommendation) -> None:
        rec_id = recommendation.recommendation_id
        with self.transaction() as cur:
            cur.execute(
                """
                UPDATE recommendations
                SET status = ?, payload_json = ?
                WHERE recommendation_id = ?;
                """,
                (recommendation.status, json.dumps(recommendation.to_dict()), rec_id),
            )

    def get_all_recommendations(self) -> dict[str, Recommendation]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute("SELECT recommendation_id, payload_json FROM recommendations;")
            return {row["recommendation_id"]: Recommendation.from_dict(json.loads(row["payload_json"])) for row in cur.fetchall()}

    def get_alerts_for_recommendation(self, recommendation_id: str) -> list[DomainAlert]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute(
                """
                SELECT a.payload_json
                FROM domain_alerts a
                JOIN recommendation_alerts ra ON a.alert_id = ra.alert_id
                WHERE ra.recommendation_id = ?
                ORDER BY a.alert_id ASC;
                """,
                (recommendation_id,),
            )
            return [DomainAlert.from_dict(json.loads(row["payload_json"])) for row in cur.fetchall()]

    def get_all_alerts(self) -> dict[str, list[DomainAlert]]:
        conn = self._get_connection()
        result: dict[str, list[DomainAlert]] = {}
        with self._lock:
            cur = conn.execute(
                """
                SELECT ra.recommendation_id, a.payload_json
                FROM recommendation_alerts ra
                JOIN domain_alerts a ON ra.alert_id = a.alert_id
                ORDER BY ra.recommendation_id, a.alert_id;
                """
            )
            for row in cur.fetchall():
                rec_id = row["recommendation_id"]
                alert = DomainAlert.from_dict(json.loads(row["payload_json"]))
                result.setdefault(rec_id, []).append(alert)
        return result

    def save_domain_alert(self, alert: DomainAlert, received_at: str) -> None:
        a_dict = alert.to_dict()
        with self.transaction() as cur:
            cur.execute(
                """
                INSERT INTO domain_alerts (
                    alert_id, upstream_evidence_hash, risk_level, risk_score,
                    confidence, status, valid_until, created_at, received_at, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(alert_id) DO UPDATE SET
                    status = excluded.status,
                    confidence = excluded.confidence,
                    risk_score = excluded.risk_score,
                    upstream_evidence_hash = excluded.upstream_evidence_hash,
                    payload_json = excluded.payload_json;
                """,
                (
                    alert.alert_id,
                    alert.evidence_hash,
                    alert.risk_level,
                    alert.risk_score,
                    alert.confidence,
                    alert.status or "ACTIVE",
                    alert.valid_until,
                    alert.created_at,
                    received_at,
                    json.dumps(a_dict),
                ),
            )

    def get_domain_alert(self, alert_id: str) -> Optional[DomainAlert]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute(
                "SELECT payload_json FROM domain_alerts WHERE alert_id = ?;",
                (alert_id,),
            )
            row = cur.fetchone()
            if row:
                return DomainAlert.from_dict(json.loads(row["payload_json"]))
            return None

    def get_all_domain_alerts(self) -> dict[str, DomainAlert]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute("SELECT alert_id, payload_json FROM domain_alerts ORDER BY alert_id ASC;")
            return {
                row["alert_id"]: DomainAlert.from_dict(json.loads(row["payload_json"]))
                for row in cur.fetchall()
            }

    def commit_approval_decision(
        self,
        decision: ApprovalDecision,
        updated_recommendation: Optional[Recommendation],
        audit_entry: AuditEntry,
        is_accepted: bool,
        received_at: str,
    ) -> None:
        dec_id = decision.decision_id
        rec_id = decision.recommendation_id

        with self.transaction() as cur:
            # 1. Replay check via processed_decisions (Atomic Primary Key constraint)
            if is_accepted:
                cur.execute(
                    """
                    INSERT INTO processed_decisions (decision_id, recommendation_id, processed_at, outcome)
                    VALUES (?, ?, ?, ?);
                    """,
                    (dec_id, rec_id, received_at, "ACCEPTED"),
                )
            else:
                cur.execute(
                    """
                    INSERT OR IGNORE INTO processed_decisions (decision_id, recommendation_id, processed_at, outcome)
                    VALUES (?, ?, ?, ?);
                    """,
                    (dec_id, rec_id, received_at, "REJECTED_ATTEMPT"),
                )

            # 2. Concurrency check & state update if accepted
            if is_accepted and updated_recommendation is not None:
                # Concurrency verification: verify recommendation is currently in Pending Review
                cur.execute(
                    "SELECT status FROM recommendations WHERE recommendation_id = ?;",
                    (rec_id,),
                )
                row = cur.fetchone()
                if not row:
                    raise KeyError(f"Recommendation '{rec_id}' not found.")
                current_db_status = row["status"]
                if current_db_status != "Pending Review":
                    raise ValueError(
                        f"Concurrency conflict: recommendation '{rec_id}' status is '{current_db_status}', "
                        f"cannot apply decision."
                    )

                # Update recommendation state
                cur.execute(
                    """
                    UPDATE recommendations
                    SET status = ?, payload_json = ?
                    WHERE recommendation_id = ?;
                    """,
                    (
                        updated_recommendation.status,
                        json.dumps(updated_recommendation.to_dict()),
                        rec_id,
                    ),
                )

                # Insert into approval_decisions
                cur.execute(
                    """
                    INSERT INTO approval_decisions (
                        decision_id, recommendation_id, operator_id, role, decision,
                        reason, evidence_hash, signed_at, received_at, payload_json
                    ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                    """,
                    (
                        decision.decision_id,
                        rec_id,
                        decision.operator_id,
                        decision.role,
                        decision.decision,
                        decision.reason,
                        decision.evidence_hash,
                        decision.signed_at,
                        received_at,
                        json.dumps(decision.to_dict()),
                    ),
                )

            # 3. Insert audit entry (both for accepted and rejected attempts)
            cur.execute(
                """
                INSERT INTO audit_entries (
                    sequence_number, operator_id, role, decision, timestamp,
                    recommendation_id, decision_id, evidence_hash, state_transition,
                    reason, prev_audit_hash, entry_hash, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    audit_entry.sequence_number,
                    audit_entry.operator_id,
                    audit_entry.role,
                    audit_entry.decision,
                    audit_entry.timestamp,
                    audit_entry.recommendation_id,
                    audit_entry.decision_id,
                    audit_entry.evidence_hash,
                    audit_entry.state_transition,
                    audit_entry.reason,
                    audit_entry.prev_audit_hash,
                    audit_entry.entry_hash,
                    json.dumps(audit_entry.to_dict()),
                ),
            )

    def get_approval(self, recommendation_id: str) -> Optional[ApprovalDecision]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute(
                "SELECT payload_json FROM approval_decisions WHERE recommendation_id = ?;",
                (recommendation_id,),
            )
            row = cur.fetchone()
            if row:
                return ApprovalDecision.from_dict(json.loads(row["payload_json"]))
            return None

    def get_all_approvals(self) -> dict[str, ApprovalDecision]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute("SELECT recommendation_id, payload_json FROM approval_decisions;")
            return {row["recommendation_id"]: ApprovalDecision.from_dict(json.loads(row["payload_json"])) for row in cur.fetchall()}

    def append_audit_entry(self, audit_entry: AuditEntry) -> None:
        with self.transaction() as cur:
            cur.execute(
                """
                INSERT INTO audit_entries (
                    sequence_number, operator_id, role, decision, timestamp,
                    recommendation_id, decision_id, evidence_hash, state_transition,
                    reason, prev_audit_hash, entry_hash, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    audit_entry.sequence_number,
                    audit_entry.operator_id,
                    audit_entry.role,
                    audit_entry.decision,
                    audit_entry.timestamp,
                    audit_entry.recommendation_id,
                    audit_entry.decision_id,
                    audit_entry.evidence_hash,
                    audit_entry.state_transition,
                    audit_entry.reason,
                    audit_entry.prev_audit_hash,
                    audit_entry.entry_hash,
                    json.dumps(audit_entry.to_dict()),
                ),
            )

    def get_audit_entries(self) -> list[AuditEntry]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute("SELECT payload_json FROM audit_entries ORDER BY sequence_number ASC;")
            entries = []
            for row in cur.fetchall():
                d = json.loads(row["payload_json"])
                entries.append(
                    AuditEntry(
                        sequence_number=d["sequence_number"],
                        operator_id=d["operator_id"],
                        role=d["role"],
                        decision=d["decision"],
                        timestamp=d["timestamp"],
                        recommendation_id=d["recommendation_id"],
                        decision_id=d["decision_id"],
                        evidence_hash=d["evidence_hash"],
                        state_transition=d["state_transition"],
                        reason=d["reason"],
                        prev_audit_hash=d["prev_audit_hash"],
                        entry_hash=d["entry_hash"],
                    )
                )
            return entries

    def get_last_audit_entry(self) -> Optional[AuditEntry]:
        entries = self.get_audit_entries()
        return entries[-1] if entries else None

    def export_audit_to_jsonl(self, output_path: str | Path) -> int:
        entries = self.get_audit_entries()
        return export_audit_ledger_to_jsonl(entries, output_path)

    def record_invalidation(
        self,
        invalidation_record: InvalidationRecord,
        updated_recommendation: Recommendation,
        audit_entry: AuditEntry,
    ) -> None:
        rec_id = updated_recommendation.recommendation_id

        with self.transaction() as cur:
            # 1. Update recommendation status to Invalidated
            cur.execute(
                """
                UPDATE recommendations
                SET status = ?, payload_json = ?
                WHERE recommendation_id = ?;
                """,
                (
                    updated_recommendation.status,
                    json.dumps(updated_recommendation.to_dict()),
                    rec_id,
                ),
            )

            # 2. Record invalidation history
            cur.execute(
                """
                INSERT INTO invalidation_history (
                    recommendation_id, invalidation_reason, invalidated_at,
                    original_evidence_hash, new_evidence_hash, original_recommendation_hash,
                    new_recommendation_hash, previous_approval_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    rec_id,
                    invalidation_record.invalidation_reason,
                    invalidation_record.invalidated_at,
                    invalidation_record.original_evidence_hash,
                    invalidation_record.new_evidence_hash,
                    invalidation_record.original_recommendation_hash,
                    invalidation_record.new_recommendation_hash,
                    json.dumps(invalidation_record.previous_approval.to_dict()),
                ),
            )

            # 3. Append invalidation audit entry
            cur.execute(
                """
                INSERT INTO audit_entries (
                    sequence_number, operator_id, role, decision, timestamp,
                    recommendation_id, decision_id, evidence_hash, state_transition,
                    reason, prev_audit_hash, entry_hash, payload_json
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
                """,
                (
                    audit_entry.sequence_number,
                    audit_entry.operator_id,
                    audit_entry.role,
                    audit_entry.decision,
                    audit_entry.timestamp,
                    audit_entry.recommendation_id,
                    audit_entry.decision_id,
                    audit_entry.evidence_hash,
                    audit_entry.state_transition,
                    audit_entry.reason,
                    audit_entry.prev_audit_hash,
                    audit_entry.entry_hash,
                    json.dumps(audit_entry.to_dict()),
                ),
            )

    def get_invalidation_history(self, recommendation_id: str) -> list[InvalidationRecord]:
        conn = self._get_connection()
        records: list[InvalidationRecord] = []
        with self._lock:
            cur = conn.execute(
                """
                SELECT recommendation_id, invalidation_reason, invalidated_at,
                       original_evidence_hash, new_evidence_hash, original_recommendation_hash,
                       new_recommendation_hash, previous_approval_json
                FROM invalidation_history
                WHERE recommendation_id = ?
                ORDER BY id ASC;
                """,
                (recommendation_id,),
            )
            for row in cur.fetchall():
                prev_app = ApprovalDecision.from_dict(json.loads(row["previous_approval_json"]))
                records.append(
                    InvalidationRecord(
                        recommendation_id=row["recommendation_id"],
                        invalidation_reason=row["invalidation_reason"],
                        previous_approval=prev_app,
                        invalidated_at=row["invalidated_at"],
                        original_evidence_hash=row["original_evidence_hash"],
                        new_evidence_hash=row["new_evidence_hash"],
                        original_recommendation_hash=row["original_recommendation_hash"],
                        new_recommendation_hash=row["new_recommendation_hash"],
                    )
                )
        return records

    def get_all_invalidation_history(self) -> dict[str, list[InvalidationRecord]]:
        conn = self._get_connection()
        result: dict[str, list[InvalidationRecord]] = {}
        with self._lock:
            cur = conn.execute(
                """
                SELECT recommendation_id, invalidation_reason, invalidated_at,
                       original_evidence_hash, new_evidence_hash, original_recommendation_hash,
                       new_recommendation_hash, previous_approval_json
                FROM invalidation_history
                ORDER BY recommendation_id, id ASC;
                """
            )
            for row in cur.fetchall():
                rec_id = row["recommendation_id"]
                prev_app = ApprovalDecision.from_dict(json.loads(row["previous_approval_json"]))
                record = InvalidationRecord(
                    recommendation_id=rec_id,
                    invalidation_reason=row["invalidation_reason"],
                    previous_approval=prev_app,
                    invalidated_at=row["invalidated_at"],
                    original_evidence_hash=row["original_evidence_hash"],
                    new_evidence_hash=row["new_evidence_hash"],
                    original_recommendation_hash=row["original_recommendation_hash"],
                    new_recommendation_hash=row["new_recommendation_hash"],
                )
                result.setdefault(rec_id, []).append(record)
        return result

    def is_decision_processed(self, decision_id: str) -> bool:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute(
                "SELECT 1 FROM processed_decisions WHERE decision_id = ? LIMIT 1;",
                (decision_id,),
            )
            return cur.fetchone() is not None

    def load_processed_decision_ids(self) -> set[str]:
        conn = self._get_connection()
        with self._lock:
            cur = conn.execute("SELECT decision_id FROM processed_decisions;")
            return {row["decision_id"] for row in cur.fetchall()}

    def close(self) -> None:
        with self._lock:
            if self._conn is not None:
                self._conn.close()
                self._conn = None
