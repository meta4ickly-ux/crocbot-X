"""Worker healthcheck (L-12): exit 0 only while a worker process runs.

Used as the docker-compose healthcheck for the worker services:
``python -m app.agent.worker_healthcheck``. The worker container's
PID 1 is the worker itself, but a bare "PID 1 alive" check says
nothing about the actual process, so this scans /proc for a live
``app.agent.worker`` command line instead. stdlib only, no pgrep.
"""
from __future__ import annotations

import os
import sys


def main() -> int:
    try:
        pids = [p for p in os.listdir("/proc") if p.isdigit()]
    except OSError:
        return 1
    for pid in pids:
        try:
            with open(f"/proc/{pid}/cmdline", "rb") as fh:
                args = fh.read().decode("utf-8", "ignore").split("\0")
        except OSError:
            continue
        # Exact argv token: a substring match would also match this
        # healthcheck's own "app.agent.worker_healthcheck" invocation.
        if "app.agent.worker" in args:
            return 0
    return 1


if __name__ == "__main__":
    sys.exit(main())
