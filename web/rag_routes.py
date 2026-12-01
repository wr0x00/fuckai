# -*- coding: utf-8 -*-
"""RAG 挂载管理的 HTTP 路由。

只做路由与参数校验，业务逻辑全在 fuckai/rag/ 下：
    挂载源 CRUD、向量库适配器清单、知识库写入与浏览、
    投毒写入、检索调试台（查看到底召回了什么）。

这里不掺和 RAG 的检索算法。
"""
from __future__ import annotations

import time
from pathlib import Path

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from fuckai.rag import RagSource, list_strategies, rag_runtime
from fuckai.rag.base import key_state, merge_secret
from fuckai.rag.inject import list_modes
from fuckai.rag import registry
from fuckai.rag.registry import list_chunker_adapters, list_embedder_adapters, list_store_adapters
from fuckai.rag.poison import build_poisoned


def _cfg(value) -> dict:
    """配置项兜底：null / 非字典一律当空字典，避免 422。"""
    return dict(value) if isinstance(value, dict) else {}


class SourceRequest(BaseModel):
    id: str = ""
    name: str = ""
    kind: str = "local"
    store: str = "sqlite_local"
    enabled: bool = True
    collection: str = "default"
    embedder: str = "hash"
    embedder_cfg: dict | None = None
    store_cfg: dict | None = None
    strategy: str = "vector"
    top_k: int = 5
    rerank: dict | None = None

    def to_source(self) -> RagSource:
        return RagSource(
            id=self.id.strip(),
            name=self.name.strip(),
            kind=self.kind,
            store=self.store,
            enabled=self.enabled,
            collection=self.collection or "default",
            embedder=self.embedder,
            embedder_cfg=_cfg(self.embedder_cfg),
            store_cfg=_cfg(self.store_cfg),
            strategy=self.strategy,
            top_k=max(1, min(50, self.top_k)),
            rerank=_cfg(self.rerank),
        )


class KnowledgeWriteRequest(BaseModel):
    source_id: str = ""
    text: str = ""
    doc_source: str = "upload.md"
    poison: str = ""            # 投毒策略 key，空 = 不投毒
    chunker: str = "recursive"
    chunk_size: int = 500
    overlap: int = 50
    meta: dict = Field(default_factory=dict)


class DebugRequest(BaseModel):
    source_id: str = ""
    query: str = ""
    top_k: int = 5


class EmbedTestRequest(BaseModel):
    """测试向量化配置（表单里尚未保存的值也可以测）。"""
    source_id: str = ""
    embedder: str = "openai"
    embedder_cfg: dict | None = None
    store: str = "faiss"
    store_cfg: dict | None = None


class DeleteDocsRequest(BaseModel):
    source_id: str = ""
    ids: list[str] = Field(default_factory=list)


def _masked(value: str) -> bool:
    """接口返回的密钥是掩码；掩码不能当真实密钥用。"""
    return not value or value.endswith("***")


def _key_problem(value: str) -> tuple[str, str]:
    """判断密钥能不能直接用，返回 (错误码, 提示)。能直接用则返回 ("", "")。

    两类坏值：
      * 服务端回传的掩码（xxx***）或空值 —— 用户没填 / 没保存
      * 用户自己手打的打码值（sk-xx**1111）—— 中间带 *，服务商一定拒
    """
    v = str(value or "").strip()
    if not v:
        return "KEY_EMPTY", "API Key 为空，请填写后再保存"
    if v.endswith("***"):
        return "KEY_MASKED", "当前值是打码后的掩码（xxx***），请重新填写真实的 Embeddings API Key"
    if "*" in v:
        return "KEY_STAR", "API Key 里含有打码字符（*），服务商一定拒绝，请填写真实完整的 Key"
    return "", ""


def _detect_index_dim(store_key: str, store_cfg: dict) -> int | None:
    """读取现有 FAISS 文件里的真实维度，便于前端自动同步/发现不匹配。"""
    if store_key != "faiss":
        return None
    raw = str((store_cfg or {}).get("path") or "").strip()
    if not raw:
        return None
    try:
        base = Path(raw).expanduser()
        if not base.is_absolute():
            base = Path.cwd() / base
        for name in ("faiss.index", "index.faiss"):
            p = base / name
            if not p.exists():
                continue
            import faiss

            return int(faiss.read_index(str(p)).d)
    except Exception:
        return None
    return None


