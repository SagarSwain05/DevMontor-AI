"""Start one Reflex development server for this workspace at a time."""
from __future__ import annotations

import fcntl
import hashlib
import os
from pathlib import Path
import socket
import subprocess
import sys
import tempfile


def _option_port(args: list[str], option: str, default: int) -> int:
    for index, value in enumerate(args):
        if value == option and index + 1 < len(args):
            return int(args[index + 1])
        if value.startswith(option + "="):
            return int(value.split("=", 1)[1])
    return default


def _is_listening(port: int) -> bool:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.settimeout(0.15)
        return sock.connect_ex(("127.0.0.1", port)) == 0


def main(args: list[str] | None = None) -> int:
    args = list(sys.argv[1:] if args is None else args)
    project = Path(__file__).resolve().parents[1]
    project_id = hashlib.sha256(str(project).encode()).hexdigest()[:16]
    lock_path = Path(tempfile.gettempdir()) / f"devmentor-reflex-{project_id}.lock"
    lock_path.touch(mode=0o600, exist_ok=True)

    with lock_path.open("r+") as lock:
        try:
            fcntl.flock(lock.fileno(), fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            print("DevMentor-AI is already running from this workspace; use that instance.", file=sys.stderr)
            return 2

        frontend_port = _option_port(args, "--frontend-port", int(os.getenv("REFLEX_FRONTEND_PORT", "3000")))
        backend_port = _option_port(args, "--backend-port", int(os.getenv("REFLEX_BACKEND_PORT", "8000")))
        if "--backend-only" in args:
            ports = {backend_port}
        elif "--frontend-only" in args:
            ports = {frontend_port}
        elif "--single-port" in args:
            ports = {frontend_port}
        else:
            ports = {frontend_port, backend_port}
        occupied = sorted(port for port in ports if _is_listening(port))
        if occupied:
            joined = ", ".join(map(str, occupied))
            print(
                f"Refusing to start a second Reflex instance; port(s) {joined} are already in use. "
                "Stop the existing DevMentor-AI process first. This workspace shares .web and .states.",
                file=sys.stderr,
            )
            return 2

        os.chdir(project)
        try:
            return subprocess.call([sys.executable, "-m", "reflex", "run", *args])
        except KeyboardInterrupt:
            return 130


if __name__ == "__main__":
    raise SystemExit(main())
