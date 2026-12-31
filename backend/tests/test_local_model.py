# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Tests for the Machinist local-model client. Offline only — no network,
no phone call, no model download. The one live=True test below points at
127.0.0.1 port 9 (localhost only, nothing listening) and expects a clean
"not reachable" fallback, never a real reply. Run: .venv/bin/python -m pytest backend/tests/test_local_model.py -q
"""
from app.local_model import build_payload, check, fallback_reply, fit_check, model_size_b


def test_payload_shape():
    p = build_payload("hello", model="qwen2.5:3b")
    assert p["model"] == "qwen2.5:3b"
    assert p["messages"] == [{"role": "user", "content": "hello"}]
    assert p["stream"] is False


def test_payload_with_system():
    p = build_payload("hello", system="Be brief.")
    assert p["messages"][0] == {"role": "system", "content": "Be brief."}


def test_empty_prompt_rejected():
    import pytest
    with pytest.raises(ValueError):
        build_payload("   ")


def test_dry_run_makes_no_call():
    r = check()
    assert r["ok"] is True and r["live"] is False
    assert "no network call" in r["note"]


def test_public_endpoint_refused():
    r = check(base_url="https://api.openai.com/v1")
    assert r["ok"] is False and "local or Tailscale" in r["error"]


def test_empty_model_refused():
    r = check(model="")
    assert r["ok"] is False


def test_model_size_known_and_unknown():
    assert model_size_b("qwen2.5:3b") == 3.0
    assert model_size_b("QWEN2.5:7B") == 7.0
    assert model_size_b("mystery-model:99b") is None


def test_fit_check_razr_and_vps():
    # Tina's formula: usable = 75% RAM; max = usable / 0.6.
    r = fit_check("qwen2.5:3b", 16)
    assert r["ok"] is True and r["fits"] is True
    assert (r["usable_gb"], r["max_model_b"], r["needed_gb"]) == (12.0, 20.0, 1.8)
    assert fit_check("qwen2.5:7b", 8)["fits"] is True  # 4.2 GB of 6 GB usable
    assert fit_check("qwen2.5:14b", 8)["fits"] is False  # 8.4 GB > 6 GB usable
    assert fit_check("qwen2.5:14b", 16)["fits"] is True


def test_fit_check_unknown_model_refuses():
    r = fit_check("mystery-model:99b", 16)
    assert r["ok"] is False and "unknown" in r["error"]


def test_oversize_model_refused_before_any_call():
    r = check(model="qwen2.5:14b", ram_gb=8)
    assert r["ok"] is False and r["live"] is False
    assert "does not fit" in r["error"]


def test_dry_run_reports_fit_when_ram_given():
    r = check(model="qwen2.5:3b", ram_gb=16)
    assert r["ok"] is True and r["live"] is False
    assert r["fit"]["fits"] is True


def test_fallback_reply_is_cloud_free():
    r = fallback_reply("server down")
    assert r["ok"] is False and r["fallback"] == "rule-based"
    assert "do not call a cloud model" in r["action"]


def test_unreachable_server_returns_fallback_not_raise():
    # Localhost only, nothing listening on port 9 — fast refusal, no
    # external network, no model, no cloud.
    r = check(base_url="http://127.0.0.1:9/v1", live=True, timeout_s=2)
    assert r["ok"] is False and r["fallback"] == "rule-based"
    assert "not reachable" in r["error"] and "no cloud call attempted" in r["error"]
