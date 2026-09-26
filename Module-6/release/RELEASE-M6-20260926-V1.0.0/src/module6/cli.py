"""Command-line interface for Module 6 contract validation."""

import argparse
import json
from pathlib import Path
import sys
from typing import List

from module6.errors import ContractValidationError, ValidationErrorDetail
from module6.serializer import read_jsonl
from module6.validator import validate_message, validate_payload


def _print_error_report(record_index: int | None, errors: List[ValidationErrorDetail]) -> None:
    prefix = f"[Record #{record_index}] " if record_index is not None else ""
    print(f"\n{prefix}Validation FAILED with {len(errors)} violation(s):", file=sys.stderr)
    for err in errors:
        loc = f"[{err.location.upper()}]"
        ctx = f" ({err.message_type}@{err.schema_version})" if err.message_type else ""
        print(f"  - {loc}{ctx} Field '{err.field_path}': {err.message}", file=sys.stderr)


def validate_file(file_path: Path, message_type: str | None = None) -> bool:
    """Validate a JSON file (single envelope or payload) or a JSONL file."""
    if not file_path.exists():
        print(f"Error: File '{file_path}' does not exist.", file=sys.stderr)
        return False

    suffix = file_path.suffix.lower()

    if suffix == ".jsonl":
        try:
            records = read_jsonl(file_path)
        except Exception as e:
            print(f"Failed to read JSONL file: {e}", file=sys.stderr)
            return False

        if not records:
            print(f"Warning: JSONL file '{file_path}' contains 0 records.")
            return True

        total = len(records)
        passed = 0
        failed = 0

        print(f"Validating {total} record(s) in '{file_path}'...")
        for idx, record in enumerate(records, start=1):
            is_valid, errors = validate_message(record, raise_on_error=False)
            if is_valid:
                passed += 1
            else:
                failed += 1
                _print_error_report(idx, errors)

        print(f"\nSummary for {file_path.name}: {passed}/{total} PASSED, {failed} FAILED.")
        return failed == 0

    else:
        # Standard JSON file
        try:
            with open(file_path, "r", encoding="utf-8") as f:
                data = json.load(f)
        except Exception as e:
            print(f"Failed to parse JSON file: {e}", file=sys.stderr)
            return False

        # If user explicitly specified message_type, validate payload directly
        if message_type:
            errors = validate_payload(message_type, data, raise_on_error=False)
            if not errors:
                print(f"SUCCESS: Payload conforms to {message_type} contract.")
                return True
            else:
                _print_error_report(None, errors)
                return False
        else:
            # Validate as full envelope message
            is_valid, errors = validate_message(data, raise_on_error=False)
            if is_valid:
                msg_type = data.get("message_type", "Unknown")
                msg_id = data.get("message_id", "Unknown")
                print(f"SUCCESS: Message [{msg_type}] (id: {msg_id}) conforms to contract.")
                return True
            else:
                _print_error_report(None, errors)
                return False


def main(argv: List[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="module6-validate",
        description="Module 6 Contract Validator CLI for JSON messages and JSONL audit logs.",
    )
    parser.add_argument("file", type=Path, help="Path to JSON or JSONL file to validate")
    parser.add_argument(
        "--type",
        "-t",
        dest="message_type",
        help="Optional: validate file directly as a specific payload type (e.g. SourceFrame)",
    )

    args = parser.parse_args(argv)
    success = validate_file(args.file, message_type=args.message_type)
    return 0 if success else 1


if __name__ == "__main__":
    sys.exit(main())
