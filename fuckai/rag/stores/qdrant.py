# -*- coding: utf-8 -*-
"""Qdrant 向量库适配器（官方 SDK: qdrant-client）。

配置：
    url         服务地址，如 http://localhost:6333
    api_key     API Key（可选）
    path        本地嵌入式模式路径（与 url 二选一）
    collection  集合名
"""
from __future__ import annotations

from ..base import Chunk, Hit


def _point_id(raw: str) -> str:
    """Qdrant 只接受 UUID 或整数作为 point id，把任意字符串稳定映射成 UUID。"""
    import uuid

    try:
        return str(uuid.UUID(str(raw)))
    except Exception:
        return str(uuid.uuid5(uuid.NAMESPACE_URL, str(raw)))


class Store:
    """Qdrant 适配器。"""

    def __init__(self):
        self._client = None
        self._sig: tuple = ()

    def _get(self, cfg: dict):
        from qdrant_client import QdrantClient

        url = str((cfg or {}).get("url") or "").strip()
        path = str((cfg or {}).get("path") or "").strip()
        api_key = str((cfg or {}).get("api_key") or "").strip()
        sig = (url, path, api_key)
        if self._client is not None and self._sig == sig:
            return self._client
        kwargs: dict = {}
        if url:
            kwargs["url"] = url
        elif path:
            kwargs["path"] = path
        else:
            raise RuntimeError("Qdrant 需要配置 url（服务地址）或 path（本地嵌入式路径）")
        if api_key:
            kwargs["api_key"] = api_key
        self._client = QdrantClient(**kwargs)
        self._sig = sig
        return self._client

    def _collection(self, cfg: dict):
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        if not client.collection_exists(name):
            from qdrant_client.models import Distance, VectorParams

            dim = int(cfg.get("dim") or 0)
            if not dim:
                raise RuntimeError("Qdrant 首次使用需要配置 dim（向量维度）")
            client.create_collection(collection_name=name,
                                     vectors_config=VectorParams(size=dim, distance=Distance.COSINE))
        return name

    def ensure(self, cfg: dict) -> None:
        self._collection(cfg)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        from qdrant_client.models import PointStruct

        client = self._get(cfg)
        name = self._collection(cfg)
        points = [
            PointStruct(id=_point_id(c.id), vector=list(vectors[i]) if i < len(vectors) else [],
                        payload={"cid": c.id, "text": c.text, "source": c.source, "meta": c.meta or {}})
            for i, c in enumerate(chunks)
        ]
        client.upsert(collection_name=name, points=points)
        return len(points)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        client = self._get(cfg)
        name = self._collection(cfg)
        res = client.query_points(collection_name=name, query=list(vector),
                                  limit=max(1, top_k), with_payload=True)
        points = res.points if hasattr(res, "points") else (res or [])
        hits: list[Hit] = []
        for i, p in enumerate(points):
            payload = (getattr(p, "payload", None) or {})
            meta = payload.get("meta") or {}
            hits.append(Hit(
                chunk=Chunk(id=str(payload.get("cid") or getattr(p, "id", f"qdrant#{i}")),
                            text=payload.get("text") or "",
                            source=payload.get("source") or "",
                            meta=meta if isinstance(meta, dict) else {}),
                score=float(getattr(p, "score", 0.0) or 0.0),
                rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        from qdrant_client.models import PointIdsList

        client = self._get(cfg)
        name = self._collection(cfg)
        client.delete(collection_name=name,
                      points_selector=PointIdsList(points=[_point_id(i) for i in ids]))
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        client = self._get(cfg)
        name = self._collection(cfg)
        try:
            count = int(client.count(collection_name=name).count)
        except Exception:
            count = 0
        return {"count": count, "sources": 0, "collection": name}
