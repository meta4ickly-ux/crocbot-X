# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""ZD-950: stale audit finisher must not overwrite newer latest."""
import threading

import pytest

from app import security_audit as sa


def _result(finished, overall, started=None):
    return {
        "bot_id": sa.BOT_ID,
        "started_at": started or finished,
        "finished_at": finished,
        "overall": overall,
        "counts": {"pass": 1 if overall == "pass" else 0,
                   "fail": 1 if overall == "fail" else 0,
                   "warn": 0, "skip": 0},
        "checks": [{"name": "x", "status": overall, "detail": "fake"}],
    }


@pytest.fixture()
def latest(tmp_path, monkeypatch):
    path = tmp_path / "security-audit-latest.json"
    monkeypatch.setattr(sa, "latest_path", lambda: path)
    monkeypatch.setattr(sa, "append_memory_note", lambda *a, **k: None)
    return path


def test_zd950_stale_pass_does_not_overwrite_newer_fail(latest):
    sa.log_audit(_result("2026-12-22T12:00:00+00:00", "fail"))
    sa.log_audit(_result("2026-12-22T11:00:00+00:00", "pass"))  # stale
    got = sa.load_latest()
    assert got["overall"] == "fail"
    assert got["finished_at"] == "2026-12-22T12:00:00+00:00"


def test_zd950_equal_stamp_and_unparseable_keep_existing(latest):
    sa.log_audit(_result("2026-12-22T12:00:00+00:00", "fail"))
    sa.log_audit(_result("2026-12-22T12:00:00+00:00", "pass"))
    assert sa.load_latest()["overall"] == "fail"
    bad = _result("not-a-time", "pass")
    sa.log_audit(bad)
    assert sa.load_latest()["overall"] == "fail"


def test_zd950_legit_sequential_newer_pass_wins(latest):
    sa.log_audit(_result("2026-12-22T12:00:00+00:00", "fail"))
    sa.log_audit(_result("2026-12-22T13:00:00+00:00", "pass"))
    got = sa.load_latest()
    assert got["overall"] == "pass"
    assert got["finished_at"] == "2026-12-22T13:00:00+00:00"
    assert not list(latest.parent.glob("*.tmp"))  # atomic replace, no litter


def test_zd950_concurrent_writers_latest_is_newest(latest):
    results = [
        _result(f"2026-12-22T12:{i:02d}:00+00:00",
                "fail" if i == 59 else "pass")
        for i in range(60)
    ]
    threads = [threading.Thread(target=sa.log_audit, args=(r,))
               for r in reversed(results)]
    for t in threads:
        t.start()
    for t in threads:
        t.join()
    got = sa.load_latest()
    assert got["finished_at"] == "2026-12-22T12:59:00+00:00"
    assert got["overall"] == "fail"
