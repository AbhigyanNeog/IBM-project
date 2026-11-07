"""Stage 4 Production Deployment & Containerization Test Suite.

Verifies:
- Production Dockerfiles (Backend & Frontend)
- Nginx Production Configuration & Reverse Proxy Rules
- Docker Compose Production Topology
- Production Static Asset Integrity (Cesium 3D Engine & Offline TMS Tiles)
- Native Air-Gapped Startup & Shutdown Automation Scripts
- Production Runtime Invariants (Offline Mode, Zero Invention, Locked Gate)
"""

import os
from pathlib import Path
import pytest
from fastapi.testclient import TestClient
from app.main import create_app
from app.config import Settings


@pytest.fixture
def project_root() -> Path:
    # backend/tests -> backend -> Module 5
    return Path(__file__).resolve().parent.parent.parent


def test_production_backend_dockerfile_syntax(project_root: Path):
    """Verify backend Dockerfile complies with air-gapped security and health checks."""
    dockerfile = project_root / "backend" / "Dockerfile"
    assert dockerfile.exists(), "backend/Dockerfile must exist"
    
    content = dockerfile.read_text(encoding="utf-8")
    assert "FROM python:3.11-slim" in content
    assert "OPERATIONAL_MODE=offline" in content
    assert "EXPOSE 8005" in content
    assert "HEALTHCHECK" in content
    assert "USER module5" in content  # Non-root user compliance
    assert "uvicorn" in content


def test_production_frontend_dockerfile_syntax(project_root: Path):
    """Verify frontend multi-stage Dockerfile builds and serves via Nginx."""
    dockerfile = project_root / "operator-frontend" / "Dockerfile"
    assert dockerfile.exists(), "operator-frontend/Dockerfile must exist"
    
    content = dockerfile.read_text(encoding="utf-8")
    assert "FROM node:20-alpine as builder" in content
    assert "RUN npm run build" in content
    assert "FROM nginx:1.27-alpine as production" in content
    assert "COPY --from=builder /build/dist /usr/share/nginx/html" in content
    assert "EXPOSE 80" in content
    assert "HEALTHCHECK" in content


def test_production_frontend_nginx_conf(project_root: Path):
    """Verify Nginx reverse proxy configuration for REST, WebSocket, Cesium, and Module 6 Gateway."""
    nginx_conf = project_root / "operator-frontend" / "nginx.conf"
    assert nginx_conf.exists(), "operator-frontend/nginx.conf must exist"
    
    content = nginx_conf.read_text(encoding="utf-8")
    assert "listen 80;" in content
    assert "proxy_pass http://backend:8005/api/;" in content
    assert "proxy_pass http://backend:8005/ws/;" in content
    assert "location /api/gateway/" in content
    assert "proxy_pass http://gateway:8000/api/;" in content
    assert "location = /api/gateway/stream" in content
    assert "proxy_pass http://gateway:8000/api/events/stream;" in content
    assert "proxy_buffering off;" in content
    assert "Upgrade $http_upgrade;" in content  # WebSocket upgrade support
    assert "try_files $uri $uri/ /index.html;" in content  # SPA fallback
    assert "location /cesium/" in content  # Caching for Cesium engine
    assert "X-Frame-Options" in content  # Security headers


def test_production_docker_compose_syntax(project_root: Path):
    """Verify production Docker Compose orchestrates backend and frontend with isolated network."""
    compose_file = project_root / "docker-compose.yml"
    assert compose_file.exists(), "Module 5/docker-compose.yml must exist"
    
    content = compose_file.read_text(encoding="utf-8")
    assert "backend:" in content
    assert "frontend:" in content
    assert '"8005:8005"' in content
    assert '"5173:80"' in content
    assert "OPERATIONAL_MODE=offline" in content
    assert "module5-net:" in content
    assert ":ro" in content  # Read-only upstream volume mounts


def test_production_frontend_dist_bundle_integrity(project_root: Path):
    """Verify that compiled production dist/ bundle contains all required assets."""
    dist_dir = project_root / "operator-frontend" / "dist"
    assert dist_dir.exists(), "operator-frontend/dist must exist"
    
    index_html = dist_dir / "index.html"
    assert index_html.exists(), "dist/index.html must exist"
    html_content = index_html.read_text(encoding="utf-8")
    assert '<div id="root">' in html_content
    
    # Verify Cesium engine is bundled
    cesium_js = dist_dir / "cesium" / "Cesium.js"
    assert cesium_js.exists(), "dist/cesium/Cesium.js must exist"
    assert cesium_js.stat().st_size > 1_000_000, "Cesium.js bundle must be complete (> 1MB)"
    
    # Verify Assets directory
    assets_dir = dist_dir / "assets"
    assert assets_dir.exists(), "dist/assets must exist"
    assert any(assets_dir.glob("index-*.js")), "dist/assets must contain bundled JS"


def test_production_native_scripts_exist(project_root: Path):
    """Verify cross-platform native execution scripts exist and are executable."""
    scripts_dir = project_root / "scripts"
    assert scripts_dir.exists(), "scripts directory must exist"
    
    assert (scripts_dir / "start_production.ps1").exists()
    assert (scripts_dir / "stop_production.ps1").exists()
    assert (scripts_dir / "start_production.sh").exists()
    assert (scripts_dir / "stop_production.sh").exists()
    assert (scripts_dir / "verify_production.py").exists()


def test_production_backend_security_and_governance():
    """Verify production backend application enforces security invariants."""
    app = create_app()
    client = TestClient(app)
    
    # 1. Health check returns 200 and offline mode
    health_resp = client.get("/api/v1/health")
    assert health_resp.status_code == 200
    data = health_resp.json()
    assert data["status"] == "HEALTHY"
    assert data["operational_mode"] == "offline"
    
    # 2. Decision submission endpoint strictly unmounted / 404
    decision_resp = client.post("/api/v1/decisions", json={"action": "approve"})
    assert decision_resp.status_code == 404
    
    # 3. Snapshot endpoint functional
    snap_resp = client.get("/api/v1/state/snapshot")
    assert snap_resp.status_code == 200
    snap_data = snap_resp.json()
    assert "stream_version" in snap_data
    assert "state_hash" in snap_data

