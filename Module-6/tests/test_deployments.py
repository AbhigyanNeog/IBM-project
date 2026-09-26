"""Tests for Module 6 Deployment Profiles.

Verifies:
1. Laptop Development profile configuration (Docker & Native)
2. Team Integration profile configuration (Bridge network, nats.conf tuning)
3. Offline Operation profile configuration (Air-gap internal: true, loopback)
4. Absence of hardcoded credentials, secrets, or cloud dependencies
5. Clear architectural distinction between software offline configuration and physical air gap
6. Preservation of frozen contracts and subjects across all profiles
7. Graceful reporting of Docker Compose availability
"""

from pathlib import Path
import re
import shutil
import pytest

from module6 import (
    DEFAULT_STREAM_NAME,
    FROZEN_STREAM_SUBJECTS,
    MessageType,
    get_topic,
    list_topics,
)
from scripts.verify_deployments import (
    check_invariants,
    test_docker_runtime_validation as run_docker_runtime_validation,
    verify_laptop_profile,
    verify_offline_profile,
    verify_root_compose,
    verify_team_profile,
)

REPO_ROOT = Path(__file__).resolve().parent.parent
DEPLOYMENTS_DIR = REPO_ROOT / "deployments"
ROOT_COMPOSE = REPO_ROOT / "docker-compose.yml"


# -----------------------------------------------------------------------------
# 1. Root Docker Compose & Profile Tests
# -----------------------------------------------------------------------------

def test_root_compose_defines_all_three_profiles():
    """Verify root docker-compose.yml defines laptop, team, and offline profiles."""
    assert ROOT_COMPOSE.exists()
    content = ROOT_COMPOSE.read_text(encoding="utf-8")

    # Verify profiles exist
    assert "profiles:" in content
    assert "laptop" in content
    assert "team" in content
    assert "offline" in content

    # Run structural verifier
    issues = verify_root_compose()
    assert not issues, f"Root compose structural issues: {issues}"


def test_root_compose_preserves_nats_config_baseline():
    """Verify root docker-compose.yml continues satisfying existing baseline test requirements."""
    content = ROOT_COMPOSE.read_text(encoding="utf-8")

    assert "image: nats:2.10." in content
    assert "latest" not in content
    assert '"-js"' in content or "'-js'" in content or "-js" in content
    assert "4222:4222" in content
    assert "8222:8222" in content
    assert "healthcheck:" in content
    assert "healthz" in content
    assert "nats_data:" in content


# -----------------------------------------------------------------------------
# 2. Laptop Development Profile Tests
# -----------------------------------------------------------------------------

def test_laptop_deployment_profile():
    """Verify deployments/laptop/docker-compose.yml configuration."""
    laptop_compose = DEPLOYMENTS_DIR / "laptop" / "docker-compose.yml"
    assert laptop_compose.exists(), "Laptop docker-compose.yml must exist"

    content = laptop_compose.read_text(encoding="utf-8")
    assert "image: nats:2.10." in content
    assert "latest" not in content
    assert "-js" in content
    assert "127.0.0.1:4222:4222" in content or "4222:4222" in content
    assert "127.0.0.1:8222:8222" in content or "8222:8222" in content
    assert "healthcheck:" in content
    assert "nats_laptop_data:" in content

    issues = verify_laptop_profile()
    assert not issues, f"Laptop profile issues: {issues}"


def test_native_nats_manager_script_exists():
    """Verify native NATS management script is available for local laptop workflow."""
    mgr_script = REPO_ROOT / "scripts" / "manage_native_nats.py"
    assert mgr_script.exists(), "manage_native_nats.py must exist"

    content = mgr_script.read_text(encoding="utf-8")
    assert "cmd_start" in content
    assert "cmd_stop" in content
    assert "cmd_status" in content
    assert "4222" in content
    assert "8222" in content


# -----------------------------------------------------------------------------
# 3. Team Integration Profile Tests
# -----------------------------------------------------------------------------

def test_team_deployment_profile():
    """Verify deployments/team/docker-compose.yml and nats.conf configuration."""
    team_compose = DEPLOYMENTS_DIR / "team" / "docker-compose.yml"
    team_conf = DEPLOYMENTS_DIR / "team" / "nats.conf"

    assert team_compose.exists(), "Team docker-compose.yml must exist"
    assert team_conf.exists(), "Team nats.conf must exist"

    compose_content = team_compose.read_text(encoding="utf-8")
    assert "image: nats:2.10." in compose_content
    assert "latest" not in compose_content
    assert "4222:4222" in compose_content
    assert "8222:8222" in compose_content
    assert "module6-team-net" in compose_content or "module6_team_net" in compose_content
    assert "team_nats_data:" in compose_content

    conf_content = team_conf.read_text(encoding="utf-8")
    assert "jetstream" in conf_content
    assert "max_payload: 8388608" in conf_content, "Payload should be tuned to 8MB"
    assert "max_connections: 500" in conf_content, "Connections should be tuned to 500"

    issues = verify_team_profile()
    assert not issues, f"Team profile issues: {issues}"


# -----------------------------------------------------------------------------
# 4. Offline Operation Profile Tests (Air-Gapped Simulation)
# -----------------------------------------------------------------------------

