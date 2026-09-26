"""Unit tests for the Module 6 validation CLI."""

import json
from pathlib import Path
import pytest

from module6.cli import main
from module6.serializer import write_jsonl

FIXTURES_DIR = Path(__file__).resolve().parent.parent / "fixtures" / "v1"


def test_cli_valid_envelope_file(capsys):
    """CLI should exit 0 and print success on a valid envelope file."""
    valid_file = FIXTURES_DIR / "valid" / "envelope_valid.json"
    exit_code = main([str(valid_file)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "SUCCESS" in captured.out


def test_cli_invalid_envelope_file(capsys):
    """CLI should exit 1 and print violations on an invalid envelope file."""
    invalid_file = FIXTURES_DIR / "invalid" / "envelope_missing_required.json"
    exit_code = main([str(invalid_file)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "FAILED" in captured.err
    assert "message_id" in captured.err


def test_cli_valid_payload_with_type_flag(capsys):
    """CLI should exit 0 when validating a payload file with --type."""
    payload_file = FIXTURES_DIR / "valid" / "unit_event_valid.json"
    exit_code = main([str(payload_file), "--type", "UnitEvent"])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "conforms to UnitEvent contract" in captured.out


def test_cli_invalid_payload_with_type_flag(capsys):
    """CLI should exit 1 when validating an invalid payload file with --type."""
    payload_file = FIXTURES_DIR / "invalid" / "unit_event_invalid_confidence.json"
    exit_code = main([str(payload_file), "-t", "UnitEvent"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "confidence" in captured.err


def test_cli_valid_jsonl_file(tmp_path, capsys):
    """CLI should validate all records in a JSONL file and exit 0."""
    jsonl_file = tmp_path / "valid_stream.jsonl"
    with open(FIXTURES_DIR / "valid" / "envelope_valid.json", "r", encoding="utf-8") as f:
        msg = json.load(f)

    write_jsonl(jsonl_file, [msg, msg])
    exit_code = main([str(jsonl_file)])
    captured = capsys.readouterr()
    assert exit_code == 0
    assert "2/2 PASSED, 0 FAILED" in captured.out


def test_cli_jsonl_file_with_failing_record(tmp_path, capsys):
    """CLI should report failures and exit 1 if any record in JSONL fails."""
    jsonl_file = tmp_path / "corrupted_stream.jsonl"
    with open(FIXTURES_DIR / "valid" / "envelope_valid.json", "r", encoding="utf-8") as f:
        valid_msg = json.load(f)
    with open(FIXTURES_DIR / "invalid" / "envelope_invalid_type.json", "r", encoding="utf-8") as f:
        invalid_msg = json.load(f)

    write_jsonl(jsonl_file, [valid_msg, invalid_msg])
    exit_code = main([str(jsonl_file)])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "1/2 PASSED, 1 FAILED" in captured.out
    assert "[Record #2]" in captured.err


def test_cli_nonexistent_file(capsys):
    """CLI should exit 1 if target file does not exist."""
    exit_code = main(["non_existent_file.json"])
    captured = capsys.readouterr()
    assert exit_code == 1
    assert "does not exist" in captured.err
