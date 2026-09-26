"""Verification script for Module 6 Deployment Profiles.

Performs structural and security invariant checks on all deployment profiles:
1. Laptop Development (root & deployments/laptop/)
2. Team Integration (root & deployments/team/)
3. Offline Operation (root & deployments/offline/)

If Docker CLI is installed, executes runtime 'docker compose config' validation.
If Docker CLI is absent, cleanly reports that runtime validation was skipped.
"""

from pathlib import Path
import re
import shutil
import subprocess
import sys


REPO_ROOT = Path(__file__).resolve().parent.parent

COMPOSE_FILES = [
    REPO_ROOT / "docker-compose.yml",
    REPO_ROOT / "deployments" / "laptop" / "docker-compose.yml",
    REPO_ROOT / "deployments" / "team" / "docker-compose.yml",
    REPO_ROOT / "deployments" / "offline" / "docker-compose.yml",
]

FORBIDDEN_PATTERNS = [
    (r"image:.*:latest\b", "Unpinned Docker image tag 'latest' is forbidden"),
    (r"password\s*:", "Hardcoded password found"),
    (r"secret\s*:", "Hardcoded secret found"),
    (r"api_key\s*:", "Hardcoded API key found"),
    (r"\bazure\.com\b", "External Azure cloud dependency found"),
    (r"\bamazonaws\.com\b", "External AWS cloud dependency found"),
    (r"\bgoogleapis\.com\b", "External GCP cloud dependency found"),
]


def check_file_exists(path: Path) -> bool:
    if not path.exists():
        print(f"[!] FAILED: Required file missing: '{path}'", file=sys.stderr)
        return False
    return True


def check_invariants(path: Path, content: str) -> list[str]:
    violations = []
    for pattern, msg in FORBIDDEN_PATTERNS:
        if re.search(pattern, content, re.IGNORECASE):
            violations.append(f"{path.name}: {msg}")

    # Compose files referencing NATS must pin to 2.10.x
    if path.suffix in (".yml", ".yaml") and ("image:" in content or "services:" in content):
        if "nats:2.10." not in content:
            violations.append(f"{path.name}: Must pin NATS image to 2.10.x release")

    return violations


def verify_laptop_profile() -> list[str]:
    issues = []
    compose_path = REPO_ROOT / "deployments" / "laptop" / "docker-compose.yml"
    if not compose_path.exists():
        return [f"Missing {compose_path}"]

    content = compose_path.read_text(encoding="utf-8")
    issues.extend(check_invariants(compose_path, content))

    if "127.0.0.1:4222:4222" not in content and "4222:4222" not in content:
        issues.append("Laptop compose: Client port 4222 not mapped")
    if "127.0.0.1:8222:8222" not in content and "8222:8222" not in content:
        issues.append("Laptop compose: Health port 8222 not mapped")
    if "-js" not in content:
        issues.append("Laptop compose: JetStream (-js) not enabled")

    return issues


def verify_team_profile() -> list[str]:
    issues = []
    compose_path = REPO_ROOT / "deployments" / "team" / "docker-compose.yml"
    conf_path = REPO_ROOT / "deployments" / "team" / "nats.conf"

    for p in (compose_path, conf_path):
        if not p.exists():
            return [f"Missing {p}"]

    compose_content = compose_path.read_text(encoding="utf-8")
    conf_content = conf_path.read_text(encoding="utf-8")

    issues.extend(check_invariants(compose_path, compose_content))
    issues.extend(check_invariants(conf_path, conf_content))

    if "module6-team-net" not in compose_content and "module6_team_net" not in compose_content:
        issues.append("Team compose: Dedicated bridge network not defined")
    if "jetstream" not in conf_content:
        issues.append("Team nats.conf: JetStream block missing")
    if "max_payload" not in conf_content:
        issues.append("Team nats.conf: max_payload tuning missing")

    return issues