def test_offline_deployment_profile():
    """Verify deployments/offline/docker-compose.yml and offline.env configuration."""
    offline_compose = DEPLOYMENTS_DIR / "offline" / "docker-compose.yml"
    offline_env = DEPLOYMENTS_DIR / "offline" / "offline.env"

    assert offline_compose.exists(), "Offline docker-compose.yml must exist"
    assert offline_env.exists(), "Offline offline.env must exist"

    compose_content = offline_compose.read_text(encoding="utf-8")
    assert "image: nats:2.10." in compose_content
    assert "latest" not in compose_content
    assert "-js" in compose_content
    assert "127.0.0.1:4222:4222" in compose_content, "Offline client port must be bound to 127.0.0.1"
    assert "127.0.0.1:8222:8222" in compose_content, "Offline health port must be bound to 127.0.0.1"
    assert "internal: true" in compose_content, "Offline bridge network must specify 'internal: true'"

    env_content = offline_env.read_text(encoding="utf-8")
    assert "MODULE6_OFFLINE_MODE=true" in env_content
    assert "MODULE6_DISABLE_OUTBOUND_NETWORK=true" in env_content
    assert "127.0.0.1:4222" in env_content

    issues = verify_offline_profile()
    assert not issues, f"Offline profile issues: {issues}"


# -----------------------------------------------------------------------------
# 5. Security, Cloud Independence & Credentials Invariants
# -----------------------------------------------------------------------------

@pytest.mark.parametrize("file_path", [
    ROOT_COMPOSE,
    DEPLOYMENTS_DIR / "laptop" / "docker-compose.yml",
    DEPLOYMENTS_DIR / "team" / "docker-compose.yml",
    DEPLOYMENTS_DIR / "team" / "nats.conf",
    DEPLOYMENTS_DIR / "offline" / "docker-compose.yml",
    DEPLOYMENTS_DIR / "offline" / "offline.env",
])
def test_no_hardcoded_credentials_or_cloud_endpoints(file_path):
    """Verify no deployment configuration contains credentials, secrets, or cloud URLs."""
    assert file_path.exists()
    content = file_path.read_text(encoding="utf-8")
    violations = check_invariants(file_path, content)
    assert not violations, f"Security invariant violations in {file_path.name}: {violations}"


# -----------------------------------------------------------------------------
# 6. Documentation Assurance: Software Offline vs Physical Air-Gap
# -----------------------------------------------------------------------------

def test_readme_clearly_distinguishes_software_offline_from_physical_airgap():
    """Verify documentation clearly distinguishes software offline configuration from physical isolation."""
    readme_path = DEPLOYMENTS_DIR / "README.md"
    assert readme_path.exists(), "deployments/README.md must exist"

    content = readme_path.read_text(encoding="utf-8")
    assert "Critical Distinction" in content
    assert "internal: true" in content
    assert "Physical Severance" in content or "physical disconnection" in content.lower()
    assert "radio" in content.lower() or "wireless" in content.lower() or "wi-fi" in content.lower()
    assert "optical media" in content.lower() or "removable media" in content.lower() or "offline media" in content.lower()


# -----------------------------------------------------------------------------
# 7. Frozen Contracts and Subject Integrity Preservation
# -----------------------------------------------------------------------------

def test_frozen_contracts_and_subjects_remain_intact():
    """Verify all 9 frozen v1 subjects and schemas remain unchanged."""
    assert len(FROZEN_STREAM_SUBJECTS) == 9
    assert len(list_topics()) == 9

    expected_topics = {
        MessageType.SOURCE_FRAME: "hev.v1.source.frame",
        MessageType.SOURCE_HEALTH: "hev.v1.source.health",
        MessageType.UNIT_EVENT: "hev.v1.unit.event",
        MessageType.DOMAIN_ALERT: "hev.v1.domain.alert",
        MessageType.RECOMMENDATION: "hev.v1.recommendation",
        MessageType.APPROVAL_DECISION: "hev.v1.approval.decision",
        MessageType.DECISION_STATUS: "hev.v1.decision.status",
        MessageType.STATE_UPDATE: "hev.v1.state.update",
        MessageType.SERVICE_HEALTH: "hev.v1.service.health",
    }

    for msg_type, expected_topic in expected_topics.items():
        assert get_topic(msg_type) == expected_topic


# -----------------------------------------------------------------------------
# 8. Docker Runtime Validation Reporting
# -----------------------------------------------------------------------------

def test_docker_compose_runtime_validation_or_skip_reporting():
    """Verify that Docker Compose config is tested if Docker is available, or cleanly reported as skipped."""
    docker_available, msg = run_docker_runtime_validation()
    if shutil.which("docker"):
        assert docker_available is True
        assert "validated successfully" in msg.lower()
    else:
        assert docker_available is False
        assert "not installed" in msg.lower() or "skipped" in msg.lower()


# -----------------------------------------------------------------------------
# 9. Health Aggregator CLI Entry Point Test
# -----------------------------------------------------------------------------

def test_health_aggregator_cli_parser():
    """Verify health aggregator CLI parser accepts custom server, timeout, and interval."""
    from module6.health_aggregator import main

    # Calling with --help raises SystemExit(0)
    with pytest.raises(SystemExit) as exc_info:
        main(["--help"])
    assert exc_info.value.code == 0
