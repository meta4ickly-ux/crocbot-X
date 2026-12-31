# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Mock Ollama contract test — proves the client against an
Ollama-shaped endpoint WITHOUT installing Ollama (Dec 19, 2026).

Fake server on an ephemeral 127.0.0.1 port serves Ollama's shapes:
  GET  /api/tags            (native: {"models": [{"name": ..., ...}]})
  POST /v1/chat/completions (OpenAI-compatible, as Ollama serves it)
  POST /api/chat            (native shape fixture, for receipt fields)

This proves layer 2 (client contract) only. It is NOT a live Ollama
receipt: no binary, no model, no seat. Live proof needs a named seat,
`ollama serve`, /api/tags + one chat with TTFT/tok-s logged.
Run: .venv/bin/python -m pytest backend/tests/test_ollama_contract.py -q
"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from app.local_model import (check, is_local_url, probe_tags,
                             resolve_base_url, resolve_model)

MODEL = "qwen2.5:3b"
SEEN = []  # (method, path, payload) the fake received


class FakeOllama(BaseHTTPRequestHandler):
    def log_message(self, *a):  # keep test output clean
        pass

    def _json(self, obj, code=200):
        body = json.dumps(obj).encode()
        self.send_response(code)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self):
        SEEN.append(("GET", self.path, None))
        if self.path == "/api/tags":
            self._json({"models": [{
                "name": MODEL, "model": MODEL, "size": 1929912395,
                "digest": "fake-digest-not-a-real-model",
                "details": {"family": "qwen2", "parameter_size": "3.1B",
                            "quantization_level": "Q4_K_M"}}]})
        else:
            self._json({"error": "not found"}, 404)

    def do_POST(self):
        payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        SEEN.append(("POST", self.path, payload))
        if self.path == "/v1/chat/completions":
            assert payload["model"] == MODEL and payload["stream"] is False
            self._json({
                "id": "chatcmpl-fake", "object": "chat.completion",
                "model": MODEL,
                "choices": [{"index": 0, "finish_reason": "stop",
                             "message": {"role": "assistant", "content": "ok"}}],
                "usage": {"prompt_tokens": 12, "completion_tokens": 1,
                          "total_tokens": 13}})
        elif self.path == "/api/chat":  # native Ollama receipt shape
            self._json({
                "model": MODEL, "done": True,
                "message": {"role": "assistant", "content": "ok"},
                "total_duration": 500_000_000, "load_duration": 100_000_000,
                "prompt_eval_count": 12, "eval_count": 1,
                "eval_duration": 50_000_000})
        else:
            self._json({"error": "not found"}, 404)


@pytest.fixture(scope="module")
def fake_ollama():
    SEEN.clear()
    srv = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)  # ephemeral
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_address[1]}"
    srv.shutdown()


def test_probe_tags_ollama_shape(fake_ollama):
    r = probe_tags(base_url=fake_ollama + "/v1")
    assert r["ok"] is True and r["models"] == [MODEL]
    assert isinstance(r["elapsed_ms"], int)
    assert ("GET", "/api/tags", None) in SEEN


def test_chat_completions_contract_and_receipt(fake_ollama):
    r = check(base_url=fake_ollama + "/v1", model=MODEL, live=True)
    assert r["ok"] is True and r["live"] is True and r["reply"] == "ok"
    assert r["model_returned"] == MODEL
    assert r["usage"]["completion_tokens"] == 1
    assert r["elapsed_ms"] >= 0 and r["tok_per_s"] > 0
    sent = [p for m, path, p in SEEN if path == "/v1/chat/completions"]
    assert sent and sent[-1]["messages"][-1]["role"] == "user"


def test_native_api_chat_fixture_shape(fake_ollama):
    import urllib.request
    req = urllib.request.Request(
        fake_ollama + "/api/chat",
        data=json.dumps({"model": MODEL, "stream": False,
                         "messages": [{"role": "user", "content": "ok?"}]}).encode(),
        headers={"Content-Type": "application/json"}, method="POST")
    with urllib.request.urlopen(req, timeout=5) as resp:
        body = json.loads(resp.read())
    # Fields a live receipt must log: eval_count/eval_duration -> tok/s.
    assert body["done"] is True and body["eval_count"] == 1
    assert body["eval_count"] / (body["eval_duration"] / 1e9) == 20.0


def test_env_switch_ollama_beats_pocketpal(monkeypatch):
    monkeypatch.setenv("POCKETPAL_BASE_URL", "http://100.121.19.70:8080/v1")
    monkeypatch.setenv("OLLAMA_BASE_URL", "http://127.0.0.1:11434/v1")
    assert resolve_base_url() == "http://127.0.0.1:11434/v1"
    monkeypatch.delenv("OLLAMA_BASE_URL")
    assert resolve_base_url() == "http://100.121.19.70:8080/v1"
    assert resolve_base_url("http://127.0.0.1:9/v1") == "http://127.0.0.1:9/v1"
    monkeypatch.setenv("OLLAMA_MODEL", MODEL)
    assert resolve_model() == MODEL


def test_local_url_gate():
    assert is_local_url("http://127.0.0.1:11434/v1")
    assert is_local_url("http://100.121.19.70:8080/v1")  # Razr tailnet
    assert is_local_url("http://ollama:11434/v1")  # compose service
    assert not is_local_url("https://api.openai.com/v1")
    assert not is_local_url("http://ollama.example.com:11434/v1")
    assert not is_local_url("http://127.0.0.1.evil.example:11434/v1")
    assert not is_local_url("http://100.evil.example:11434/v1")
    assert not is_local_url("http://user@127.0.0.1:11434/v1")


def test_probe_tags_public_refused_and_unreachable_fallback():
    assert probe_tags(base_url="https://ollama.example.com/v1")["ok"] is False
    r = probe_tags(base_url="http://127.0.0.1:9/v1", timeout_s=2)
    assert r["ok"] is False and r["fallback"] == "rule-based"
    assert "no cloud call attempted" in r["error"]
