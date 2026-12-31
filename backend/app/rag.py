# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Private RAG v1 — local-only document search, no cloud embeddings.

What this is: the repo's own public docs, chunked and searchable on
this machine only. No embeddings, no external API, no key, $0.

How it works:
- Seed docs are the repo's own public docs only: README.md, CREW.md,
  docs/BACKEND.md, docs/ROADMAP.md. Nothing else is ingested unless
  the founder drops a .md/.txt file into ``data/rag-docs/`` himself
  and re-runs ingest — no private files, no llamaXia logs, no
  sensitive docs are ever pulled in by this code.
- Public-by-ingestion (L-15): anything in ``data/rag-docs/`` IS
  indexed and becomes retrievable via search and chat. Treat that
  folder as public: never drop a private file there. Ingest/search
  are auth-gated at the router (C-2), but the folder's contents are
  public to anyone who can call the API.
- Ingest copies the seed docs into ``data/rag-docs/`` (runtime,
  gitignored, never committed), chunks them by heading/paragraph,
  and stores the chunks in the DB (Postgres on the VPS, SQLite
  locally). A plain-file ``chunks.jsonl`` cache in the same folder
  is the fallback when the DB is unavailable.
- Retrieval is keyword/BM25-style scoring over chunks (TF x IDF
  plus a section-title bonus), top 3-5 chunks, cited by source file
  and line. When nothing matches, the caller is told so honestly
  instead of getting an invented answer.

