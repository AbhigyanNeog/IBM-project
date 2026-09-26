"""Cross-platform CLI helper for managing a local native NATS JetStream server.

Supports Laptop Development profile without requiring Docker or cloud platforms.
"""

import argparse
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
from urllib.request import urlopen


REPO_ROOT = Path(__file__).resolve().parent.parent
PID_FILE = REPO_ROOT / ".nats_server.pid"
DEFAULT_STORE_DIR = REPO_ROOT / ".nats_data_native"


def find_nats_server() -> Path | None:
    """Find nats-server binary in local .venv or system PATH."""
    venv_exe_win = REPO_ROOT / ".venv" / "Scripts" / "nats-server.exe"
    if venv_exe_win.exists():
        return venv_exe_win
    venv_exe_unix = REPO_ROOT / ".venv" / "bin" / "nats-server"
    if venv_exe_unix.exists():
        return venv_exe_unix
    which = shutil.which("nats-server")
    if which:
        return Path(which)
    return None


def is_port_open(host: str = "127.0.0.1", port: int = 4222) -> bool:
    """Check whether a TCP port is open."""
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def check_healthz(host: str = "127.0.0.1", port: int = 8222) -> bool:
    """Check whether NATS HTTP healthz endpoint returns 200 OK."""
    try:
        url = f"http://{host}:{port}/healthz"
        with urlopen(url, timeout=1.0) as resp:
            return resp.status == 200
    except Exception:
        return False


def get_running_pid() -> int | None:
    """Retrieve PID from PID file if valid."""
    if not PID_FILE.exists():
        return None
    try:
        pid = int(PID_FILE.read_text(encoding="utf-8").strip())
        return pid
    except Exception:
        return None


def cmd_status() -> int:
    """Report status of local native NATS server."""
    port_open = is_port_open()
    healthy = check_healthz()
    pid = get_running_pid()

    print("=" * 60)
    print("MODULE 6: NATIVE NATS JETSTREAM SERVER STATUS")
    print("=" * 60)
    print(f"Client Port 4222      : {'[OPEN]' if port_open else '[CLOSED]'}")
    print(f"Health Endpoint 8222  : {'[OK]' if healthy else '[OFFLINE]'}")
    if pid:
        print(f"Recorded Process PID  : {pid}")

    if port_open and healthy:
        print("\nStatus: NATS JetStream server is RUNNING and HEALTHY.")
        print("Connection URL: nats://127.0.0.1:4222")
        print("Monitoring URL: http://127.0.0.1:8222/healthz")
        return 0
    elif port_open and not healthy:
        print("\nStatus: Port 4222 is occupied, but health endpoint is not responding.")
        return 1
    else:
        print("\nStatus: Native NATS server is STOPPED.")
        return 0


def cmd_start() -> int:
    """Start local native NATS JetStream server in the background."""
    if is_port_open():
        print("[!] NATS server is already running on port 4222.")
        cmd_status()
        return 0

    exe = find_nats_server()
    if exe is None:
        print("[!] Error: 'nats-server' executable not found in .venv or PATH.", file=sys.stderr)
        return 1

    DEFAULT_STORE_DIR.mkdir(parents=True, exist_ok=True)
    cmd = [
        str(exe),
        "-js",
        "-sd",
        str(DEFAULT_STORE_DIR),
        "-p",
        "4222",
        "-m",
        "8222",
    ]

    print(f"[*] Starting native NATS server ({exe.name}) with JetStream...")
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
    )

    PID_FILE.write_text(str(proc.pid), encoding="utf-8")

    # Wait for server to bind port
    started = False
    for _ in range(50):
        if is_port_open():
            started = True
            break
        time.sleep(0.1)

    if started:
        print(f"[+] Native NATS server started successfully (PID: {proc.pid}).")
        print("    Client URL    : nats://127.0.0.1:4222")
        print("    Monitoring URL: http://127.0.0.1:8222/healthz")
        return 0
    else:
        print("[!] Failed to start native NATS server within 5 seconds.", file=sys.stderr)
        try:
            proc.kill()
        except Exception:
            pass
        if PID_FILE.exists():
            PID_FILE.unlink(missing_ok=True)
        return 1


def cmd_stop() -> int:
    """Stop the running native NATS server."""
    pid = get_running_pid()
    stopped = False

    if pid:
        try:
            import os
            import signal

            os.kill(pid, signal.SIGTERM)
            print(f"[*] Terminated NATS process PID {pid}.")
            stopped = True
        except ProcessLookupError:
            print(f"[*] Process PID {pid} was not running.")
        except Exception as e:
            print(f"[!] Warning terminating PID {pid}: {e}")

    PID_FILE.unlink(missing_ok=True)

    # Verify port release
    for _ in range(30):
        if not is_port_open():
            stopped = True
            break
        time.sleep(0.1)

    if not is_port_open():
        print("[+] Native NATS server stopped cleanly.")
        return 0
    else:
        print("[!] Warning: Port 4222 is still occupied (server may have been started externally).")
        return 1


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="manage_native_nats",
        description="Cross-platform manager for local native NATS JetStream server.",
    )
    parser.add_argument(
        "action",
        choices=["start", "stop", "status"],
        help="Action to perform",
    )
    args = parser.parse_args(argv)

    if args.action == "start":
        return cmd_start()
    elif args.action == "stop":
        return cmd_stop()
    elif args.action == "status":
        return cmd_status()
    return 0


if __name__ == "__main__":
    sys.exit(main())
