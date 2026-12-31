# NOXELS(TM) SEALED — Copyright (c) 2026 Jose Marquez / Nox Agency. Proprietary, all rights reserved. See LICENSE.
"""Private RAG router: ingest the local seed docs, search them.

Local only — no embeddings, no external calls, $0. Ingest re-indexes
the repo's own public docs (see app/rag.py); search returns keyword-
scored chunks cited by source file + section + line.

Public-by-ingestion (L-15): anything dropped into ``data/rag-docs/``
is indexed and becomes retrievable via search and chat. Only the
founder drops files there, and ingest/search are auth-gated (C-2) —
never put a private file in that folder.
"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from ..auth import require_auth
from ..db import get_db
from ..rag import ingest, search

router = APIRouter(
    prefix="/api/v1/rag", tags=["rag"],
    dependencies=[Depends(require_auth)],
)


@router.post("/ingest")
def ingest_endpoint(db: Session = Depends(get_db)):
    """Re-index the seed docs into data/rag-docs/ + the DB."""
    return ingest(db)


@router.get("/search")
def search_endpoint(q: str = "", limit: int = 5, db: Session = Depends(get_db)):
    q = q[:500]
    """Search the local docs. ``q`` is required; nonsense queries
    honestly return zero results instead of an invented answer."""
    if not q.strip():
        raise HTTPException(status_code=400, detail="q is required")
    results = search(q, db=db, limit=max(1, min(limit, 10)))
    return {"query": q, "count": len(results), "results": results}
