from __future__ import annotations

import hashlib
import re
from pathlib import Path

_CHECKSUM_RE = re.compile(r"^sha256:[0-9a-f]{64}$")


def compute_checksum(file_path: str | Path) -> str:
    path = Path(file_path)
    hasher = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1024 * 1024):
            hasher.update(chunk)
    return f"sha256:{hasher.hexdigest()}"


def compute_bytes_checksum(payload: bytes) -> str:
    return f"sha256:{hashlib.sha256(payload).hexdigest()}"


def is_valid_checksum(value: str) -> bool:
    return bool(value and _CHECKSUM_RE.fullmatch(value))


def verify_checksum(payload: bytes, expected: str) -> bool:
    return compute_bytes_checksum(payload) == expected


def verify_file_checksum(file_path: str | Path, expected: str) -> bool:
    return compute_checksum(file_path) == expected
