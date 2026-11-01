"""Pytest configuration and fixtures for NATS integration testing."""

import asyncio
from pathlib import Path
import shutil
import socket
import subprocess
import time
import pytest

from module6.nats_bus import DEFAULT_NATS_URL, DEFAULT_STREAM_NAME, NatsBus


def is_port_open(host: str = "127.0.0.1", port: int = 4222) -> bool:
    """Check if a TCP port is accepting connections."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def find_nats_server_executable() -> Path | None:
    """Locate nats-server binary in venv or PATH."""
    venv_exe = Path(__file__).resolve().parent.parent / ".venv" / "Scripts" / "nats-server.exe"
    if venv_exe.exists():
        return venv_exe
    which_path = shutil.which("nats-server")
    if which_path:
        return Path(which_path)
    return None


@pytest.fixture(scope="session")
def nats_server_process(tmp_path_factory):
    """Ensure a local NATS JetStream server is running for integration tests."""
    if is_port_open("127.0.0.1", 4222):
        # Server is already running (e.g. via Docker Compose or background daemon)
        yield "nats://127.0.0.1:4222"
        return

    exe_path = find_nats_server_executable()
    if exe_path is None:
        pytest.skip("Neither Docker nor local nats-server binary found. Skipping NATS integration tests.")

    # Start local nats-server with JetStream in a clean temp directory
    js_dir = tmp_path_factory.mktemp("nats_js_store")
    proc = subprocess.Popen(
        [
            str(exe_path),
            "-js",
            "-sd",
            str(js_dir),
            "-p",
            "4222",
            "-m",
            "8222",
        ],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    # Wait for server port to open
    started = False
    for _ in range(50):
        if is_port_open("127.0.0.1", 4222):
            started = True
            break
        time.sleep(0.1)

    if not started:
        proc.kill()
        pytest.fail("Failed to start local nats-server for integration tests.")

    yield "nats://127.0.0.1:4222"

    # Teardown
    proc.terminate()
    try:
        proc.wait(timeout=3)
    except subprocess.TimeoutExpired:
        proc.kill()


@pytest.fixture
async def nats_bus(nats_server_process):
    """Provide a connected NatsBus instance with the HEV_EVENTS stream ensured."""
    bus = NatsBus(servers=nats_server_process)
    await bus.connect()
    try:
        await bus.ensure_stream(DEFAULT_STREAM_NAME, storage="memory")
    except Exception:
        await bus.ensure_stream(DEFAULT_STREAM_NAME, storage="file")
    yield bus
    await bus.close()
