import re

from module1.checksum import compute_bytes_checksum, compute_checksum


def test_checksum_for_known_content(tmp_path):
    file_path = tmp_path / "sample.txt"
    file_path.write_text("hello world", encoding="utf-8")

    digest = compute_checksum(file_path)

    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)


def test_compute_bytes_checksum_format():
    digest = compute_bytes_checksum(b"test-data")
    assert re.fullmatch(r"sha256:[0-9a-f]{64}", digest)
