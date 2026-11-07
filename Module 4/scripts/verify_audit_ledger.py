#!/usr/bin/env python3
"""Module 4 — Central AI & Human Approval Service
Cryptographic Audit Ledger Standalone Verification Tool.

Authoritative Reference: Six_Module_Work_Plan_Hierarchical_AI.pdf (Pages 17–18).

Verifies the cryptographic integrity and state-machine legality of the
append-only audit ledger stored in a SQLite database or exported to JSONL.

Verification checks:
1. Valid sequence numbers (monotonic, gapless, strictly increasing from 1)
2. No duplicate sequence numbers
3. Exact SHA-256 previous-hash chain linkage (genesis block to latest)
4. Canonical payload hashing (tamper detection on any field or column)
5. Evidence hash format adherence (sha256:64hex)
6. State machine transition validity and terminal state immutability
7. Replay prevention (no multiple successful applications of same decision_id)
8. Cross-check between SQLite table columns and payload_json

Exit codes:
  0: Integrity fully verified (PASS)
  1: Integrity violation / tampering detected (FAIL)
  2: Invocation / argument / IO error
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
from typing import Any, Optional

# Ensure Module 4 root is in sys.path
SCRIPT_DIR = Path(__file__).resolve().parent
MODULE4_ROOT = SCRIPT_DIR.parent
if str(MODULE4_ROOT) not in sys.path:
    sys.path.insert(0, str(MODULE4_ROOT))

from services.approval.audit import (
    GENESIS_HASH,
    AuditEntry,
    AuditVerificationResult,
    export_audit_ledger_to_jsonl,
    load_audit_entries_from_sqlite,
    load_audit_ledger_from_jsonl,
    verify_audit_ledger,
)


def verify_source(
    *,
    db_path: Optional[str | Path] = None,
    jsonl_path: Optional[str | Path] = None,
) -> tuple[bool, list[str], list[AuditEntry], str, str]:
    """Load and verify audit entries from either SQLite or JSONL.

    Returns:
        tuple of (is_valid, errors, entries, source_type, source_path_str)
    """
    if db_path and jsonl_path:
        raise ValueError("Specify either --db or --jsonl, not both.")

    if db_path:
        source_type = "sqlite"
        source_path = str(db_path)
        entries, load_errors = load_audit_entries_from_sqlite(db_path)
    elif jsonl_path:
        source_type = "jsonl"
        source_path = str(jsonl_path)
        entries, load_errors = load_audit_ledger_from_jsonl(jsonl_path)
    else:
        raise ValueError("Must provide either --db or --jsonl.")

    if load_errors:
        return False, load_errors, entries, source_type, source_path

    # Run cryptographic and state machine verification
    verification = verify_audit_ledger(entries)
    all_errors = list(verification.errors)
    is_valid = verification.is_valid and len(all_errors) == 0

    return is_valid, all_errors, entries, source_type, source_path


def format_text_report(
    is_valid: bool,
    errors: list[str],
    entries: list[AuditEntry],
    source_type: str,
    source_path: str,
    *,
    verbose: bool = False,
) -> str:
    """Format human-readable audit verification report."""
    lines: list[str] = []
    lines.append("=" * 80)
    lines.append("MODULE 4 — CRYPTOGRAPHIC AUDIT LEDGER VERIFICATION")
    lines.append("Reference: Six_Module_Work_Plan_Hierarchical_AI.pdf (Pages 17–18)")
    lines.append("=" * 80)
    lines.append(f"Source Type:     {source_type.upper()}")
    lines.append(f"Source Path:     {source_path}")
    lines.append(f"Entries Checked: {len(entries)}")
    lines.append(f"Verified At:     {datetime.now(timezone.utc).isoformat()}")

    if entries:
        lines.append(f"Sequence Range:  {entries[0].sequence_number} .. {entries[-1].sequence_number}")
        lines.append(f"Genesis Link:    {entries[0].prev_audit_hash}")
        lines.append(f"Latest Hash:     {entries[-1].entry_hash}")
    else:
        lines.append("Ledger State:    EMPTY (0 entries)")

    lines.append("-" * 80)

    if verbose and entries:
        lines.append("AUDIT CHAIN DETAIL:")
        for e in entries:
            prev_short = e.prev_audit_hash[:18] + "..." if len(e.prev_audit_hash) > 18 else e.prev_audit_hash
            curr_short = e.entry_hash[:18] + "..." if len(e.entry_hash) > 18 else e.entry_hash
            lines.append(
                f"  Seq {e.sequence_number:04d} | {e.timestamp} | {e.operator_id} ({e.role}) | "
                f"Decision: {e.decision} | Transition: {e.state_transition}"
            )
            lines.append(
                f"           PrevHash: {prev_short} -> Hash: {curr_short}"
            )
        lines.append("-" * 80)

    if is_valid:
        lines.append("VERIFICATION CHECKS:")
        lines.append("  [PASS] Sequence Continuity & Gapless Monotonic Ordering")
        lines.append("  [PASS] SHA-256 Prev-Audit Hash Chain Linkage")
        lines.append("  [PASS] Canonical Content Recalculation & Tamper Resistance")
        lines.append("  [PASS] Evidence Hash Format & Integrity (sha256:64hex)")
        lines.append("  [PASS] State Machine Transitions & Terminal State Invariants")
        lines.append("  [PASS] Replay Prevention & Idempotency Enforcement")
        lines.append("-" * 80)
        lines.append(">>> VERDICT: AUDIT LEDGER INTEGRITY VERIFIED (PASS) <<<")
    else:
        lines.append(f"VERIFICATION FAILURES DETECTED ({len(errors)} error(s)):")
        for i, err in enumerate(errors, start=1):
            lines.append(f"  {i}. {err}")
        lines.append("-" * 80)
        lines.append(">>> VERDICT: AUDIT LEDGER INTEGRITY VIOLATION (FAIL) <<<")

    lines.append("=" * 80)
    return "\n".join(lines)


def format_json_report(
    is_valid: bool,
    errors: list[str],
    entries: list[AuditEntry],
    source_type: str,
    source_path: str,
    *,
    verbose: bool = False,
) -> dict[str, Any]:
    """Format machine-readable audit verification report."""
    report: dict[str, Any] = {
        "is_valid": is_valid,
        "status": "PASS" if is_valid else "FAIL",
        "source_type": source_type,
        "source_path": source_path,
        "entries_checked": len(entries),
        "error_count": len(errors),
        "errors": errors,
        "verified_at": datetime.now(timezone.utc).isoformat(),
        "first_sequence": entries[0].sequence_number if entries else None,
        "latest_sequence": entries[-1].sequence_number if entries else None,
        "latest_entry_hash": entries[-1].entry_hash if entries else None,
        "genesis_hash": GENESIS_HASH,
    }
    if verbose and entries:
        report["entries"] = [e.to_dict() for e in entries]
    return report


def main(argv: Optional[list[str]] = None) -> int:
    parser = argparse.ArgumentParser(
        description="Verify cryptographic integrity of Module 4 append-only audit ledger."
    )
    group = parser.add_mutually_exclusive_group(required=False)
    group.add_argument(
        "--db",
        "--database",
        dest="db_path",
        help="Path to SQLite database containing audit_entries table.",
    )
    group.add_argument(
        "--jsonl",
        "--file",
        dest="jsonl_path",
        help="Path to JSONL audit export file.",
    )
    parser.add_argument(
        "--export-jsonl",
        dest="export_jsonl_path",
        help="Optional path to export verified SQLite audit records to JSONL.",
    )
    parser.add_argument(
        "--format",
        choices=["text", "json"],
        default="text",
        help="Output report format (default: text).",
    )
    parser.add_argument(
        "-v",
        "--verbose",
        action="store_true",
        help="Display detailed entry-by-entry diagnostics.",
    )

    args = parser.parse_args(argv)

    # Default fallback: check default Module 4 database if neither is specified
    db_path = args.db_path
    jsonl_path = args.jsonl_path

    if not db_path and not jsonl_path:
        default_db = MODULE4_ROOT / "data" / "approval_service.db"
        if default_db.exists():
            db_path = default_db
        else:
            sys.stderr.write(
                "Error: No audit source specified. Provide either --db <path> or --jsonl <path>.\n"
            )
            parser.print_help(sys.stderr)
            return 2

    target_path = Path(db_path if db_path else jsonl_path)
    if not target_path.exists():
        sys.stderr.write(f"Error: Target file not found: '{target_path}'\n")
        return 2

    try:
        is_valid, errors, entries, source_type, source_path = verify_source(
            db_path=db_path,
            jsonl_path=jsonl_path,
        )
    except Exception as exc:
        sys.stderr.write(f"Fatal error during verification: {exc}\n")
        return 2

    # Handle optional JSONL export from SQLite
    if args.export_jsonl_path and source_type == "sqlite":
        if is_valid:
            try:
                count = export_audit_ledger_to_jsonl(entries, args.export_jsonl_path)
                if args.format == "text":
                    print(f"[EXPORT] Successfully exported {count} audit entries to: {args.export_jsonl_path}")
            except Exception as exc:
                sys.stderr.write(f"Error exporting to JSONL: {exc}\n")
                return 2
        else:
            sys.stderr.write(
                f"[EXPORT SKIPPED] Cannot export corrupted audit ledger to {args.export_jsonl_path}\n"
            )

    # Output report
    if args.format == "json":
        report_dict = format_json_report(
            is_valid, errors, entries, source_type, source_path, verbose=args.verbose
        )
        print(json.dumps(report_dict, indent=2))
    else:
        report_text = format_text_report(
            is_valid, errors, entries, source_type, source_path, verbose=args.verbose
        )
        print(report_text)

    return 0 if is_valid else 1


if __name__ == "__main__":
    sys.exit(main())

