"""
Tests for Module 1 Mobile Camera SSL Certificate Generation and Secure Ingestion.

Validates:
  1. Automated X.509 v3 SSL certificate creation with Subject Alternative Names (SAN).
  2. SAN inclusion of local LAN IP (e.g. 172.16.214.161), loopback (127.0.0.1), and DNS localhost.
  3. Certificate validity and expiration checks.
  4. /api/system/ip returns dual-channel endpoints (HTTP port 8001 and HTTPS port 8443).
  5. Mobile capture template (/camera) contains secure context detection, HTTPS switch, and getUserMedia handling.
  6. Ingestion endpoint (/ingest/frame) processes continuous base64 smartphone frames.
  7. Dual-server capability and CORS headers.
"""

from __future__ import annotations

import base64
import datetime
import io
from pathlib import Path
from typing import Dict

import pytest
from fastapi.testclient import TestClient
from PIL import Image

from module1.main import create_app, get_local_ip
from module1.ssl_cert import (
    check_cert_validity,
    ensure_ssl_certificates,
    generate_cert_cryptography,
    get_all_lan_ips,
)


def create_dummy_jpeg_base64(width: int = 320, height: int = 240, color: str = "blue") -> str:
    """Generates a small valid JPEG in base64 format."""
    img = Image.new("RGB", (width, height), color=color)
    buf = io.BytesIO()
    img.save(buf, format="JPEG")
    b64_str = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/jpeg;base64,{b64_str}"


class TestMobileSSLCertificates:
    """Validates X.509 SSL certificate generation and Subject Alternative Name (SAN) extensions."""

    def test_lan_ip_discovery(self):
        ips = get_all_lan_ips()
        assert len(ips) >= 1
        assert "127.0.0.1" in ips
        assert "172.16.214.161" in ips

    def test_generate_and_validate_san_certificate(self, tmp_path: Path):
        cert_file = tmp_path / "test_cert.pem"
        key_file = tmp_path / "test_key.pem"
        target_ip = "172.16.214.161"

        success = generate_cert_cryptography(
            cert_path=cert_file,
            key_path=key_file,
            ip_addresses=[target_ip, "127.0.0.1"],
            dns_names=["localhost", "module1"],
        )
        assert success is True
        assert cert_file.exists()
        assert key_file.exists()

        # Validate SAN
        assert check_cert_validity(cert_file, target_ip) is True
        assert check_cert_validity(cert_file, "127.0.0.1") is True
        assert check_cert_validity(cert_file, "10.99.99.99") is False

    def test_ensure_ssl_certificates_persists(self, tmp_path: Path):
        c_path = tmp_path / "cert.pem"
        k_path = tmp_path / "key.pem"

        c1, k1 = ensure_ssl_certificates(c_path, k_path, target_ip="172.16.214.161")
        assert Path(c1).exists()
        assert Path(k1).exists()

        # Second call should reuse valid cert without re-generating
        mtime_before = Path(c1).stat().st_mtime
        c2, k2 = ensure_ssl_certificates(c_path, k_path, target_ip="172.16.214.161")
        mtime_after = Path(c2).stat().st_mtime
        assert mtime_before == mtime_after


class TestMobileIngestionEndpoints:
    """Validates FastAPI routes, mobile template, CORS, and continuous frame ingestion."""

    @pytest.fixture
    def client(self, tmp_path: Path):
        reg_path = tmp_path / "registry.json"
        met_path = tmp_path / "metrics.json"
        app = create_app(registry_path=reg_path, metrics_path=met_path)
        return TestClient(app)

    def test_system_ip_endpoint_returns_dual_channels(self, client: TestClient):
        resp = client.get("/api/system/ip")
        assert resp.status_code == 200
        data = resp.json()
        assert "local_ip" in data
        assert "http_port" in data
        assert "ssl_port" in data
        assert data["http_port"] == 8001
        assert data["ssl_port"] == 8443
        assert "https://" in data["https_url"]
        assert "http://" in data["http_url"]

    def test_mobile_capture_page_served_with_secure_context_handlers(self, client: TestClient):
        resp = client.get("/camera")
        assert resp.status_code == 200
        assert resp.headers["content-type"].startswith("text/html")
        html = resp.text

        # Verify key elements in template
        assert "isSecureContext" in html
        assert "navigator.mediaDevices" in html
        assert "httpsAlertBox" in html
        assert "btnSwitchToHttps" in html
        assert "START LIVE STREAMING" in html
        assert "SNAP & INGEST FRAME" in html
        assert "Flip Cam" in html

    def test_cors_headers_allowed(self, client: TestClient):
        resp = client.options(
            "/ingest/frame",
            headers={
                "Origin": "https://172.16.214.161:8443",
                "Access-Control-Request-Method": "POST",
            },
        )
        assert resp.status_code == 200
        assert resp.headers.get("access-control-allow-origin") in ["*", "https://172.16.214.161:8443"]

    def test_continuous_smartphone_frame_ingestion_stream(self, client: TestClient):
        source_id = "phone-cam-01"

        # Register source
        client.post(
            "/sources",
            json={
                "source_id": source_id,
                "type": "camera",
                "owner": "mobile-client",
                "permitted_purpose": "smartphone stream test",
                "expected_location": "lab",
                "enabled": True,
                "retention": "test-only",
            },
        )

        # Ingest sequence of 5 frames
        for seq in range(1, 6):
            payload = {
                "source_id": source_id,
                "sequence": seq,
                "captured_at": datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ"),
                "image_base64": create_dummy_jpeg_base64(color="green" if seq % 2 == 0 else "red"),
                "filename": f"{source_id}_{seq}.jpg",
            }
            resp = client.post("/ingest/frame", json=payload)
            assert resp.status_code == 200, f"Frame {seq} failed: {resp.text}"
            data = resp.json()
            assert data["status"] == "accepted"
            assert data["event"]["sequence"] == seq
            assert "checksum" in data["event"]

        # Check latest frame endpoint
        latest_resp = client.get(f"/frame/latest/{source_id}")
        assert latest_resp.status_code == 200
        assert latest_resp.headers["content-type"] == "image/jpeg"
        assert len(latest_resp.content) > 100

        # Check sources stats endpoint
        stats_resp = client.get("/api/sources/stats")
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert source_id in stats
        assert stats[source_id]["is_active"] is True
        assert stats[source_id]["last_sequence"] == 5
        assert stats[source_id]["has_frame"] is True
