# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Pytest setup: temp SQLite DB + temp data dir, set BEFORE app import."""
import os
import sys
import tempfile

_TMP = tempfile.mkdtemp(prefix="crocbot-test-")
os.environ["DATABASE_URL"] = f"sqlite:///{_TMP}/test.db"
os.environ["CROCBOT_DATA_DIR"] = _TMP
os.environ["CROCBOT_WORKDIR"] = _TMP
os.environ["XAI_API_KEY"] = ""
os.environ["CROCBOT_ENGINE"] = "muse"
# Explicit loopback-dev auth for the suite (ZD-012); isolate from any
# real repo-root .env so tests never inherit a live token/env.
os.environ["CROCBOT_DISABLE_DOTENV"] = "true"
os.environ["CROCBOT_ENV"] = "test"
os.environ["CROCBOT_ALLOW_INSECURE_DEV_AUTH"] = "true"
os.environ["CROCBOT_API_TOKEN"] = ""
os.environ["CROCBOT_HOST"] = "127.0.0.1"
os.environ["CROCBOT_RATE_LIMIT_PER_MIN"] = "10000"  # suite shares one client IP

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))
