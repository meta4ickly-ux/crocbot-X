# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Private RAG v1: local-only docs, keyword/BM25 retrieval, cited."""
from fastapi.testclient import TestClient

from app.db import SessionLocal, init_db, seed_bots
from app.main import app
from app.rag import chunk_text, ingest, retrieve_context, search


def _client():
    init_db()
    db = SessionLocal()
    try:
        seed_bots(db)
    finally:
        db.close()
    return TestClient(app)


def test_chunking_keeps_section_and_line_numbers():
    text = "# Alpha\n\nFirst paragraph here.\n\n## Beta\n\nSecond paragraph here.\n"
    chunks = chunk_text(text, "TEST.md")
    assert len(chunks) == 2
    assert chunks[0]["section"] == "Alpha"
    assert chunks[0]["line_start"] == 3
    assert "First paragraph" in chunks[0]["text"]
    assert chunks[1]["section"] == "Beta"
    assert chunks[1]["line_start"] == 7


def test_ingest_seeds_only_repo_docs():
    result = ingest()
    assert result["chunks"] > 20
    assert set(result["sources"]) == {
        "README.md", "CREW.md", "BACKEND.md", "ROADMAP.md",
    }
    # Re-ingesting is idempotent — same count, no duplicates.
    again = ingest()
    assert again["chunks"] == result["chunks"]
    assert again["sources"] == result["sources"]


def test_search_finds_cited_chunks_and_honest_zero():
    ingest()
    results = search("rename project before release trademark")
    assert results
    top = results[0]
    assert top["source"] in ("README.md", "BACKEND.md", "ROADMAP.md")
    assert "rename" in top["text"].lower()
    assert top["score"] > 0
    assert top["line_start"] >= 1
    assert search("zzzzqqqx nonexistentword") == []
    assert search("   ") == []


def test_search_fallback_without_a_db():
    ingest()
    # No DB session at all: the plain-file cache still answers.
    results = search("PocketPal Qwen Tailscale", db=None)
    assert results
    assert any("PocketPal" in r["text"] or "pocketpal" in r["text"].lower()
               for r in results)


def test_retrieve_context_returns_citations():
    ingest()
    context, citations = retrieve_context("Caddy basic auth lock down")
    assert citations
    assert "Caddy" in context or "basic" in context.lower()
    assert all("source" in c and "line_start" in c for c in citations)
    assert retrieve_context("zzzzqqqx nonexistentword") == ("", [])


def test_rag_endpoints():
    with _client() as client:
        assert client.get("/api/v1/rag/search").status_code == 400
        assert client.get("/api/v1/rag/search?q=").status_code == 400
        ingested = client.post("/api/v1/rag/ingest").json()
        assert ingested["chunks"] > 20
        assert "README.md" in ingested["sources"]
        found = client.get(
            "/api/v1/rag/search", params={"q": "PocketPal Qwen Tailscale"}).json()
        assert found["count"] >= 1
        assert found["results"][0]["source"]
        assert found["results"][0]["score"] > 0
        none = client.get(
            "/api/v1/rag/search", params={"q": "zzzzqqqx nonexistentword"}).json()
        assert none["count"] == 0
        assert none["results"] == []


def test_chat_with_rag_emits_citations():
    with _client() as client:
        client.post("/api/v1/rag/ingest")
        resp = client.post("/api/v1/chat", json={
            "message": "What does the backend doc say about PocketPal?",
            "engine": "stub", "use_rag": True})
        assert resp.status_code == 200
        assert '"type": "citation"' in resp.text
        assert "PocketPal" in resp.text or "BACKEND" in resp.text
        assert '"type": "done"' in resp.text
        assert '"cost_usd": 0.0' in resp.text


def test_chat_doc_question_auto_triggers_rag():
    with _client() as client:
        client.post("/api/v1/rag/ingest")
        resp = client.post("/api/v1/chat", json={
            "message": "According to the docs, how does the PocketPal engine work?",
            "engine": "stub"})
        assert resp.status_code == 200
        assert '"type": "citation"' in resp.text


def test_chat_without_rag_emits_no_citation():
    with _client() as client:
        resp = client.post("/api/v1/chat", json={
            "message": "hello there, audit my day", "engine": "stub"})
        assert resp.status_code == 200
        assert '"type": "citation"' not in resp.text


def test_chat_with_rag_and_no_match_says_so():
    with _client() as client:
        client.post("/api/v1/rag/ingest")
        resp = client.post("/api/v1/chat", json={
            "message": "zzzzqqqx nonexistentword", "engine": "stub",
            "use_rag": True})
        assert resp.status_code == 200
        assert "no matching local documents" in resp.text
        assert '"type": "done"' in resp.text
