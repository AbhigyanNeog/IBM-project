"""Module 6 Offline Dataset SHA-256 Checksum Utility.

Provides deterministic cryptographic hashing and metadata extraction for air-gapped
dataset verification without network access.
"""

from datetime import datetime, timezone
import fnmatch
import hashlib
from pathlib import Path
from typing import Any, Optional, Sequence, Union
import zipfile


def calculate_sha256(path: Union[str, Path], chunk_size: int = 65536) -> str:
    """Calculate the cryptographic SHA-256 hex digest of a file or directory.

    For files, streams contents in binary chunks.
    For directories, deterministically computes a composite SHA-256 hash across all
    child files ordered alphabetically by POSIX relative path.

    Args:
        path: Path to the target file or directory.
        chunk_size: Read buffer size in bytes for file streaming.

    Returns:
        Lowercase hexadecimal SHA-256 digest string.

    Raises:
        FileNotFoundError: If the specified path does not exist.
    """
    target = Path(path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Target path does not exist: '{target}'")

    if target.is_file():
        hasher = hashlib.sha256()
        with open(target, "rb") as f:
            while chunk := f.read(chunk_size):
                hasher.update(chunk)
        return hasher.hexdigest().lower()

    if target.is_dir():
        # Directory composite hash
        composite_hasher = hashlib.sha256()
        all_files = sorted(
            [p for p in target.rglob("*") if p.is_file()],
            key=lambda p: p.relative_to(target).as_posix(),
        )

        for file_path in all_files:
            rel_path = file_path.relative_to(target).as_posix()
            file_hash = calculate_sha256(file_path, chunk_size=chunk_size)
            # Incorporate normalized path and file content digest
            entry_line = f"{rel_path}:{file_hash}\n".encode("utf-8")
            composite_hasher.update(entry_line)

        return composite_hasher.hexdigest().lower()

    raise ValueError(f"Path is neither a regular file nor a directory: '{target}'")


def calculate_file_metadata(path: Union[str, Path]) -> dict[str, Any]:
    """Extract metadata and compute the SHA-256 hash of a single file.

    Args:
        path: Path to the file.

    Returns:
        Dictionary containing path, filename, size_bytes, sha256, and modified_at.

    Raises:
        FileNotFoundError: If the file does not exist.
        ValueError: If path is a directory.
    """
    target = Path(path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"File not found: '{target}'")
    if not target.is_file():
        raise ValueError(f"Path is not a regular file: '{target}'")

    stat = target.stat()
    file_hash = calculate_sha256(target)
    modified_dt = datetime.fromtimestamp(stat.st_mtime, tz=timezone.utc).isoformat()

    return {
        "path": str(target),
        "filename": target.name,
        "size_bytes": stat.st_size,
        "sha256": file_hash,
        "modified_at": modified_dt,
    }


def calculate_dataset_checksums(
    directory: Union[str, Path],
    exclude_patterns: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    """Traverse a dataset directory and calculate comprehensive checksum records.

    Performs deterministic ordering and calculates individual file digests as well
    as an overall composite hash and aggregated byte totals.

    Args:
        directory: Root directory of the dataset.
        exclude_patterns: Optional glob patterns to skip (e.g. ['*.tmp']).

    Returns:
        Dictionary containing file_count, total_size_bytes, composite sha256, and per-file map.

    Raises:
        FileNotFoundError: If directory does not exist.
        NotADirectoryError: If path is not a directory.
    """
    target = Path(directory).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Dataset directory not found: '{target}'")
    if not target.is_dir():
        raise NotADirectoryError(f"Path is not a directory: '{target}'")

    excludes = list(exclude_patterns) if exclude_patterns else []

    all_files = sorted(
        [p for p in target.rglob("*") if p.is_file()],
        key=lambda p: p.relative_to(target).as_posix(),
    )

    filtered_files = []
    for f in all_files:
        rel = f.relative_to(target).as_posix()
        skip = False
        for pat in excludes:
            if fnmatch.fnmatch(rel, pat) or fnmatch.fnmatch(f.name, pat):
                skip = True
                break
        if not skip:
            filtered_files.append(f)

    files_record: dict[str, dict[str, Any]] = {}
    total_size = 0
    composite_hasher = hashlib.sha256()

    for file_path in filtered_files:
        rel_posix = file_path.relative_to(target).as_posix()
        meta = calculate_file_metadata(file_path)
        total_size += meta["size_bytes"]
        files_record[rel_posix] = {
            "size_bytes": meta["size_bytes"],
            "sha256": meta["sha256"],
        }
        entry_line = f"{rel_posix}:{meta['sha256']}\n".encode("utf-8")
        composite_hasher.update(entry_line)

    composite_hash = composite_hasher.hexdigest().lower()

    return {
        "directory": str(target),
        "file_count": len(filtered_files),
        "total_size_bytes": total_size,
        "sha256": composite_hash,
        "files": files_record,
    }


def verify_file_checksum(path: Union[str, Path], expected_sha256: str) -> bool:
    """Verify whether a file's SHA-256 matches an expected digest string.

    Args:
        path: Path to target file or directory.
        expected_sha256: 64-character expected hexadecimal digest.

    Returns:
        True if hashes match exactly, False otherwise.
    """
    expected = expected_sha256.strip().lower()
    actual = calculate_sha256(path)
    return actual == expected


def verify_zip_archive_integrity(
    path: Union[str, Path],
    chunk_size: int = 65536,
) -> tuple[bool, Optional[str], dict[str, Any]]:
    """Verify the cryptographic SHA-256 digest and internal CRC32 checksums of a ZIP archive.

    Performs complete air-gapped verification of compressed datasets (e.g. MOT17.zip,
    MOT17Labels.zip) without requiring full extraction to disk.

    Args:
        path: Path to the target .zip file.
        chunk_size: Streaming read buffer size for SHA-256 calculation.

    Returns:
        Tuple of (is_valid: bool, error_reason: Optional[str], metadata: dict[str, Any]).
    """
    target = Path(path).resolve()
    if not target.exists():
        return False, f"ZIP archive not found on disk: '{target}'", {}
    if not target.is_file():
        return False, f"Target path is not a regular file: '{target}'", {}

    stat = target.stat()
    sha256_hash = calculate_sha256(target, chunk_size=chunk_size)

    if not zipfile.is_zipfile(target):
        return False, f"File is not a valid ZIP archive or is severely corrupted: '{target}'", {
            "path": str(target),
            "size_bytes": stat.st_size,
            "sha256": sha256_hash,
        }

    try:
        with zipfile.ZipFile(target, "r") as zf:
            # Test CRC32 checksums for each file in the archive
            corrupted_file = zf.testzip()
            if corrupted_file is not None:
                return False, f"Corrupted file member detected in ZIP archive: '{corrupted_file}'", {
                    "path": str(target),
                    "size_bytes": stat.st_size,
                    "sha256": sha256_hash,
                    "corrupted_member": corrupted_file,
                }

            infolist = zf.infolist()
            total_uncompressed = sum(info.file_size for info in infolist)
            member_names = [info.filename for info in infolist]

            metadata = {
                "path": str(target),
                "filename": target.name,
                "size_bytes": stat.st_size,
                "uncompressed_bytes": total_uncompressed,
                "member_count": len(infolist),
                "sha256": sha256_hash,
                "sample_members": member_names[:10],
            }
            return True, None, metadata

    except zipfile.BadZipFile as exc:
        return False, f"Bad ZIP file header or structure: {exc}", {
            "path": str(target),
            "size_bytes": stat.st_size,
            "sha256": sha256_hash,
        }
    except Exception as exc:
        return False, f"Unexpected error reading ZIP archive: {exc}", {
            "path": str(target),
            "size_bytes": stat.st_size,
            "sha256": sha256_hash,
        }


def calculate_asset_metadata(
    path: Union[str, Path],
    exclude_patterns: Optional[Sequence[str]] = None,
) -> dict[str, Any]:
    """Calculate comprehensive metadata and deterministic SHA-256 for any asset type.

    Seamlessly supports:
    - Single files (e.g. .osm.pbf, .jsonl, .weights)
    - ZIP archives (e.g. MOT17.zip, MOT17Labels.zip) with internal CRC inspection
    - Directory hierarchies (e.g. VisDrone extracted sequences) with composite hashes

    Args:
        path: Path to target file, zip archive, or directory.
        exclude_patterns: Optional file glob patterns to exclude from directory hashing.

    Returns:
        Dictionary containing path, format, file_count, total_size_bytes, sha256, and metadata.
    """
    target = Path(path).resolve()
    if not target.exists():
        raise FileNotFoundError(f"Asset path does not exist: '{target}'")

    if target.is_dir():
        dir_res = calculate_dataset_checksums(target, exclude_patterns=exclude_patterns)
        return {
            "path": str(target),
            "format": "directory",
            "file_count": dir_res["file_count"],
            "total_size_bytes": dir_res["total_size_bytes"],
            "sha256": dir_res["sha256"],
            "is_archive": False,
        }

    # Target is a file
    suffix = target.suffix.lower()
    stat = target.stat()

    if suffix == ".zip":
        is_valid_zip, error, zip_meta = verify_zip_archive_integrity(target)
        return {
            "path": str(target),
            "format": "zip",
            "file_count": zip_meta.get("member_count", 1),
            "total_size_bytes": stat.st_size,
            "sha256": zip_meta.get("sha256", calculate_sha256(target)),
            "is_archive": True,
            "zip_valid": is_valid_zip,
            "zip_error": error,
            "uncompressed_bytes": zip_meta.get("uncompressed_bytes", stat.st_size),
        }

    # Standard single file (.osm.pbf, .jsonl, etc.)
    file_meta = calculate_file_metadata(target)
    fmt = "osm.pbf" if target.name.lower().endswith(".osm.pbf") or suffix == ".pbf" else suffix.lstrip(".")
    return {
        "path": str(target),
        "format": fmt or "file",
        "file_count": 1,
        "total_size_bytes": file_meta["size_bytes"],
        "sha256": file_meta["sha256"],
        "is_archive": False,
    }