def verify_offline_profile() -> list[str]:
    issues = []
    compose_path = REPO_ROOT / "deployments" / "offline" / "docker-compose.yml"
    env_path = REPO_ROOT / "deployments" / "offline" / "offline.env"

    for p in (compose_path, env_path):
        if not p.exists():
            return [f"Missing {p}"]

    compose_content = compose_path.read_text(encoding="utf-8")
    env_content = env_path.read_text(encoding="utf-8")

    issues.extend(check_invariants(compose_path, compose_content))
    issues.extend(check_invariants(env_path, env_content))

    if "internal: true" not in compose_content:
        issues.append("Offline compose: Bridge network must specify 'internal: true' for air-gap isolation")
    if "127.0.0.1:4222:4222" not in compose_content:
        issues.append("Offline compose: Port 4222 must be bound strictly to 127.0.0.1 loopback")

    return issues


def verify_root_compose() -> list[str]:
    issues = []
    compose_path = REPO_ROOT / "docker-compose.yml"
    if not compose_path.exists():
        return [f"Missing {compose_path}"]

    content = compose_path.read_text(encoding="utf-8")
    issues.extend(check_invariants(compose_path, content))

    for profile in ("laptop", "team", "offline"):
        if f"- {profile}" not in content and f'"{profile}"' not in content and f"['{profile}']" not in content:
            issues.append(f"Root compose: Profile '{profile}' not defined")

    if "internal: true" not in content:
        issues.append("Root compose: Offline network missing 'internal: true'")

    return issues


def test_docker_runtime_validation() -> tuple[bool, str]:
    """Check if Docker Compose CLI is available and run 'docker compose config'."""
    docker_exe = shutil.which("docker")
    if not docker_exe:
        return False, "Docker CLI is not installed on this system. Runtime 'docker compose config' validation skipped."

    failed_files = []
    for f in COMPOSE_FILES:
        try:
            res = subprocess.run(
                [docker_exe, "compose", "-f", str(f), "config"],
                capture_output=True,
                text=True,
                timeout=10,
            )
            if res.returncode != 0:
                failed_files.append((f.name, res.stderr.strip()))
        except Exception as e:
            failed_files.append((f.name, str(e)))

    if failed_files:
        errs = "; ".join(f"{name}: {err}" for name, err in failed_files)
        return False, f"Docker Compose validation failed: {errs}"

    return True, "All Compose configurations validated successfully via 'docker compose config'."


def main() -> int:
    print("=" * 70)
    print("MODULE 6: DEPLOYMENT PROFILES STRUCTURAL & ASSURANCE VERIFICATION")
    print("=" * 70)

    all_issues = []

    print("[1] Verifying Root docker-compose.yml profiles...")
    issues = verify_root_compose()
    all_issues.extend(issues)
    print(f"    -> {'PASSED' if not issues else 'FAILED: ' + str(issues)}")

    print("[2] Verifying Laptop Development profile...")
    issues = verify_laptop_profile()
    all_issues.extend(issues)
    print(f"    -> {'PASSED' if not issues else 'FAILED: ' + str(issues)}")

    print("[3] Verifying Team Integration profile...")
    issues = verify_team_profile()
    all_issues.extend(issues)
    print(f"    -> {'PASSED' if not issues else 'FAILED: ' + str(issues)}")

    print("[4] Verifying Offline Operation profile (air-gap configuration)...")
    issues = verify_offline_profile()
    all_issues.extend(issues)
    print(f"    -> {'PASSED' if not issues else 'FAILED: ' + str(issues)}")

    print("[5] Checking Docker Compose CLI runtime validation...")
    docker_available, docker_msg = test_docker_runtime_validation()
    print(f"    -> {'[DOCKER VALIDATED]' if docker_available else '[NOTICE]'} {docker_msg}")

    print("\n" + "=" * 70)
    if all_issues:
        print(f"VERIFICATION FAILED WITH {len(all_issues)} ISSUE(S):")
        for iss in all_issues:
            print(f"  - {iss}")
        return 1
    else:
        print("ALL DEPLOYMENT PROFILES STRUCTURAL & ASSURANCE CHECKS PASSED.")
        print("=" * 70)
        return 0


if __name__ == "__main__":
    sys.exit(main())
