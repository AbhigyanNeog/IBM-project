from __future__ import annotations

import hashlib
import re
from pathlib import Path

_CHECKSUM_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def compute_checksum(file_path: str | Path) -> str:
    return compute_bytes_checksum(Path(file_path).read_bytes())


def compute_bytes_checksum(payload: bytes) -> str:
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def is_valid_checksum(value: str) -> bool:
    return bool(value and _CHECKSUM_RE.fullmatch(value))


def verify_checksum(payload: bytes, expected: str) -> bool:
    return compute_bytes_checksum(payload) == expected
