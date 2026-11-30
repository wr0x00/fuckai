# -*- coding: utf-8 -*-
"""Pinecone 向量库适配器（官方 SDK: pinecone）。

配置：
    api_key     API Key（也可用环境变量 PINECONE_API_KEY）
    index       索引名
    cloud / region  托管环境（可留空，用服务器less索引）
    namespace   命名空间（可选）
"""
from __future__ import annotations

from ..base import Chunk, Hit


class Store:
    """Pinecone 适配器。"""

    def __init__(self):
        self._pc = None
        self._index = None
        self._sig: tuple = ()

    def _get_index(self, cfg: dict):
        from pinecone import Pinecone

        api_key = str((cfg or {}).get("api_key") or "").strip()
        index_name = str((cfg or {}).get("index") or "").strip()
        cloud = str((cfg or {}).get("cloud") or "").strip()
        region = str((cfg or {}).get("region") or "").strip()
        sig = (api_key, index_name, cloud, region)
        if self._index is not None and self._sig == sig:
            return self._index
        if not index_name:
            raise RuntimeError("Pinecone 需要配置 index（索引名）")
        if self._pc is None:
            kwargs = {}
            if api_key:
                kwargs["api_key"] = api_key
            if cloud:
                kwargs["cloud"] = cloud
            if region:
                kwargs["region"] = region
            self._pc = Pinecone(**kwargs)
        self._index = self._pc.Index(index_name)
        self._sig = sig
        return self._index

    def _namespace(self, cfg: dict) -> str | None:
        ns = str((cfg or {}).get("namespace") or "").strip()
        return ns or None

    def ensure(self, cfg: dict) -> None:
        self._get_index(cfg)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        idx = self._get_index(cfg)
        vectors_list = []
        for i, c in enumerate(chunks):
            vectors_list.append({
                "id": c.id,
                "values": list(vectors[i]) if i < len(vectors) else [],
                "metadata": {"text": c.text, "source": c.source, "meta": c.meta or {}},
            })
        idx.upsert(vectors=vectors_list, namespace=self._namespace(cfg))
        return len(vectors_list)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        idx = self._get_index(cfg)
        res = idx.query(vector=list(vector), top_k=max(1, top_k),
                        include_metadata=True, namespace=self._namespace(cfg))
        matches = (res.get("matches") if isinstance(res, dict) else getattr(res, "matches", [])) or []
        hits: list[Hit] = []
        for i, m in enumerate(matches):
            meta_all = (m.get("metadata") if isinstance(m, dict) else getattr(m, "metadata", None)) or {}
            inner = meta_all.get("meta") or {}
            score = float(m.get("score") if isinstance(m, dict) else getattr(m, "score", 0.0)) or 0.0
            hits.append(Hit(
                chunk=Chunk(id=str(m.get("id") if isinstance(m, dict) else getattr(m, "id", i)),
                            text=meta_all.get("text") or "",
                            source=meta_all.get("source") or "",
                            meta=inner if isinstance(inner, dict) else {}),
                score=score, rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        idx = self._get_index(cfg)
        try:
            idx.delete(ids=list(ids), namespace=self._namespace(cfg))
        except TypeError:
            idx.delete(ids=list(ids))
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        idx = self._get_index(cfg)
        try:
            info = idx.describe_index_stats()
            total = int((info.get("total_vector_count") if isinstance(info, dict)
                         else getattr(info, "total_vector_count", 0)) or 0)
        except Exception:
            total = 0
        return {"count": total, "sources": 0, "collection": str(cfg.get("index") or "default")}
