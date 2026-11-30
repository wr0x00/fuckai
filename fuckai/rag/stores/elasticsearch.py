# -*- coding: utf-8 -*-
"""Elasticsearch 向量库适配器（官方 SDK: elasticsearch）。

用 dense_vector 字段做 kNN 检索。
配置：
    hosts        节点地址，如 http://localhost:9200（也支持多节点列表）
    api_key      认证（可选）
    index        索引名
    dim          向量维度（首次建索引时必填）
"""
from __future__ import annotations

import json

from ..base import Chunk, Hit


class Store:
    """Elasticsearch 适配器。"""

    def __init__(self):
        self._client = None
        self._sig: tuple = ()

    def _get_client(self, cfg: dict):
        from elasticsearch import Elasticsearch

        hosts = (cfg or {}).get("hosts") or ""
        if isinstance(hosts, str):
            hosts = [h.strip() for h in hosts.split(",") if h.strip()]
        api_key = str((cfg or {}).get("api_key") or "").strip()
        sig = (tuple(hosts), api_key)
        if self._client is not None and self._sig == sig:
            return self._client
        if not hosts:
            raise RuntimeError("Elasticsearch 需要配置 hosts（如 http://localhost:9200）")
        kwargs: dict = {"hosts": list(hosts)}
        if api_key:
            kwargs["api_key"] = api_key
        self._client = Elasticsearch(**kwargs)
        self._sig = sig
        return self._client

    def _index(self, cfg: dict) -> str:
        return str((cfg or {}).get("index") or "rag_chunks")

    def ensure(self, cfg: dict) -> None:
        client = self._get_client(cfg)
        index = self._index(cfg)
        dim = int(cfg.get("dim") or 0)
        if client.indices.exists(index=index):
            return
        if not dim:
            raise RuntimeError("Elasticsearch 首次使用需要配置 dim（向量维度）")
        client.indices.create(
            index=index,
            mappings={"properties": {
                "text": {"type": "text"},
                "source": {"type": "keyword"},
                "meta": {"type": "object", "enabled": True},
                "embedding": {"type": "dense_vector", "dims": dim, "index": True,
                              "similarity": "cosine"},
            }},
        )

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        client = self._get_client(cfg)
        index = self._index(cfg)
        from elasticsearch.helpers import bulk

        actions = []
        for i, c in enumerate(chunks):
            actions.append({
                "_index": index,
                "_id": c.id,
                "_source": {
                    "text": c.text,
                    "source": c.source,
                    "meta": c.meta or {},
                    "embedding": list(vectors[i]) if i < len(vectors) else [],
                },
            })
        bulk(client, actions, refresh=True)
        return len(actions)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        client = self._get_client(cfg)
        index = self._index(cfg)
        res = client.search(
            index=index,
            knn={"field": "embedding", "query_vector": list(vector),
                 "k": max(1, top_k), "num_candidates": max(1, top_k) * 10},
            size=max(1, top_k),
        )
        hits: list[Hit] = []
        for i, h in enumerate(res.get("hits", {}).get("hits", [])):
            src = h.get("_source") or {}
            meta = src.get("meta") or {}
            hits.append(Hit(chunk=Chunk(id=str(h.get("_id") or f"es#{i}"),
                                        text=src.get("text") or "",
                                        source=src.get("source") or "",
                                        meta=meta if isinstance(meta, dict) else {}),
                            score=float(h.get("_score") or 0.0), rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        client = self._get_client(cfg)
        index = self._index(cfg)
        for cid in ids:
            try:
                client.delete(index=index, id=cid, refresh=True)
            except Exception:
                continue
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        client = self._get_client(cfg)
        index = self._index(cfg)
        try:
            count = int(client.count(index=index)["count"])
        except Exception:
            count = 0
        return {"count": count, "sources": 0, "collection": index}
