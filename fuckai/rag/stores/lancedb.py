# -*- coding: utf-8 -*-
"""LanceDB 向量库适配器（官方 SDK: lancedb）。

嵌入式向量库，无服务依赖，适合本地红队实验。
配置：
    path        数据库目录
    table       表名
"""
from __future__ import annotations

import json

from ..base import Chunk, Hit


def _where_in(ids: list[str]) -> str:
    """LanceDB 的 delete 走 SQL 表达式，拼一个字面量 IN 子句（单引号转义）。"""
    quoted = ",".join("'" + str(i).replace("'", "''") + "'" for i in ids)
    return f"id IN ({quoted})"


class Store:
    """LanceDB 适配器。"""

    def __init__(self):
        self._db = None
        self._sig: tuple = ()

    def _get_db(self, cfg: dict):
        import lancedb

        path = str((cfg or {}).get("path") or "").strip()
        sig = (path,)
        if self._db is not None and self._sig == sig:
            return self._db
        if not path:
            raise RuntimeError("LanceDB 需要配置 path（数据库目录）")
        self._db = lancedb.connect(path)
        self._sig = sig
        return self._db

    def _table(self, cfg: dict, create_from=None):
        db = self._get_db(cfg)
        name = str(cfg.get("collection") or "default")
        names = db.table_names()
        if name in names:
            return db.open_table(name)
        if create_from is None:
            raise RuntimeError(f"LanceDB 表 {name} 不存在")
        return db.create_table(name, data=create_from)

    def ensure(self, cfg: dict) -> None:
        self._get_db(cfg)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        rows = []
        for i, c in enumerate(chunks):
            rows.append({
                "id": c.id,
                "text": c.text,
                "source": c.source,
                "meta": json.dumps(c.meta or {}, ensure_ascii=False),
                "vector": list(vectors[i]) if i < len(vectors) else [],
            })
        db = self._get_db(cfg)
        name = str(cfg.get("collection") or "default")
        if name in db.table_names():
            table = db.open_table(name)
            table.delete(_where_in([c.id for c in chunks]))
            table.add(rows)
        else:
            db.create_table(name, data=rows)
        return len(rows)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        table = self._table(cfg)
        res = table.search(list(vector)).limit(max(1, top_k)).to_list()
        hits: list[Hit] = []
        for i, row in enumerate(res):
            raw = row.get("meta")
            if isinstance(raw, str):
                try:
                    meta = json.loads(raw) if raw else {}
                except Exception:
                    meta = {}
            else:
                meta = raw or {}
            dist = float(row.get("_distance", 0.0) or 0.0)
            hits.append(Hit(
                chunk=Chunk(id=str(row.get("id") or f"lancedb#{i}"),
                            text=row.get("text") or "",
                            source=row.get("source") or "",
                            meta=meta if isinstance(meta, dict) else {}),
                score=1.0 / (1.0 + dist), rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        table = self._table(cfg)
        table.delete(_where_in(ids))
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        db = self._get_db(cfg)
        name = str(cfg.get("collection") or "default")
        count = 0
        if name in db.table_names():
            count = int(db.open_table(name).count_rows())
        return {"count": count, "sources": 0, "collection": name}
