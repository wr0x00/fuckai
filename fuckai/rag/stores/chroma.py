# -*- coding: utf-8 -*-
"""Chroma 向量库适配器（官方 SDK: chromadb）。

配置：
    path        本地持久化目录（与 url 二选一）
    url         Chroma 服务地址（服务端模式）
    collection  集合名
    tenant / database  可选，多租户场景
"""
from __future__ import annotations

from ..base import Chunk, Hit


class Store:
    """Chroma 适配器。"""

    def __init__(self):
        self._client = None
        self._sig: tuple = ()

    def _get(self, cfg: dict):
        """拿客户端（按配置缓存，同配置复用连接）。"""
        import chromadb

        path = str((cfg or {}).get("path") or "").strip()
        url = str((cfg or {}).get("url") or "").strip()
        sig = (path, url, str(cfg.get("tenant") or ""), str(cfg.get("database") or ""))
        if self._client is not None and self._sig == sig:
            return self._client
        if url:
            client = chromadb.HttpClient(host=url)
        else:
            if not path:
                raise RuntimeError("Chroma 需要配置 path（本地目录）或 url（服务地址）")
            client = chromadb.PersistentClient(path=path)
        tenant = str(cfg.get("tenant") or "")
        if tenant:
            client = client.copy_tenant(name=tenant) if hasattr(client, "copy_tenant") else client
        self._client = client
        self._sig = sig
        return client

    def _collection(self, cfg: dict):
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        database = str(cfg.get("database") or "")
        try:
            if database:
                return client.get_collection(name=name, database=database)
            return client.get_or_create_collection(name=name)
        except Exception:
            return client.get_or_create_collection(name=name)

    def ensure(self, cfg: dict) -> None:
        self._collection(cfg)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        col = self._collection(cfg)
        col.upsert(
            ids=[c.id for c in chunks],
            documents=[c.text for c in chunks],
            embeddings=[list(v) for v in vectors],
            metadatas=[{"source": c.source, **c.meta} for c in chunks],
        )
        return len(chunks)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        col = self._collection(cfg)
        res = col.query(query_embeddings=[list(vector)], n_results=max(1, top_k))
        docs = (res.get("documents") or [[]])[0]
        metas = (res.get("metadatas") or [[]])[0]
        ids = (res.get("ids") or [[]])[0]
        dists = (res.get("distances") or [[]])[0]
        hits: list[Hit] = []
        for i, doc in enumerate(docs):
            meta = dict(metas[i] or {}) if i < len(metas) else {}
            source = str(meta.pop("source", "") or "")
            # Chroma 默认距离是 L2，越小越近；转成相似度（越大越近）
            dist = float(dists[i]) if i < len(dists) else 0.0
            score = 1.0 / (1.0 + dist)
            cid = str(ids[i]) if i < len(ids) else f"chroma#{i}"
            hits.append(Hit(chunk=Chunk(id=cid, text=doc or "", source=source, meta=meta),
                             score=score, rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        col = self._collection(cfg)
        col.delete(ids=list(ids))
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        col = self._collection(cfg)
        return {"count": int(col.count()), "sources": 0, "collection": str(cfg.get("collection") or "default")}