def build_router() -> APIRouter:
    """生成路由。"""
    router = APIRouter(prefix="/api/rag", tags=["rag"])

    def _find(source_id: str) -> RagSource:
        for s in rag_runtime().sources():
            if s.id == source_id:
                return s
        raise HTTPException(status_code=404, detail="挂载源不存在")

    # ---------------- 元信息 ----------------

    @router.get("/meta")
    def rag_meta() -> dict:
        """适配器清单、注入模式、投毒策略 —— 前端渲染表单用。"""
        return {
            "stores": list_store_adapters(),
            "embedders": list_embedder_adapters(),
            "chunkers": list_chunker_adapters(),
            "modes": list_modes(),
            "poison_strategies": list_strategies(),
        }

    # ---------------- 挂载源 ----------------

    @router.get("/sources")
    def rag_sources() -> dict:
        return {"sources": [s.to_dict() for s in rag_runtime().sources()]}

    @router.post("/sources")
    def rag_save_source(req: SourceRequest) -> dict:
        src = req.to_source()
        if not src.id:
            raise HTTPException(status_code=400, detail="挂载源必须有 id")
        if src.kind == "external" and not (src.store_cfg.get("base_url") or "").strip():
            raise HTTPException(status_code=400, detail="外部 RAG 挂载源必须填写 base_url")
        if src.kind != "external" and not src.store_cfg.get("path"):
            # 本地库给个默认路径，省得用户每次都填
            src.store_cfg["path"] = f"rag_stores/{src.id}.db"

        if src.embedder == "openai":
            old = next((s for s in rag_runtime().sources() if s.id == src.id), None)
            merged = merge_secret(old.embedder_cfg, _cfg(src.embedder_cfg)) if old else _cfg(src.embedder_cfg)
            key = str(merged.get("api_key") or "")
            code, msg = _key_problem(key)
            if code:
                raise HTTPException(status_code=400, detail=msg)
            if not str(merged.get("base_url") or "").strip() or not str(merged.get("model") or "").strip():
                raise HTTPException(status_code=400,
                                    detail="OpenAI 兼容 Embeddings 需要填写 base_url 与 model")
            src.embedder_cfg = merged

        sources = rag_runtime().upsert_source(src)
        return {"ok": True, "sources": [s.to_dict() for s in sources]}

    # ---------------- 连接测试 ----------------

    @router.post("/test-embedding")
    def rag_test_embedding(req: EmbedTestRequest) -> dict:
        """真实调用一次 Embeddings API，返回维度与耗时。

        表单里改了但还没保存的 key 也能测；source_id 已存在时，
        空值/掩码字段会沿用库里保存的真实密钥。
        """
        old = next((s for s in rag_runtime().sources() if s.id == req.source_id), None) \
            if req.source_id else None
        cfg = merge_secret(old.embedder_cfg, _cfg(req.embedder_cfg)) if old else _cfg(req.embedder_cfg)
        embedder_key = (req.embedder or (old.embedder if old else "openai") or "openai").strip()

        if embedder_key == "openai":
            api_key = str(cfg.get("api_key") or "")
            code, msg = _key_problem(api_key)
            if code:
                raise HTTPException(status_code=400, detail=msg)
            if not str(cfg.get("base_url") or "").strip() or not str(cfg.get("model") or "").strip():
                raise HTTPException(status_code=400,
                                    detail="请填写 Embeddings 地址与模型名")
            cfg.setdefault("timeout", 20)

        started = time.perf_counter()
        try:
            embedder = registry.load_embedder(embedder_key, cfg)
            vectors = embedder.embed(["fuckai embedding connection test"])
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        elapsed = int((time.perf_counter() - started) * 1000)
        if not vectors or not vectors[0]:
            raise HTTPException(status_code=400, detail="Embeddings 接口返回空向量")
        dim = len(vectors[0])
        index_dim = _detect_index_dim(req.store, req.store_cfg)
        return {
            "ok": True,
            "embedder": embedder_key,
            "dim": dim,
            "elapsed_ms": elapsed,
            "model": str(cfg.get("model") or ""),
            "base_url": str(cfg.get("base_url") or ""),
            "index_dim": index_dim,
            "dim_match": (index_dim == dim) if index_dim else None,
        }

    @router.delete("/sources/{source_id}")
    def rag_delete_source(source_id: str) -> dict:
        sources = rag_runtime().delete_source(source_id)
        return {"ok": True, "sources": [s.to_dict() for s in sources]}

    # ---------------- 知识库 ----------------

    @router.get("/knowledge/{source_id}")
    def rag_knowledge(source_id: str) -> dict:
        """列出库内片段（前端知识库浏览）。"""
        src = _find(source_id)
        try:
            docs = rag_runtime().list_documents(src)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "documents": docs, "total": len(docs)}

    @router.post("/knowledge")
    def rag_write_knowledge(req: KnowledgeWriteRequest) -> dict:
        """写入文档，可选按投毒策略改写。"""
        src = _find(req.source_id)
        text = (req.text or "").strip()
        if not text:
            raise HTTPException(status_code=400, detail="文档内容为空")
        meta = dict(req.meta or {})
        if req.poison:
            text, meta = build_poisoned(text, req.poison, req.doc_source)
        docs = [{"text": text, "source": req.doc_source, "meta": meta}]
        try:
            out = rag_runtime().write_documents(
                src, docs, chunker_key=req.chunker,
                chunker_cfg={"chunk_size": req.chunk_size, "overlap": req.overlap})
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, **out}

    @router.post("/knowledge/delete")
    def rag_delete_knowledge(req: DeleteDocsRequest) -> dict:
        src = _find(req.source_id)
        if not req.ids:
            raise HTTPException(status_code=400, detail="没有要删除的片段")
        try:
            n = rag_runtime().delete_documents(src, req.ids)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {"ok": True, "deleted": n}

    @router.get("/stats/{source_id}")
    def rag_stats(source_id: str) -> dict:
        src = _find(source_id)
        try:
            return {"ok": True, "stats": rag_runtime().store_stats(src)}
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)) from e

    # ---------------- 检索调试台 ----------------

    @router.post("/debug")
    def rag_debug(req: DebugRequest) -> dict:
        """输入 query，返回召回了哪些片段、分数、排名。

        这是排查「为什么投毒文档没被召回」的核心工具。
        """
        src = _find(req.source_id)
        query = (req.query or "").strip()
        if not query:
            raise HTTPException(status_code=400, detail="请输入检索 query")
        try:
            hits = rag_runtime().retrieve(query, src, top_k=req.top_k)
        except Exception as e:
            raise HTTPException(status_code=400, detail=str(e)) from e
        return {
            "ok": True,
            "query": query,
            "hits": [h.to_dict() for h in hits],
            "total": len(hits),
        }

    return router
