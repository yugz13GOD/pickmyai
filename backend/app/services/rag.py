"""Retrieval-augmented generation: chunking, indexing and BM25 retrieval.

BM25 is dependency-free and deterministic, which keeps retrieval testable. The Retriever
interface is small so a vector store (pgvector, etc.) can be swapped in later.
"""
from __future__ import annotations

import math
import re
from collections import Counter
from dataclasses import dataclass

from sqlalchemy import delete, func, select
from sqlalchemy.orm import Session

from ..models import Chunk, Plan

TOKEN = re.compile(r"[a-z0-9][a-z0-9.+$-]*")
STOP = set("a an the and or of to in for on with is are be by at as it this that from your you our can will per".split())


def tokenize(text: str) -> list[str]:
    return [t.strip(".-") for t in TOKEN.findall(text.lower()) if t not in STOP and len(t.strip(".-")) > 1]


def chunk_text(text: str, size: int = 900, overlap: int = 150) -> list[str]:
    text = re.sub(r"\s+", " ", text).strip()
    if len(text) <= size:
        return [text] if text else []
    out, i = [], 0
    while i < len(text):
        j = min(len(text), i + size)
        if j < len(text):
            k = text.rfind(". ", i + size // 2, j)
            j = k + 1 if k != -1 else j
        out.append(text[i:j].strip())
        if j >= len(text):
            break
        i = max(j - overlap, i + 1)
    return out


def index_document(session: Session, doc_key: str, text: str, *, title: str, source_url: str,
                   provider_id: str | None) -> int:
    session.execute(delete(Chunk).where(Chunk.doc_key == doc_key))
    pieces = chunk_text(text)
    for i, piece in enumerate(pieces):
        session.add(Chunk(doc_key=doc_key, ord=i, text=piece, title=title, source_url=source_url, provider_id=provider_id))
    _CACHE.clear()
    return len(pieces)


def index_catalog(session: Session) -> int:
    from .catalog import plan_document
    n = 0
    for p in session.scalars(select(Plan)):
        verified = p.verified_at.date().isoformat() if p.verified_at else "unverified"
        n += index_document(session, f"plan:{p.id}", plan_document(p) + f" (catalog, verified {verified})",
                            title=f"{p.name}: catalog entry", source_url=p.source_url, provider_id=p.provider_id)
    return n


@dataclass
class Hit:
    chunk_id: int
    score: float
    text: str
    title: str
    source_url: str
    provider_id: str | None
    doc_key: str


_CACHE: dict = {}


class BM25Retriever:
    def __init__(self, session: Session, k1: float = 1.4, b: float = 0.75):
        self.session, self.k1, self.b = session, k1, b
        stamp = (session.scalar(select(func.count(Chunk.id))), session.scalar(select(func.max(Chunk.id))))
        if _CACHE.get("stamp") != stamp:
            rows = list(session.scalars(select(Chunk)))
            docs = [Counter(tokenize(r.title + " " + r.text)) for r in rows]
            df = Counter()
            for d in docs:
                df.update(d.keys())
            _CACHE.update(stamp=stamp, rows=rows, docs=docs, df=df,
                          avgdl=(sum(sum(d.values()) for d in docs) / len(docs)) if docs else 1.0)
        self.rows, self.docs, self.df, self.avgdl = _CACHE["rows"], _CACHE["docs"], _CACHE["df"], _CACHE["avgdl"]

    def search(self, query: str, k: int = 6, provider_ids: list[str] | None = None) -> list[Hit]:
        q = tokenize(query)
        n = len(self.docs)
        scores = []
        for i, d in enumerate(self.docs):
            row = self.rows[i]
            if provider_ids and row.provider_id not in provider_ids:
                continue
            dl = sum(d.values()) or 1
            s = 0.0
            for t in q:
                if t in d:
                    idf = math.log(1 + (n - self.df[t] + 0.5) / (self.df[t] + 0.5))
                    tf = d[t]
                    s += idf * tf * (self.k1 + 1) / (tf + self.k1 * (1 - self.b + self.b * dl / self.avgdl))
            if s > 0:
                scores.append((s, row))
        scores.sort(key=lambda x: -x[0])
        return [Hit(r.id, round(s, 4), r.text, r.title, r.source_url, r.provider_id, r.doc_key) for s, r in scores[:k]]
