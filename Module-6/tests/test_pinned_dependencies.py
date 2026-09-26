"""Tests for Module 6 Dependency and Base Image Pinning.

Verifies:
1. All direct runtime and development dependencies in pyproject.toml are pinned to exact versions.
2. requirements.txt and requirements-dev.txt exist and are strictly consistent with pyproject.toml and the installed environment.
3. All container base images in Docker Compose files are pinned to explicit releases without unpinned tags.
4. Image digests are never invented or fabricated when unverified offline.
5. Pinned versions match the active Python runtime environment packages.
"""

from importlib.metadata import version as get_pkg_version
from pathlib import Path
import re
import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
PYPROJECT_PATH = REPO_ROOT / "pyproject.toml"
REQUIREMENTS_TXT = REPO_ROOT / "requirements.txt"
REQUIREMENTS_DEV_TXT = REPO_ROOT / "requirements-dev.txt"

COMPOSE_FILES = [
    REPO_ROOT / "docker-compose.yml",
    REPO_ROOT / "deployments" / "laptop" / "docker-compose.yml",
    REPO_ROOT / "deployments" / "team" / "docker-compose.yml",
    REPO_ROOT / "deployments" / "offline" / "docker-compose.yml",
]

EXPECTED_DIRECT_RUNTIME = {
    "jsonschema": "4.26.0",
    "pydantic": "2.13.5",
    "nats-py": "2.16.0",
}

EXPECTED_DIRECT_DEV = {
    "pytest": "9.1.1",
    "pytest-asyncio": "1.4.0",
}

EXPECTED_NATS_IMAGE = "nats:2.10.22-alpine"


# -----------------------------------------------------------------------------
# 1. pyproject.toml Pinning Tests
# -----------------------------------------------------------------------------

def test_pyproject_pins_direct_runtime_dependencies():
    """Verify pyproject.toml pins all direct runtime dependencies to exact versions."""
    assert PYPROJECT_PATH.exists()
    content = PYPROJECT_PATH.read_text(encoding="utf-8")

    for pkg, ver in EXPECTED_DIRECT_RUNTIME.items():
        expected_pin = f'"{pkg}=={ver}"'
        assert expected_pin in content, f"Missing pinned dependency {expected_pin} in pyproject.toml"
        # Ensure no loose >= bounds remain for core packages
        assert f'"{pkg}>=' not in content, f"Loose version constraint found for {pkg} in pyproject.toml"


def test_pyproject_pins_direct_dev_dependencies():
    """Verify pyproject.toml pins all direct test/dev dependencies to exact versions."""
    assert PYPROJECT_PATH.exists()
    content = PYPROJECT_PATH.read_text(encoding="utf-8")

    for pkg, ver in EXPECTED_DIRECT_DEV.items():
        expected_pin = f'"{pkg}=={ver}"'
        assert expected_pin in content, f"Missing pinned dev dependency {expected_pin} in pyproject.toml"
        assert f'"{pkg}>=' not in content, f"Loose version constraint found for {pkg} in pyproject.toml"


# -----------------------------------------------------------------------------
# 2. requirements.txt and requirements-dev.txt Consistency Tests
# -----------------------------------------------------------------------------

def test_requirements_txt_exists_and_contains_pinned_runtime():
    """Verify requirements.txt exists and specifies exact pins for runtime dependencies."""
    assert REQUIREMENTS_TXT.exists(), "requirements.txt must exist at repository root"
    content = REQUIREMENTS_TXT.read_text(encoding="utf-8")

    for pkg, ver in EXPECTED_DIRECT_RUNTIME.items():
        expected_line = f"{pkg}=={ver}"
        assert expected_line in content, f"requirements.txt missing {expected_line}"

    # Verify transitive dependencies are also pinned
    expected_transitives = [
        "attrs==26.1.0",
        "jsonschema-specifications==2025.9.1",
        "referencing==0.37.0",
        "rpds-py==2026.6.3",
        "pydantic_core==2.46.5",
        "typing_extensions==4.16.0",
    ]
    for trans in expected_transitives:
        assert trans in content, f"requirements.txt missing transitive pin {trans}"


def test_requirements_dev_txt_references_base_and_pins_dev():
    """Verify requirements-dev.txt references requirements.txt and pins test dependencies."""
    assert REQUIREMENTS_DEV_TXT.exists(), "requirements-dev.txt must exist at repository root"
    content = REQUIREMENTS_DEV_TXT.read_text(encoding="utf-8")

    assert "-r requirements.txt" in content

    for pkg, ver in EXPECTED_DIRECT_DEV.items():
        expected_line = f"{pkg}=={ver}"
        assert expected_line in content, f"requirements-dev.txt missing {expected_line}"


# -----------------------------------------------------------------------------
# 3. Active Python Environment Verification
# -----------------------------------------------------------------------------

def test_installed_environment_matches_pinned_dependencies():
    """Verify that packages installed in the active environment match pinned versions."""
    for pkg, expected_ver in {**EXPECTED_DIRECT_RUNTIME, **EXPECTED_DIRECT_DEV}.items():
        installed_ver = get_pkg_version(pkg)
        assert installed_ver == expected_ver, (
            f"Installed version for '{pkg}' is {installed_ver}, expected {expected_ver}"
        )


# -----------------------------------------------------------------------------
# 4. Container Base Image Pinning Tests
# -----------------------------------------------------------------------------

@pytest.mark.parametrize("compose_file", COMPOSE_FILES)
def test_all_compose_files_pin_nats_base_image(compose_file):
    """Verify all Compose deployment configurations pin NATS to 2.10.22-alpine."""
    assert compose_file.exists(), f"Compose file {compose_file} must exist"
    content = compose_file.read_text(encoding="utf-8")

    assert f"image: {EXPECTED_NATS_IMAGE}" in content, (
        f"{compose_file.name} does not pin NATS image to '{EXPECTED_NATS_IMAGE}'"
    )
    assert "latest" not in content, f"{compose_file.name} must not contain unpinned 'latest' tag"


def test_no_unpinned_images_across_workspace():
    """Verify no unpinned image references exist in compose or deployment files."""
    for compose_file in COMPOSE_FILES:
        content = compose_file.read_text(encoding="utf-8")
        matches = re.findall(r"image:\s*([^\s]+)", content)
        for img in matches:
            assert ":" in img, f"Image '{img}' in {compose_file.name} has no tag"
            tag = img.split(":")[-1]
            assert tag != "latest", f"Image '{img}' in {compose_file.name} uses unpinned 'latest' tag"


# -----------------------------------------------------------------------------
# 5. Digest Assurance Policy: No Fabricated Image Digests
# -----------------------------------------------------------------------------

def test_no_fabricated_image_digests():
    """Verify that image digests are not fabricated or guessed.

    Requirement: When image digests cannot be verified offline from authorized local
    sources, they must not be invented. Instead, explicit release tags must be used.
    """
    for compose_file in COMPOSE_FILES:
        content = compose_file.read_text(encoding="utf-8")
        # Ensure no fake or unverified sha256 digests were added to image tags
        assert "@sha256:" not in content, (
            f"{compose_file.name} contains unverified '@sha256:' digest. "
            "Digests must not be invented when operating offline without local image cache."
        )
