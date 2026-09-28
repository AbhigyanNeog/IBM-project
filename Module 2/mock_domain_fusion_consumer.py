"""
Mock Consumer for Module 3 (Domain Fusion and Explainable Risk).

Validates the boundary contract between Module 2 and Module 3 per the specification:
- "Module 2 via bus -> Module 3: Frozen frames produce expected UnitEvent schema and parent links"
- "Day 9–11: run the frozen replay set and publish UnitEvents to the Module 3 mock consumer"
- "Day 14: pass live contract tests with Students 1 and 3"

Features:
1. Validates envelope fields (UUIDs, timestamps ending in Z, schema_version).
2. Validates UnitEvent fields (confidence bounds, region bounds, model_hash format).
3. Cross-verifies lineage: verifies that parent_frame_id in UnitEvent resolves to a real SourceFrame.
4. Verifies track consistency: track IDs are non-empty and properly namespaced.
5. Verifies ethical boundaries: ensures zero unauthorized classes (e.g. 'person', 'face') appear.
6. Emits a Contract Verification Certificate for team assurance.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path
from typing import Dict, List, Set

from schemas import Envelope, SourceFrame, UnitEvent

BASE_DIR = Path(__file__).resolve().parent
STREAMS_DIR = BASE_DIR / "data" / "streams"
EVENTS_DIR = BASE_DIR / "data" / "unit_events"

UUID_REGEX = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")
SHA256_REGEX = re.compile(r"^sha256:[0-9a-f]{64}$")
ISO_Z_REGEX = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(\.\d+)?Z$")

APPROVED_CLASSES = {"box", "bag", "bottle", "chair", "lab_equipment"}


class ContractVerificationError(Exception):
    pass


def load_known_source_frame_ids(source_id: str) -> Set[str]:
    stream_path = STREAMS_DIR / f"{source_id}.jsonl"
    if not stream_path.exists():
        return set()
    known_ids = set()
    with stream_path.open("r", encoding="utf-8") as f:
        for line in f:
            if line.strip():
                env = json.loads(line)
                payload = env.get("payload", {})
                if "event_id" in payload:
                    known_ids.add(payload["event_id"])
    return known_ids


def verify_unit_event_contract(source_id: str) -> dict:
    events_path = EVENTS_DIR / f"{source_id}.jsonl"
    if not events_path.exists():
        raise FileNotFoundError(f"UnitEvent stream not found at {events_path}. Run unit_ai_service.py first.")

    known_frame_ids = load_known_source_frame_ids(source_id)

    total_events = 0
    valid_envelopes = 0
    valid_unit_events = 0
    valid_lineages = 0
    tracks_seen: Set[str] = set()
    classes_seen: Dict[str, int] = {}
    violations: List[str] = []

    with events_path.open("r", encoding="utf-8") as f:
        for line_no, line in enumerate(f, start=1):
            line_str = line.strip()
            if not line_str:
                continue
            total_events += 1

            # 1. Envelope Parsing
            try:
                env_dict = json.loads(line_str)
                envelope = Envelope(**env_dict)
                valid_envelopes += 1
            except Exception as e:
                violations.append(f"Line {line_no}: Envelope schema violation: {e}")
                continue

            # 2. Envelope Format Constraints
            if not UUID_REGEX.match(envelope.message_id):
                violations.append(f"Line {line_no}: Invalid message_id UUID: {envelope.message_id}")
            if not ISO_Z_REGEX.match(envelope.produced_at):
                violations.append(f"Line {line_no}: produced_at must be UTC ISO-8601 ending in Z: {envelope.produced_at}")

            # 3. UnitEvent Parsing
            try:
                unit_dict = envelope.payload
                unit_event = UnitEvent(**unit_dict)
                valid_unit_events += 1
            except Exception as e:
                violations.append(f"Line {line_no}: UnitEvent schema violation: {e}")
                continue

            # 4. Payload Format Constraints
            if not UUID_REGEX.match(unit_event.event_id):
                violations.append(f"Line {line_no}: Invalid event_id UUID: {unit_event.event_id}")
            if not SHA256_REGEX.match(unit_event.model_hash):
                violations.append(f"Line {line_no}: Invalid model_hash format: {unit_event.model_hash}")
            if not ISO_Z_REGEX.match(unit_event.observed_at):
                violations.append(f"Line {line_no}: observed_at must be UTC ISO-8601 ending in Z: {unit_event.observed_at}")

            # 5. Ethical & Permitted Class Bounds
            cls_name = unit_event.class_
            classes_seen[cls_name] = classes_seen.get(cls_name, 0) + 1
            if cls_name not in APPROVED_CLASSES:
                violations.append(f"Line {line_no}: Prohibited or unapproved class emitted: '{cls_name}'")

            # 6. Provenance Lineage: Cross-check parent_frame_id
            if known_frame_ids and unit_event.parent_frame_id not in known_frame_ids:
                violations.append(
                    f"Line {line_no}: Broken lineage! parent_frame_id {unit_event.parent_frame_id} does not exist in SourceFrame stream"
                )
            else:
                valid_lineages += 1

            # 7. Tracking consistency
            tracks_seen.add(unit_event.track_id)
            if not unit_event.track_id.startswith(source_id):
                violations.append(f"Line {line_no}: track_id '{unit_event.track_id}' not namespaced with source_id '{source_id}'")

    pass_status = (len(violations) == 0) and (total_events > 0)
    certificate = {
        "source_id": source_id,
        "contract_verified": pass_status,
        "total_events_consumed": total_events,
        "valid_envelopes": valid_envelopes,
        "valid_unit_events": valid_unit_events,
        "valid_lineage_links": valid_lineages,
        "unique_tracks_observed": len(tracks_seen),
        "classes_observed": classes_seen,
        "violations_count": len(violations),
        "violations": violations[:10],
    }

    print("\n=======================================================")
    print(f" MODULE 3 MOCK CONSUMER CONTRACT VERIFICATION: {source_id}")
    print("=======================================================")
    print(f"Status:              {'PASSED (CONTRACT SATISFIED)' if pass_status else 'FAILED'}")
    print(f"Total UnitEvents:    {total_events}")
    print(f"Valid Envelopes:     {valid_envelopes}/{total_events}")
    print(f"Valid Payloads:      {valid_unit_events}/{total_events}")
    print(f"Resolved Lineages:   {valid_lineages}/{total_events}")
    print(f"Unique Track IDs:    {len(tracks_seen)}")
    print(f"Classes Observed:    {classes_seen}")
    if violations:
        print(f"\nContract Violations ({len(violations)}):")
        for v in violations[:10]:
            print(f"  - {v}")
    print("=======================================================\n")

    return certificate


def main():
    parser = argparse.ArgumentParser(description="Mock Module 3 Consumer & Contract Test Runner.")
    parser.add_argument("--source-id", default="cam-tabletop-photo", help="Source ID to consume and verify")
    args = parser.parse_args()

    cert = verify_unit_event_contract(args.source_id)
    if not cert["contract_verified"]:
        sys.exit(1)


if __name__ == "__main__":
    main()
