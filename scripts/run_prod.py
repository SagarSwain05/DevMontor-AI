"""Validated production entry point for container and VM deployments."""
from __future__ import annotations

import os
import signal
import subprocess
import sys

from dotenv import load_dotenv


def main() -> int:
    load_dotenv(override=False)
    os.environ["DEVMENTOR_PUBLIC_DEPLOYMENT"] = "true"
    os.environ["REFLEX_ENV"] = "prod"
    required = ("REFLEX_SECRET_KEY", "REFLEX_DEPLOY_URL", "REFLEX_API_URL",
                "REFLEX_CORS_ALLOWED_ORIGINS")
    missing = [name for name in required if not os.environ.get(name, "").strip()]
    if missing:
        print("Production configuration is incomplete: " + ", ".join(missing), file=sys.stderr)
        return 2
    if len(os.environ["REFLEX_SECRET_KEY"].encode()) < 32:
        print("REFLEX_SECRET_KEY must contain at least 32 bytes.", file=sys.stderr)
        return 2
    if not os.environ["REFLEX_DEPLOY_URL"].startswith("https://") or not os.environ["REFLEX_API_URL"].startswith("https://"):
        print("Production frontend and backend URLs must use HTTPS.", file=sys.stderr)
        return 2
    # This repository's reviewed initial migration is additive (tables/indexes);
    # migrate is a no-op on a current DB and initializes a new persistent volume.
    migration = subprocess.run([sys.executable, "-m", "reflex", "db", "migrate"], check=False)
    if migration.returncode:
        print("Database migration failed; refusing to start the production app.", file=sys.stderr)
        return migration.returncode
    command = [sys.executable, "-m", "reflex", "run", "--env", "prod",
               "--single-port", "--backend-host", "0.0.0.0"]
    process = subprocess.Popen(command, start_new_session=True)
    def forward_signal(signum, _frame):
        if process.poll() is None:
            try:
                os.killpg(process.pid, signum)
            except ProcessLookupError:
                pass
    previous_handlers = {}
    for signal_number in (signal.SIGTERM, signal.SIGINT):
        previous_handlers[signal_number] = signal.signal(signal_number, forward_signal)
    try:
        return process.wait()
    except KeyboardInterrupt:
        forward_signal(signal.SIGINT, None)
        try:
            process.wait(timeout=20)
        except subprocess.TimeoutExpired:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
        return 130
    finally:
        for signal_number, previous in previous_handlers.items():
            signal.signal(signal_number, previous)


if __name__ == "__main__":
    raise SystemExit(main())
