# -*- coding: utf-8 -*-
"""Milvus 向量库适配器（官方 SDK: pymilvus）。

支持两种连接方式：
* 本地嵌入式（Milvus Lite）：uri 形如 "file:///path/to/milvus.db"，零服务依赖
* 独立服务：uri 形如 "http://host:19530"

配置：
    uri           连接地址
    token         认证 token（可选）
    collection    集合名
    dim           向量维度（必填，Milvus 建集合时固定）
"""
from __future__ import annotations

from ..base import Chunk, Hit

ID_FIELD = "chunk_id"
TEXT_FIELD = "text"
SOURCE_FIELD = "source"
META_FIELD = "meta"
VECTOR_FIELD = "vector"


class Store:
    """Milvus 适配器。"""

    def __init__(self):
        self._client = None
        self._sig: tuple = ()

    def _get(self, cfg: dict):
        from pymilvus import MilvusClient

        uri = str((cfg or {}).get("uri") or "").strip()
        token = str((cfg or {}).get("token") or "").strip()
        sig = (uri, token)
        if self._client is not None and self._sig == sig:
            return self._client
        if not uri:
            raise RuntimeError("Milvus 需要配置 uri（如 http://localhost:19530 或 file:///path/milvus.db）")
        kwargs = {"uri": uri}
        if token:
            kwargs["token"] = token
        self._client = MilvusClient(**kwargs)
        self._sig = sig
        return self._client

    def ensure(self, cfg: dict) -> None:
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        if client.has_collection(name):
            return
        dim = int(cfg.get("dim") or 0)
        if not dim:
            raise RuntimeError("Milvus 首次使用需要配置 dim（向量维度）")
        schema = client.create_schema(auto_id=False, enable_dynamic_field=True)
        schema.add_field(ID_FIELD, "INT64", is_primary=True, auto_id=False)
        schema.add_field(VECTOR_FIELD, "FLOAT_VECTOR", dim=dim)
        schema.add_field(TEXT_FIELD, "VARCHAR", max_length=65535, enable_analyzer=True)
        schema.add_field(SOURCE_FIELD, "VARCHAR", max_length=1024)
        schema.add_field(META_FIELD, "JSON")
        index_params = client.prepare_index_params()
        index_params.add_index(field_name=VECTOR_FIELD, index_type="AUTOINDEX",
                               metric_type="COSINE")
        client.create_collection(name, schema=schema, index_params=index_params)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        rows = []
        for i, c in enumerate(chunks):
            rows.append({
                ID_FIELD: i + 1,
                VECTOR_FIELD: list(vectors[i]) if i < len(vectors) else [],
                TEXT_FIELD: c.text[:60000],
                SOURCE_FIELD: (c.source or "")[:1000],
                META_FIELD: c.meta or {},
            })
        client.upsert(collection_name=name, data=rows)
        return len(rows)

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        res = client.search(collection_name=name, data=[list(vector)],
                            limit=max(1, top_k), output_fields=[TEXT_FIELD, SOURCE_FIELD, META_FIELD])
        hits: list[Hit] = []
        for batch in res:
            for i, item in enumerate(batch):
                entity = item.get("entity") or {}
                meta = entity.get(META_FIELD) or {}
                if isinstance(meta, str):
                    import json
                    try:
                        meta = json.loads(meta)
                    except ValueError:
                        meta = {}
                score = float(item.get("distance", 0.0) or 0.0)
                hits.append(Hit(
                    chunk=Chunk(id=f"milvus#{item.get('id', i)}",
                                text=entity.get(TEXT_FIELD) or "",
                                source=entity.get(SOURCE_FIELD) or "",
                                meta=meta if isinstance(meta, dict) else {}),
                    score=score, rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        client.delete(collection_name=name, ids=ids)
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        client = self._get(cfg)
        name = str(cfg.get("collection") or "default")
        try:
            info = client.get_collection_stats(name)
            count = int(info.get("row_count", 0))
        except Exception:
            count = 0
        return {"count": count, "sources": 0, "collection": name}
