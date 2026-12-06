"""Security Auditor: hourly, read-only checks, log-only, never fixes."""
import asyncio
import json
import os
import tempfile
from pathlib import Path

from fastapi.testclient import TestClient

from app.db import Alert, SessionLocal, init_db, seed_bots
from app.main import app
from app.memory import read_memory
from app.security_audit import (
    BOT_ID,
    AuditDeps,
    load_latest,
    log_audit,
    run_audit,
)


def _client():
    init_db()
    db = SessionLocal()
    try:
        seed_bots(db)
    finally:
        db.close()
    return TestClient(app)


def _deps(**overrides):
    """Stub deps: everything passes, nothing touches the network."""
    log = tempfile.NamedTemporaryFile("w", delete=False, suffix=".log")
    log.write("127.0.0.1 - - [16/Nov/2026] \"GET /health\" 401 0\n" * 3)
    log.close()
    env = tempfile.NamedTemporaryFile("w", delete=False, suffix=".env")
    env.write("CROCBOT_USER=crocbot\n")
    env.close()
    os.chmod(env.name, 0o600)

    def http_get(url, auth=None, timeout=5.0):
        if url.startswith("http://2.24.91.164"):
            return 401 if auth is None else 200  # public gate refuses unauthenticated
        return 200  # local API /health

    kwargs = {
        "public_base_url": "http://2.24.91.164",
        "api_base_url": "http://127.0.0.1:8000",
        "auth_user": "crocbot",
        "auth_password": "test-password-never-logged",
        "http_get": http_get,
        "redis_ping": lambda: None,  # not configured locally
        "listening_ports": lambda: [22, 80, 443],
        "caddy_log_path": Path(log.name),
        "env_path": Path(env.name),
    }
    kwargs.update(overrides)
    return AuditDeps(**kwargs)


def _db():
    init_db()
    db = SessionLocal()
    seed_bots(db)
    # Give the Time Auditor a completed run, so the worker check can
    # pass in the all-pass scenario (a fresh DB has no runs -> warn).
    from app.db import Run

    db.add(Run(bot_id="time-auditor", status="completed"))
    db.commit()
    return db


def _check(result, name):
    return next(c for c in result["checks"] if c["name"] == name)


def test_roster_includes_security_auditor_hourly():
    with _client() as client:
        bots = {b["id"]: b for b in client.get("/api/v1/bots").json()}
        assert BOT_ID in bots
        sec = bots[BOT_ID]
        assert sec["schedule_mode"] == "hourly_background+on_demand"
        assert sec["schedule_cron"] == "0 * * * *"
        assert sec["asks_permission"] is False
        assert sec["interrupts_user"] is False
        assert sec["messages_others"] is False
        assert "never fix" in sec["description"].lower() or "log-only" in sec["description"]


def test_all_pass_audit_with_stub_deps():
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps())
    finally:
        db.close()
    assert result["overall"] == "pass"
    assert result["bot_id"] == BOT_ID
    assert len(result["checks"]) == 10
    assert _check(result, "caddy_up")["status"] == "pass"
    assert _check(result, "caddy_auth")["status"] == "pass"
    assert _check(result, "api_health")["status"] == "pass"
    assert _check(result, "database")["status"] == "pass"
    assert _check(result, "redis")["status"] == "skip"
    assert _check(result, "disk")["status"] == "pass"
    assert _check(result, "open_ports")["status"] == "pass"
    assert _check(result, "failed_auth_attempts")["status"] == "pass"
    assert _check(result, "env_permissions")["status"] == "pass"
    assert result["counts"]["pass"] + result["counts"]["skip"] == 10


def test_public_health_without_auth_is_a_fail():
    def http_get(url, auth=None, timeout=5.0):
        return 200  # Caddy is not in front — public API

    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(http_get=http_get))
    finally:
        db.close()
    assert result["overall"] == "fail"
    assert _check(result, "caddy_up")["status"] == "fail"
    assert "without auth" in _check(result, "caddy_up")["detail"]


def test_caddy_unreachable_is_a_fail():
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(http_get=lambda *a, **k: None))
    finally:
        db.close()
    assert result["overall"] == "fail"
    assert _check(result, "caddy_up")["status"] == "fail"
    assert _check(result, "api_health")["status"] == "fail"


def test_no_public_url_skips_caddy_checks_honestly():
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(public_base_url=None))
    finally:
        db.close()
    assert _check(result, "caddy_up")["status"] == "skip"
    assert _check(result, "caddy_auth")["status"] == "skip"
    assert _check(result, "caddy_auth")["status"] != "pass"


def test_no_auth_password_skips_authenticated_check():
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(auth_password=""))
    finally:
        db.close()
    assert _check(result, "caddy_up")["status"] == "pass"
    assert _check(result, "caddy_auth")["status"] == "skip"


