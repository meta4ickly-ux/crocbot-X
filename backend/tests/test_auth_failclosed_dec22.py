# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""S0 slice B regression: ZD-012/234/449/510 crocbot fail-closed auth.

PoC HOLD = no-token/non-prod, misparsed dotenv, and planted
backend/.env must not grant access; legit token / explicit loopback
dev / well-formed root .env must still pass. Fake values only.
"""
import os
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import HTTPException

from app import config
from app.auth import require_auth, websocket_authorized
from app.config import Settings, _default_dotenv_path, _load_dotenv, settings

REPO = Path(__file__).resolve().parents[2]


def _req(client="127.0.0.1", headers=None):
    return SimpleNamespace(
        headers=headers or {}, client=SimpleNamespace(host=client)
    )


@pytest.fixture(autouse=True)
def _restore_settings():
    saved = (settings.env, settings.host, settings.api_token,
             settings.allow_insecure_dev_auth)
    yield
    (settings.env, settings.host, settings.api_token,
     settings.allow_insecure_dev_auth) = saved


def _set(env="prod", host="127.0.0.1", token="", allow=False):
    settings.env, settings.host = env, host
    settings.api_token, settings.allow_insecure_dev_auth = token, allow


# ZD-012: fail-open outside exact prod -------------------------------------
@pytest.mark.parametrize("env", ["dev", "staging", "production", "", "prod"])
def test_zd012_no_token_no_explicit_dev_is_503(env):
    _set(env=env, allow=False)
    with pytest.raises(HTTPException) as exc:
        require_auth(_req())
    assert exc.value.status_code == 503
    assert websocket_authorized(_req()) is False


def test_zd012_dev_flag_but_nonloopback_bind_or_client_is_503():
    _set(env="dev", host="0.0.0.0", allow=True)  # Docker bind shape
    with pytest.raises(HTTPException) as exc:
        require_auth(_req())
    assert exc.value.status_code == 503
    _set(env="dev", host="127.0.0.1", allow=True)
    with pytest.raises(HTTPException) as exc:
        require_auth(_req(client="203.0.113.9"))
    assert exc.value.status_code == 503


def test_zd012_legit_explicit_loopback_dev_passes():
    _set(env="dev", host="127.0.0.1", allow=True)
    assert require_auth(_req()) == "founder"
    assert websocket_authorized(_req()) is True


def test_zd012_legit_token_passes_wrong_token_401():
    _set(env="prod", host="0.0.0.0", token="fake-test-token-0123456789")
    ok = _req(client="203.0.113.9",
              headers={"authorization": "Bearer fake-test-token-0123456789"})
    assert require_auth(ok) == "founder"
    with pytest.raises(HTTPException) as exc:
        require_auth(_req(headers={"authorization": "Bearer wrong"}))
    assert exc.value.status_code == 401


def test_zd012_unknown_env_refused_at_settings():
    with pytest.raises(ValueError):
        Settings(env="staging")
    assert Settings(env=" PROD ").env == "prod"
    assert Settings(env="dev").env == "dev"


def test_zd012_dockerfile_pins_prod():
    docker = (REPO / "backend/Dockerfile").read_text()
    assert "CROCBOT_ENV=prod" in docker
    assert "CROCBOT_ALLOW_INSECURE_DEV_AUTH=false" in docker


# ZD-234: root .env anchored, not CWD --------------------------------------
def test_zd234_dotenv_anchored_to_repo_root(monkeypatch, tmp_path):
    monkeypatch.chdir(tmp_path)  # e.g. cwd=backend/
    assert _default_dotenv_path() == REPO / ".env"
    assert _default_dotenv_path() != tmp_path / ".env"


# ZD-449: dotenv parser differential ---------------------------------------
def _write_env(tmp_path, text, mode=0o600):
    p = tmp_path / ".env"
    p.write_text(text, encoding="utf-8")
    p.chmod(mode)
    return p


def test_zd449_bom_export_inline_comment_parse_clean(monkeypatch, tmp_path):
    monkeypatch.delenv("CROCBOT_DISABLE_DOTENV", raising=False)
    for k in ("CROCBOT_ENV", "CROCBOT_API_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    p = _write_env(tmp_path, "\ufeffexport CROCBOT_ENV=prod # live\n"
                             "export CROCBOT_API_TOKEN=fake-token-abc # note\n")
    _load_dotenv(p)
    assert os.environ["CROCBOT_ENV"] == "prod"
    assert os.environ["CROCBOT_API_TOKEN"] == "fake-token-abc"


def test_zd449_legit_quoted_env_loads(monkeypatch, tmp_path):
    monkeypatch.delenv("CROCBOT_DISABLE_DOTENV", raising=False)
    monkeypatch.delenv("CROCBOT_ENV", raising=False)
    _load_dotenv(_write_env(tmp_path, 'CROCBOT_ENV="prod"\n'))
    assert os.environ["CROCBOT_ENV"] == "prod"


@pytest.mark.parametrize("text", [
    "CROCBOT_ENV=prod\nCROCBOT_ENV=dev\n",   # duplicate flip attempt
    "CROCBOT_ENV prod\n",                     # malformed
    "CROCBOT-ENV=prod\n",                     # bad key
])
def test_zd449_dup_and_malformed_refused(monkeypatch, tmp_path, text):
    monkeypatch.delenv("CROCBOT_DISABLE_DOTENV", raising=False)
    with pytest.raises(RuntimeError):
        _load_dotenv(_write_env(tmp_path, text))


# ZD-510: writable / planted backend/.env ----------------------------------
def test_zd510_writable_or_symlink_dotenv_refused(monkeypatch, tmp_path):
    monkeypatch.delenv("CROCBOT_DISABLE_DOTENV", raising=False)
    with pytest.raises(RuntimeError):
        _load_dotenv(_write_env(tmp_path, "CROCBOT_ALLOW_SHELL=true\n", 0o666))
    target = _write_env(tmp_path, "CROCBOT_ALLOW_SHELL=true\n")
    link = tmp_path / "link.env"
    link.symlink_to(target)
    with pytest.raises(RuntimeError):
        _load_dotenv(link)


def test_zd510_backend_env_never_default_and_service_hardened():
    # Anchored root path means backend/.env is never the loaded file.
    assert _default_dotenv_path().parent == REPO
    assert _default_dotenv_path().parent.name != "backend"
    svc = (REPO / "deploy/crocbot-x.service").read_text()
    assert "backend/.env" not in svc.split("ReadWritePaths=")[1]
    assert "CROCBOT_DISABLE_DOTENV=true" in svc
    assert config._default_dotenv_path() == REPO / ".env"