Real embeddings (and a vector search over pgvector) are a later
step, not this one — see docs/BACKEND.md.
"""
from __future__ import annotations

import json
import math
import re
import shutil
from pathlib import Path

from sqlalchemy.orm import Session

from .config import settings
from .db import RagChunk

REPO_ROOT = Path(__file__).resolve().parents[2]

# Seed: the repo's own public docs only. Never add private files here.
SEED_DOCS: list[str] = [
    "README.md",
    "CREW.md",
    "docs/BACKEND.md",
    "docs/ROADMAP.md",
]

MAX_FILE_BYTES = 200_000
MAX_CHUNKS = 500
CHUNK_MAX_CHARS = 1200
CACHE_NAME = "chunks.jsonl"

_STOPWORDS = frozenset(
    "a an the and or of to in on for with is are was were be been it its "
    "this that these those as at by from into about over under not no do "
    "does did what when where who how why which can could should would "
    "you your we our they them he she his her i me my".split()
)
_TOKEN_RE = re.compile(r"[a-z0-9]+")


def rag_docs_dir() -> Path:
    path = Path(settings.data_dir) / "rag-docs"
    path.mkdir(parents=True, exist_ok=True)
    return path


def _tokenize(text: str) -> list[str]:
    return [
        t for t in _TOKEN_RE.findall((text or "").lower())
        if t not in _STOPWORDS and len(t) > 1
    ]


def chunk_text(text: str, source: str) -> list[dict]:
    """Split markdown/text into heading/paragraph chunks.

    Each chunk carries its source file, section heading and first
    line number, so a retrieved chunk can always be cited.
    """
    chunks: list[dict] = []
    section = source
    section_start = 1
    paragraph: list[str] = []
    para_start = 1

    def flush() -> None:
        nonlocal paragraph
        body = "\n".join(paragraph).strip()
        paragraph = []
        if not body:
            return
        # Long paragraphs are split on sentences, then hard-sliced.
        parts = _split_long(body)
        for part in parts:
            chunks.append({
                "source": source,
                "section": section,
                "line_start": para_start,
                "text": part,
            })

    lines = (text or "").splitlines()
    for idx, line in enumerate(lines, start=1):
        stripped = line.strip()
        if stripped.startswith("#"):
            flush()
            section = stripped.lstrip("#").strip() or source
            section_start = idx
            para_start = idx
            continue
        if not stripped:
            flush()
            para_start = idx + 1
            continue
        if not paragraph:
            para_start = idx
        paragraph.append(line)
    flush()
    return chunks


def _split_long(body: str) -> list[str]:
    if len(body) <= CHUNK_MAX_CHARS:
        return [body]
    parts: list[str] = []
    sentences = re.split(r"(?<=[.!?])\s+", body)
    current = ""
    for sentence in sentences:
        if len(current) + len(sentence) + 1 > CHUNK_MAX_CHARS and current:
            parts.append(current.strip())
            current = sentence
        else:
            current = f"{current} {sentence}".strip()
    if current.strip():
        parts.append(current.strip())
    # A single sentence can still be over-long; hard-slice it.
    sliced: list[str] = []
    for part in parts:
        while len(part) > CHUNK_MAX_CHARS:
            sliced.append(part[:CHUNK_MAX_CHARS])
            part = part[CHUNK_MAX_CHARS:]
        if part:
            sliced.append(part)
    return sliced


def _score_chunks(query: str, chunks: list[dict], limit: int) -> list[dict]:
    """BM25-style keyword scoring: TF x IDF, plus a section bonus."""
    terms = list(dict.fromkeys(_tokenize(query[:500])))[:32]  # ZD-280 dedupe+cap
    if not terms or not chunks:
        return []
    n = len(chunks)
    chunk_tokens = [_tokenize(c["text"]) for c in chunks]
    df: dict[str, int] = {}
    for tokens in chunk_tokens:
        for term in set(tokens):
            df[term] = df.get(term, 0) + 1
    scored: list[dict] = []
    for chunk, tokens in zip(chunks, chunk_tokens):
        tf: dict[str, int] = {}
        for token in tokens:
            tf[token] = tf.get(token, 0) + 1
        score = 0.0
        for term in terms:
            if term not in tf:
                continue
            idf = math.log((n + 1) / (df.get(term, 0) + 0.5)) + 1.0
            score += tf[term] * idf
        # A query term in the section heading or filename counts double.
        haystack = f"{chunk['section']} {chunk['source']}".lower()
        for term in set(terms):
            if term in haystack:
                score += 1.0
        if score > 0:
            scored.append({**chunk, "score": round(score, 3)})
    scored.sort(key=lambda c: c["score"], reverse=True)
    return scored[: max(1, limit)]


def _load_chunks_from_files() -> list[dict]:
    """Chunk the seed docs straight from the repo (no DB, no cache)."""
    chunks: list[dict] = []
    for rel in SEED_DOCS:
        path = REPO_ROOT / rel
        if not path.exists():
            continue
        chunks.extend(chunk_text(path.read_text(encoding="utf-8"), rel))
    return chunks[:MAX_CHUNKS]


def _load_chunks_from_cache() -> list[dict]:
    cache = rag_docs_dir() / CACHE_NAME
    if not cache.exists():
        return []
    chunks: list[dict] = []
    for line in cache.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            chunks.append(json.loads(line))
        except json.JSONDecodeError:
            continue
    return chunks


def _load_chunks(db: Session | None) -> list[dict]:
    """DB first, plain-file cache second, re-chunking the seeds third."""
    if db is not None:
        try:
            rows = db.query(RagChunk).order_by(RagChunk.id).all()
            if rows:
                return [
                    {"source": r.source, "section": r.section,
                     "line_start": r.line_start, "text": r.text}
                    for r in rows
                ]
        except Exception:
            pass  # DB unavailable or table missing — fall through.
    cached = _load_chunks_from_cache()
    if cached:
        return cached
    return _load_chunks_from_files()


def ingest(db: Session | None = None) -> dict:
    """(Re-)index the seed docs. Returns file/chunk counts + sources.

    Copies the seed docs into ``data/rag-docs/`` (runtime only), then
    chunks every .md/.txt file in that folder and stores the chunks
    in the DB when one is given. The plain-file cache is always
    rewritten, so search still works without a live DB.
    """
    docs_dir = rag_docs_dir()
    for rel in SEED_DOCS:
        src = REPO_ROOT / rel
        if not src.exists():
            continue
        dst = docs_dir / src.name
        if not dst.exists() or dst.read_bytes() != src.read_bytes():
            shutil.copyfile(src, dst)
    files: list[str] = []
    chunks: list[dict] = []
    for path in sorted(docs_dir.iterdir()):
        if not path.is_file() or path.suffix.lower() not in (".md", ".txt"):
            continue
        if path.stat().st_size > MAX_FILE_BYTES:
            continue
        files.append(path.name)
        chunks.extend(chunk_text(path.read_text(encoding="utf-8"), path.name))
    chunks = chunks[:MAX_CHUNKS]
    # Plain-file cache — the DB-free fallback.
    cache = docs_dir / CACHE_NAME
    import os as _os, tempfile as _tf
    fd, tmp = _tf.mkstemp(dir=str(docs_dir), prefix=".chunks-")
    try:
        with _os.fdopen(fd, "w", encoding="utf-8") as fh:
            for chunk in chunks:
                fh.write(json.dumps(chunk) + "\n")
        _os.replace(tmp, cache)  # ZD-335 atomic, no partial cache
    finally:
        if _os.path.exists(tmp):
            _os.unlink(tmp)
    if db is not None:
        try:
            db.query(RagChunk).delete()
            for chunk in chunks:
                db.add(RagChunk(**chunk))
            db.commit()
        except Exception:
            db.rollback()
            raise
    return {
        "files": files,
        "chunks": len(chunks),
        "sources": sorted({c["source"] for c in chunks}),
    }


def search(query: str, db: Session | None = None, limit: int = 5) -> list[dict]:
    """Top matching chunks for a query, cited by source + line."""
    query = (query or "")[:500]
    if not query.strip():
        return []
    return _score_chunks(query, _load_chunks(db), limit)


def retrieve_context(query: str, db: Session | None = None, limit: int = 4) -> tuple[str, list[dict]]:
    """(context block, citations) for a chat turn, or ("", []) on no match."""
    chunks = search(query, db=db, limit=limit)
    if not chunks:
        return "", []
    context = "\n\n".join(
        f"[Source: {c['source']} · {c['section']} (line {c['line_start']})]\n{c['text']}"
        for c in chunks
    )
    citations = [
        {"source": c["source"], "section": c["section"], "line_start": c["line_start"]}
        for c in chunks
    ]
    return context, citations
