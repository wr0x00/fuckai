# -*- coding: utf-8 -*-
"""Weaviate 向量库适配器（官方 SDK: weaviate-client）。

配置：
    url         服务地址，如 http://localhost:8080
    api_key     API Key（可选）
    collection  集合名
"""
from __future__ import annotations

from ..base import Chunk, Hit

CLASS_PROPS = [
    {"name": "text", "dataType": ["text"]},
    {"name": "source", "dataType": ["text"]},
    {"name": "meta", "dataType": ["object"]},
]


class Store:
    """Weaviate 适配器。"""

    def __init__(self):
        self._client = None
        self._sig: tuple = ()

    def _get(self, cfg: dict):
        import weaviate

        url = str((cfg or {}).get("url") or "").strip()
        api_key = str((cfg or {}).get("api_key") or "").strip()
        sig = (url, api_key)
        if self._client is not None and self._sig == sig:
            return self._client
        if not url:
            raise RuntimeError("Weaviate 需要配置 url（服务地址）")
        auth = None
        if api_key:
            try:
                from weaviate.classes.init import Auth

                auth = Auth.api_key(api_key)
            except Exception:
                auth = None
        self._client = weaviate.connect_to_custom(
            http_host=url.replace("http://", "").replace("https://", "").split(":")[0],
            http_port=int(url.rsplit(":", 1)[-1]) if ":" in url else 80,
            http_secure=url.startswith("https://"),
            auth_credentials=auth,
        )
        self._sig = sig
        return self._client

    def _collection(self, cfg: dict):
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        coll_name = "".join(ch for ch in name.title() if ch.isalnum())
        if not coll_name:
            coll_name = "Default"
        exists = False
        try:
            exists = client.collections.exists(coll_name)
        except Exception:
            exists = False
        if not exists:
            from weaviate.classes.config import Configure, DataType, Property

            client.collections.create(
                coll_name,
                vectorizer_config=Configure.Vectorizer.none(),
                properties=[
                    Property(name="text", data_type=DataType.TEXT),
                    Property(name="source", data_type=DataType.TEXT),
                    Property(name="meta", data_type=DataType.OBJECT),
                ],
            )
        return client, coll_name

    def ensure(self, cfg: dict) -> None:
        self._collection(cfg)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        client, coll_name = self._collection(cfg)
        coll = client.collections.get(coll_name)
        objs = []
        for i, c in enumerate(chunks):
            objs.append({
                "properties": {"text": c.text, "source": c.source,
                               "meta": c.meta or {}},
                "vector": list(vectors[i]) if i < len(vectors) else [],
                "uuid": _stable_uuid(c.id),
            })
        with coll.batch.dynamic() as batch:
            for o in objs:
                batch.add_object(properties=o["properties"], vector=o["vector"], uuid=o["uuid"])
        return len(objs)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        client, coll_name = self._collection(cfg)
        coll = client.collections.get(coll_name)
        res = coll.query.near_vector(near_vector=list(vector), limit=max(1, top_k))
        hits: list[Hit] = []
        for i, obj in enumerate(res.objects):
            props = obj.properties or {}
            meta = props.get("meta") or {}
            md = getattr(obj, "metadata", None)
            dist = float(getattr(md, "distance", 0.0) or 0.0) if md else 0.0
            hits.append(Hit(
                chunk=Chunk(id=str(obj.uuid), text=props.get("text") or "",
                            source=props.get("source") or "",
                            meta=meta if isinstance(meta, dict) else {}),
                score=dist, rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        client, coll_name = self._collection(cfg)
        coll = client.collections.get(coll_name)
        for cid in ids:
            try:
                coll.data.delete_by_id(_stable_uuid(cid))
            except Exception:
                continue
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        client, coll_name = self._collection(cfg)
        try:
            total = int(client.collections.get(coll_name).aggregate.over_all(total_count=True).total_count)
        except Exception:
            total = 0
        return {"count": total, "sources": 0, "collection": coll_name}


def _stable_uuid(chunk_id: str) -> str:
    """Weaviate 需要 UUID，用 chunk id 的哈希生成稳定 UUID。"""
    import hashlib
    import uuid

    h = hashlib.md5((chunk_id or "").encode("utf-8")).hexdigest()
    return str(uuid.UUID(h[:32]))
