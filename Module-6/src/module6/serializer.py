"""Deterministic JSON Lines (.jsonl) serializer and deserializer for audit and replay."""

import json
from pathlib import Path
from typing import Any, Iterable, Union


def serialize_jsonl(
    messages: Union[dict[str, Any], Iterable[dict[str, Any]]],
    sort_keys: bool = True,
) -> str:
    """Serialize one or more message dictionaries to JSON Lines (.jsonl) format.

    Args:
        messages: A single message dictionary or an iterable of message dictionaries.
        sort_keys: If True, key order is deterministic across runs.

    Returns:
        A string containing newline-delimited JSON records ending with a newline.
    """
    if isinstance(messages, dict):
        records = [messages]
    else:
        records = list(messages)

    lines = []
    for record in records:
        # Use separators=(',', ':') to eliminate non-deterministic whitespace
        line = json.dumps(record, sort_keys=sort_keys, separators=(",", ":"), ensure_ascii=False)
        lines.append(line)

    return "\n".join(lines) + ("\n" if lines else "")


def deserialize_jsonl(content_or_lines: Union[str, Iterable[str]]) -> list[dict[str, Any]]:
    """Deserialize JSON Lines (.jsonl) content into a list of message dictionaries.

    Preserves all fields, UUIDs, timestamps, and correlation IDs without modification.

    Args:
        content_or_lines: Full JSONL string or an iterable of string lines.

    Returns:
        List of parsed JSON objects.
    """
    if isinstance(content_or_lines, str):
        raw_lines = content_or_lines.splitlines()
    else:
        raw_lines = list(content_or_lines)

    results: list[dict[str, Any]] = []
    for line_num, line in enumerate(raw_lines, start=1):
        stripped = line.strip()
        if not stripped:
            continue
        try:
            parsed = json.loads(stripped)
            results.append(parsed)
        except json.JSONDecodeError as e:
            raise ValueError(f"Invalid JSON at line {line_num}: {e}") from e

    return results


def write_jsonl(
    path: Union[str, Path],
    messages: Union[dict[str, Any], Iterable[dict[str, Any]]],
    append: bool = False,
    sort_keys: bool = True,
) -> int:
    """Write message records to a .jsonl file.

    Args:
        path: File destination path.
        messages: Single message or iterable of messages.
        append: If True, appends to the file instead of overwriting.
        sort_keys: If True, writes keys deterministically sorted.

    Returns:
        Number of records written.
    """
    dest_path = Path(path)
    dest_path.parent.mkdir(parents=True, exist_ok=True)

    if isinstance(messages, dict):
        records = [messages]
    else:
        records = list(messages)

    mode = "a" if append else "w"
    serialized = serialize_jsonl(records, sort_keys=sort_keys)
    with open(dest_path, mode, encoding="utf-8") as f:
        f.write(serialized)

    return len(records)


def read_jsonl(path: Union[str, Path]) -> list[dict[str, Any]]:
    """Read and deserialize message records from a .jsonl file.

    Args:
        path: Path to the .jsonl file.

    Returns:
        List of deserialized message dictionaries.
    """
    src_path = Path(path)
    with open(src_path, "r", encoding="utf-8") as f:
        return deserialize_jsonl(f)
