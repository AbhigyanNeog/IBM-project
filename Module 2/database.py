"""
SQLite persistent storage for Unit AI (Module 2).

Persists:
- Raw Observations (detections)
- Active and past Tracks (with history and kinematics)
- Schema-compliant UnitEvents
- Telemetry and Source information
"""

from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path
from typing import Any, Dict, List, Optional

from schemas import UnitEvent, now_iso

DEFAULT_DB_PATH = Path(__file__).resolve().parent / "data" / "unit_ai.db"


class Database:
    def __init__(self, db_path: Optional[Path | str] = None):
        self.db_path = Path(db_path) if db_path else DEFAULT_DB_PATH
        self.db_path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._init_tables()

    def _get_connection(self) -> sqlite3.Connection:
        conn = sqlite3.connect(str(self.db_path), timeout=10.0)
        conn.row_factory = sqlite3.Row
        return conn

    def _init_tables(self) -> None:
        with self._lock, self._get_connection() as conn:
            cur = conn.cursor()
            cur.execute("""
                CREATE TABLE IF NOT EXISTS observations (
                    id INTEGER PRIMARY KEY AUTOINCREMENT,
                    event_id TEXT,
                    source_id TEXT,
                    parent_frame_id TEXT,
                    class_name TEXT,
                    confidence REAL,
                    bbox_x REAL,
                    bbox_y REAL,
                    bbox_w REAL,
                    bbox_h REAL,
                    observed_at TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS tracks (
                    track_id TEXT PRIMARY KEY,
                    source_id TEXT,
                    class_name TEXT,
                    first_seen TEXT,
                    last_seen TEXT,
                    hits INTEGER,
                    misses INTEGER,
                    velocity REAL,
                    direction REAL,
                    history_json TEXT
                )
            """)
            cur.execute("""
                CREATE TABLE IF NOT EXISTS unit_events (
                    event_id TEXT PRIMARY KEY,
                    parent_frame_id TEXT,
                    source_id TEXT,
                    model_id TEXT,
                    model_hash TEXT,
                    class_name TEXT,
                    track_id TEXT,
                    confidence REAL,
                    observed_at TEXT,
                    region_json TEXT,
                    position_json TEXT,
                    velocity REAL,
                    direction REAL,
                    track_history_json TEXT,
                    provenance_json TEXT,
                    local_condition TEXT,
                    raw_payload TEXT
                )
            """)
            conn.commit()

    def save_observation(
        self,
        event_id: str,
        source_id: str,
        parent_frame_id: str,
        class_name: str,
        confidence: float,
        x: float,
        y: float,
        w: float,
        h: float,
        observed_at: Optional[str] = None
    ) -> None:
        observed_at = observed_at or now_iso()
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO observations 
                (event_id, source_id, parent_frame_id, class_name, confidence, bbox_x, bbox_y, bbox_w, bbox_h, observed_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (event_id, source_id, parent_frame_id, class_name, confidence, x, y, w, h, observed_at)
            )
            conn.commit()

    def save_track(
        self,
        track_id: str,
        source_id: str,
        class_name: str,
        first_seen: str,
        last_seen: str,
        hits: int,
        misses: int,
        velocity: float,
        direction: float,
        history: List[dict]
    ) -> None:
        history_json = json.dumps(history)
        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT INTO tracks 
                (track_id, source_id, class_name, first_seen, last_seen, hits, misses, velocity, direction, history_json)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                ON CONFLICT(track_id) DO UPDATE SET
                    last_seen=excluded.last_seen,
                    hits=excluded.hits,
                    misses=excluded.misses,
                    velocity=excluded.velocity,
                    direction=excluded.direction,
                    history_json=excluded.history_json
                """,
                (track_id, source_id, class_name, first_seen, last_seen, hits, misses, velocity, direction, history_json)
            )
            conn.commit()

    def save_unit_event(self, event: UnitEvent, raw_payload: Optional[dict] = None) -> None:
        region_json = json.dumps(event.region.model_dump())
        pos_json = json.dumps(event.position) if event.position else None
        history_json = json.dumps(event.track_history) if event.track_history else None
        prov_json = json.dumps(event.provenance) if event.provenance else None
        raw_text = json.dumps(raw_payload or event.model_dump(by_alias=True))

        with self._lock, self._get_connection() as conn:
            conn.execute(
                """
                INSERT OR REPLACE INTO unit_events
                (event_id, parent_frame_id, source_id, model_id, model_hash, class_name,
                 track_id, confidence, observed_at, region_json, position_json, velocity,
                 direction, track_history_json, provenance_json, local_condition, raw_payload)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    event.event_id,
                    event.parent_frame_id,
                    event.source_id or "unknown",
                    event.model_id,
                    event.model_hash,
                    event.class_,
                    event.track_id,
                    event.confidence,
                    event.observed_at,
                    region_json,
                    pos_json,
                    event.velocity,
                    event.direction,
                    history_json,
                    prov_json,
                    event.local_condition,
                    raw_text
                )
            )
            conn.commit()

    def get_observations(self, source_id: Optional[str] = None, limit: int = 100) -> List[dict]:
        with self._lock, self._get_connection() as conn:
            if source_id:
                cur = conn.execute(
                    "SELECT * FROM observations WHERE source_id = ? ORDER BY id DESC LIMIT ?",
                    (source_id, limit)
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM observations ORDER BY id DESC LIMIT ?",
                    (limit,)
                )
            rows = cur.fetchall()
            return [dict(r) for r in rows]

    def get_tracks(self, source_id: Optional[str] = None, limit: int = 100) -> List[dict]:
        with self._lock, self._get_connection() as conn:
            if source_id:
                cur = conn.execute(
                    "SELECT * FROM tracks WHERE source_id = ? ORDER BY last_seen DESC LIMIT ?",
                    (source_id, limit)
                )
            else:
                cur = conn.execute(
                    "SELECT * FROM tracks ORDER BY last_seen DESC LIMIT ?",
                    (limit,)
                )
            rows = cur.fetchall()
            res = []
            for r in rows:
                d = dict(r)
                if d.get("history_json"):
                    try:
                        d["history"] = json.loads(d["history_json"])
                    except Exception:
                        d["history"] = []
                res.append(d)
            return res

    def get_events(
        self,
        source_id: Optional[str] = None,
        track_id: Optional[str] = None,
        limit: int = 100
    ) -> List[dict]:
        with self._lock, self._get_connection() as conn:
            query = "SELECT * FROM unit_events WHERE 1=1"
            params: list[Any] = []
            if source_id:
                query += " AND source_id = ?"
                params.append(source_id)
            if track_id:
                query += " AND track_id = ?"
                params.append(track_id)
            query += " ORDER BY observed_at DESC LIMIT ?"
            params.append(limit)

            cur = conn.execute(query, params)
            rows = cur.fetchall()
            res = []
            for r in rows:
                d = dict(r)
                for field in ("region_json", "position_json", "track_history_json", "provenance_json", "raw_payload"):
                    if d.get(field):
                        try:
                            d[field.replace("_json", "")] = json.loads(d[field])
                        except Exception:
                            pass
                res.append(d)
            return res

    def get_stats(self) -> dict:
        with self._lock, self._get_connection() as conn:
            obs_count = conn.execute("SELECT COUNT(*) FROM observations").fetchone()[0]
            track_count = conn.execute("SELECT COUNT(*) FROM tracks").fetchone()[0]
            event_count = conn.execute("SELECT COUNT(*) FROM unit_events").fetchone()[0]
            return {
                "total_observations": obs_count,
                "total_tracks": track_count,
                "total_unit_events": event_count,
                "db_path": str(self.db_path)
            }

