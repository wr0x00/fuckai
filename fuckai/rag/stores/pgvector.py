# -*- coding: utf-8 -*-
"""PostgreSQL + pgvector 适配器（官方 SDK: psycopg + pgvector）。

配置：
    dsn         连接串，如 postgresql://user:pass@localhost:5432/db
    table       表名
    dim         向量维度（首次建表时必填）
"""
from __future__ import annotations

import json

from ..base import Chunk, Hit


class Store:
    """pgvector 适配器。"""

    def __init__(self):
        self._conn = None
        self._sig: tuple = ()

    def _get_conn(self, cfg: dict):
        import psycopg

        dsn = str((cfg or {}).get("dsn") or "").strip()
        sig = (dsn,)
        if self._conn is not None and self._sig == sig:
            return self._conn
        if not dsn:
            raise RuntimeError("pgvector 需要配置 dsn（PostgreSQL 连接串）")
        self._conn = psycopg.connect(dsn, autocommit=True)
        self._sig = sig
        return self._conn

    def _table(self, cfg: dict) -> str:
        return str((cfg or {}).get("table") or "rag_chunks")

    def ensure(self, cfg: dict) -> None:
        conn = self._get_conn(cfg)
        table = self._table(cfg)
        dim = int(cfg.get("dim") or 0)
        with conn.cursor() as cur:
            cur.execute("CREATE EXTENSION IF NOT EXISTS vector")
            if not dim:
                return
            cur.execute(f"CREATE TABLE IF NOT EXISTS {table} ("
                        "id TEXT PRIMARY KEY, text TEXT NOT NULL, source TEXT DEFAULT '', "
                        "meta JSONB DEFAULT '{}'::jsonb, "
                        f"embedding vector({dim}))")
            cur.execute(f"CREATE INDEX IF NOT EXISTS idx_{table}_embedding "
                        f"ON {table} USING hnsw (embedding vector_cosine_ops)")

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        conn = self._get_conn(cfg)
        table = self._table(cfg)
        from pgvector.psycopg import register_vector

        with conn.cursor() as cur:
            register_vector(cur)
            for i, c in enumerate(chunks):
                vec = list(vectors[i]) if i < len(vectors) else []
                cur.execute(
                    f"INSERT INTO {table} (id, text, source, meta, embedding) "
                    "VALUES (%s, %s, %s, %s, %s) "
                    "ON CONFLICT (id) DO UPDATE SET text=EXCLUDED.text, "
                    "source=EXCLUDED.source, meta=EXCLUDED.meta, embedding=EXCLUDED.embedding",
                    (c.id, c.text, c.source,
                     json.dumps(c.meta or {}, ensure_ascii=False), vec))
        return len(chunks)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        conn = self._get_conn(cfg)
        table = self._table(cfg)
        from pgvector.psycopg import register_vector

        with conn.cursor() as cur:
            register_vector(cur)
            cur.execute(
                f"SELECT id, text, source, meta, 1 - (embedding <=> %s::vector) AS score "
                f"FROM {table} ORDER BY embedding <=> %s::vector LIMIT %s",
                (list(vector), list(vector), max(1, top_k)))
            rows = cur.fetchall()
        hits: list[Hit] = []
        for i, r in enumerate(rows):
            meta = r[3] if isinstance(r[3], dict) else {}
            hits.append(Hit(chunk=Chunk(id=str(r[0]), text=r[1] or "", source=r[2] or "",
                                        meta=meta),
                            score=float(r[4] or 0.0), rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        conn = self._get_conn(cfg)
        table = self._table(cfg)
        with conn.cursor() as cur:
            cur.execute(f"DELETE FROM {table} WHERE id = ANY(%s)", (list(ids),))
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        conn = self._get_conn(cfg)
        table = self._table(cfg)
        try:
            with conn.cursor() as cur:
                cur.execute(f"SELECT COUNT(*) FROM {table}")
                count = int(cur.fetchone()[0])
        except Exception:
            count = 0
        return {"count": count, "sources": 0, "collection": table}