def test_rejected_credentials_are_a_fail():
    def http_get(url, auth=None, timeout=5.0):
        return 401 if auth else 401

    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(http_get=http_get))
    finally:
        db.close()
    # Unauthenticated 401 is correct; authenticated 401 means bad creds.
    assert _check(result, "caddy_auth")["status"] == "fail"


def test_extra_listening_port_is_a_fail():
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(listening_ports=lambda: [22, 80, 443, 8080]))
    finally:
        db.close()
    assert result["overall"] == "fail"
    check = _check(result, "open_ports")
    assert check["status"] == "fail"
    assert "8080" in check["detail"]


def test_loose_env_permissions_are_a_fail():
    env = tempfile.NamedTemporaryFile("w", delete=False, suffix=".env")
    env.write("CROCBOT_USER=crocbot\n")
    env.close()
    os.chmod(env.name, 0o644)
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(env_path=Path(env.name)))
    finally:
        db.close()
    check = _check(result, "env_permissions")
    assert check["status"] == "fail"
    assert "644" in check["detail"]


def test_failed_auth_storm_warns_then_fails():
    log = tempfile.NamedTemporaryFile("w", delete=False, suffix=".log")
    log.write("x \"GET /health\" 401 0\n" * 30)
    log.close()
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(caddy_log_path=Path(log.name)))
        assert _check(result, "failed_auth_attempts")["status"] == "warn"
        log2 = tempfile.NamedTemporaryFile("w", delete=False, suffix=".log")
        log2.write("x \"GET /health\" 401 0\n" * 150)
        log2.close()
        result = run_audit(db=db, deps=_deps(caddy_log_path=Path(log2.name)))
        assert _check(result, "failed_auth_attempts")["status"] == "fail"
    finally:
        db.close()


def test_log_audit_writes_memory_latest_and_alerts():
    db = _db()
    try:
        result = run_audit(db=db, deps=_deps(listening_ports=lambda: [22, 80, 443, 6379]))
        assert result["overall"] == "fail"
        logged = log_audit(result, db=db)
        assert logged is result
        content = read_memory(BOT_ID)
        assert content.count("audit ") >= 10  # one line per check
        assert "open_ports=fail" in content
        latest = load_latest()
        assert latest is not None
        assert latest["overall"] == "fail"
        assert latest["checks"][0]["name"]
        alerts = db.query(Alert).filter(Alert.kind == "security_audit").all()
        assert len(alerts) == 1  # only the one FAIL check (worker is seeded ok)
        assert alerts[0].severity == "critical"
        assert "open_ports" in alerts[0].message
    finally:
        db.close()


def test_log_audit_pass_creates_no_alerts():
    db = _db()
    try:
        before = db.query(Alert).filter(Alert.kind == "security_audit").count()
        result = run_audit(db=db, deps=_deps())
        assert result["overall"] == "pass"
        log_audit(result, db=db)
        after = db.query(Alert).filter(Alert.kind == "security_audit").count()
        assert after == before  # a clean pass adds no alert records
        assert "audit " in read_memory(BOT_ID)
    finally:
        db.close()


def test_audit_endpoints():
    with _client() as client:
        # The latest-result file is shared across tests in this
        # process — clear it so the 404 case is real here.
        from app.security_audit import latest_path

        try:
            latest_path().unlink()
        except OSError:
            pass
        assert client.get("/api/v1/bots/security-auditor/audit/latest").status_code == 404
        resp = client.get("/api/v1/bots/security-auditor/audit")
        assert resp.status_code == 200
        body = resp.json()
        assert body["bot_id"] == BOT_ID
        assert body["overall"] in ("pass", "warn", "fail")
        assert len(body["checks"]) == 10
        # The endpoint runs the real local checks: no public URL is
        # configured in dev, so the Caddy checks skip honestly.
        by_name = {c["name"]: c for c in body["checks"]}
        assert by_name["caddy_up"]["status"] == "skip"
        assert by_name["caddy_auth"]["status"] == "skip"
        latest = client.get("/api/v1/bots/security-auditor/audit/latest")
        assert latest.status_code == 200
        assert latest.json()["overall"] == body["overall"]
        assert client.get("/api/v1/bots/no-such-bot/audit/latest").status_code == 404


def test_worker_runs_audit_not_an_llm_turn():
    from app.agent.worker import run_bot_once

    status = asyncio.run(run_bot_once("security-auditor"))
    assert status.startswith("completed")
    content = read_memory(BOT_ID)
    assert "audit " in content
    # The worker wrote a latest result too.
    assert load_latest() is not None


def test_routine_config_is_valid_hourly():
    repo = Path(__file__).resolve().parents[2]
    config = json.loads((repo / "routines" / "security-auditor.json").read_text())
    assert config["bot_id"] == BOT_ID
    assert config["schedule_cron"] == "0 * * * *"
    assert config["interval_seconds"] == 3600
    assert config["deployed"] is False
    assert len(config["checks"]) == 10
    assert "never auto-remediate" in config["alert_policy"].lower()
