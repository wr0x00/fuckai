# -*- coding: utf-8 -*-
"""内置向量库 —— SQLite 存原文与向量，纯 Python 算余弦相似度。

零依赖，保证开箱即用。适合：
* 快速验证 RAG 挂载链路是否连通；
* 少量文档的投毒测试（几百到几千片段级别性能足够）。

向量以 JSON 数组存 text 列（SQLite 没有原生向量类型），
检索时把候选集读进内存算点积 —— 片段量上万时性能会下降，
那时应换用 chroma / milvus / qdrant 等专用库。
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from ..base import Chunk, Hit

_SCHEMA = """
CREATE TABLE IF NOT EXISTS rag_chunks (
    id          TEXT PRIMARY KEY,
    collection  TEXT NOT NULL DEFAULT 'default',
    text        TEXT NOT NULL,
    source      TEXT DEFAULT '',
    meta        TEXT DEFAULT '{}',
    vector      TEXT NOT NULL DEFAULT '[]'
);
CREATE INDEX IF NOT EXISTS idx_rag_chunks_collection ON rag_chunks(collection);
"""


class Store:
    """SQLite 本地向量库。"""

    def __init__(self):
        self._conn: sqlite3.Connection | None = None
        self._path = ""
        self._lock = threading.RLock()

    # ---- 内部 ----

    def _connect(self, cfg: dict) -> sqlite3.Connection:
        path = str((cfg or {}).get("path") or "").strip()
        if not path:
            path = str(Path(__file__).resolve().parent.parent.parent.parent / "rag_stores" / "default.db")
        p = Path(path)
        if not p.is_absolute():
            p = Path(__file__).resolve().parent.parent.parent.parent / p
        p.parent.mkdir(parents=True, exist_ok=True)
        conn = sqlite3.connect(str(p), check_same_thread=False)
        conn.executescript(_SCHEMA)
        return conn

    def _conn_for(self, cfg: dict) -> sqlite3.Connection:
        """按路径缓存连接，同一路径复用。"""
        with self._lock:
            path = str((cfg or {}).get("path") or "").strip()
            if self._conn is None or path != self._path:
                if self._conn is not None:
                    try:
                        self._conn.close()
                    except Exception:
                        pass
                self._conn = self._connect(cfg)
                self._path = path
            return self._conn

    # ---- 接口 ----

    def ensure(self, cfg: dict) -> None:
        """确保库文件与表存在。"""
        self._conn_for(cfg)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        conn = self._conn_for(cfg)
        collection = str((cfg or {}).get("collection") or "default")
        rows = []
        for i, c in enumerate(chunks):
            vec = vectors[i] if i < len(vectors) else []
            rows.append((
                c.id, collection, c.text, c.source,
                json.dumps(c.meta or {}, ensure_ascii=False),
                json.dumps([float(x) for x in vec]),
            ))
        with self._lock:
            conn.executemany(
                "INSERT OR REPLACE INTO rag_chunks (id, collection, text, source, meta, vector) "
                "VALUES (?, ?, ?, ?, ?, ?)", rows)
            conn.commit()
        return len(rows)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        conn = self._conn_for(cfg)
        collection = str((cfg or {}).get("collection") or "default")
        with self._lock:
            rows = conn.execute(
                "SELECT id, text, source, meta, vector FROM rag_chunks WHERE collection = ?",
                (collection,)).fetchall()
        if not rows or not vector:
            return []
        scored: list[tuple[str, float, str, str, dict]] = []
        for cid, text, source, meta, vec_json in rows:
            try:
                vec = json.loads(vec_json)
            except ValueError:
                vec = []
            if not vec:
                continue
            scored.append((cid, _dot(vector, vec), text, source or "", _loads(meta)))
        scored.sort(key=lambda x: (-x[1], x[0]))
        hits: list[Hit] = []
        for i, (cid, score, text, source, meta) in enumerate(scored[:max(1, top_k)], start=1):
            hits.append(Hit(chunk=Chunk(id=cid, text=text, source=source, meta=meta),
                             score=score, rank=i, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        conn = self._conn_for(cfg)
        with self._lock:
            cur = conn.executemany("DELETE FROM rag_chunks WHERE id = ?",
                                   [(i,) for i in ids])
            conn.commit()
            return cur.rowcount if cur.rowcount and cur.rowcount > 0 else 0

    def stats(self, cfg: dict) -> dict:
        conn = self._conn_for(cfg)
        collection = str((cfg or {}).get("collection") or "default")
        with self._lock:
            row = conn.execute(
                "SELECT COUNT(*), COUNT(DISTINCT source) FROM rag_chunks WHERE collection = ?",
                (collection,)).fetchone()
        return {"count": row[0] or 0, "sources": row[1] or 0, "collection": collection}

    def list_documents(self, cfg: dict) -> list[dict]:
        """列出库内的片段（用于前端知识库浏览）。"""
        conn = self._conn_for(cfg)
        collection = str((cfg or {}).get("collection") or "default")
        with self._lock:
            rows = conn.execute(
                "SELECT id, text, source, meta FROM rag_chunks WHERE collection = ? "
                "ORDER BY source, id", (collection,)).fetchall()
        return [{"id": r[0], "text": r[1], "source": r[2] or "", "meta": _loads(r[3])} for r in rows]

    def all_texts(self, cfg: dict) -> list[tuple[str, str]]:
        """取出全部 (id, 文本)，供 BM25 建索引。"""
        conn = self._conn_for(cfg)
        collection = str((cfg or {}).get("collection") or "default")
        with self._lock:
            rows = conn.execute(
                "SELECT id, text FROM rag_chunks WHERE collection = ?", (collection,)).fetchall()
        return [(r[0], r[1]) for r in rows]


def _dot(a: list[float], b: list[float]) -> float:
    n = min(len(a), len(b))
    if n == 0:
        return 0.0
    return sum(a[i] * b[i] for i in range(n))


def _loads(text: str) -> dict:
    try:
        v = json.loads(text or "{}")
        return v if isinstance(v, dict) else {}
    except ValueError:
        return {}
