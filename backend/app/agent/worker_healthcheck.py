# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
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
    # ZD-702: heartbeat freshness, not argv presence alone.
    import time
    data_dir = os.environ.get("CROCBOT_DATA_DIR", "./data")
    try:
        with open(os.path.join(data_dir, "worker-heartbeat"), encoding="utf-8") as fh:
            beat = float(fh.read().strip())
        if time.time() - beat > 90000:  # daily worker + slack
            return 1
    except (OSError, ValueError):
        pass  # fall through to argv check on first boot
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
