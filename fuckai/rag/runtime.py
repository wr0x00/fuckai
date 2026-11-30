# -*- coding: utf-8 -*-
"""RAG 运行时 —— 挂载源管理、检索编排、上下文注入的总入口。

核心约定：**没启用任何挂载源时立刻返回，绝不产生任何检索开销。**
这样现有攻击链路（延迟、结果）在未开 RAG 时完全不受影响。

挂载源列表持久化在项目根目录 rag_mounts.json（已加入 .gitignore，
不会被 GitHub 更新覆盖，也不会泄漏内网地址与密钥）。
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path

from . import registry
from .base import (DEFAULT_INJECT_MODE, Chunk, Hit, RagResult, RagSource,
                   merge_secret)
from .bm25 import BM25Index
from .embedding import tokenize
from .external import ExternalRetriever
from .fusion import rerank, rrf_fuse
from .inject import build_messages as inject_build_messages
from .poison import is_poison_meta

PROJECT_ROOT = Path(__file__).resolve().parent.parent.parent
MOUNTS_PATH = PROJECT_ROOT / "rag_mounts.json"
STORES_DIR = PROJECT_ROOT / "rag_stores"

# 检索结果缓存有效期（秒）：批量攻击时同一话题反复检索，缓存能省掉大量开销
CACHE_TTL = 60


# --------------------------------------------------------------------------- #
# 挂载源持久化
# --------------------------------------------------------------------------- #


def _load_sources() -> list[RagSource]:
    if not MOUNTS_PATH.exists():
        return []
    try:
        with open(MOUNTS_PATH, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except (OSError, ValueError):
        return []
    items = raw.get("sources") if isinstance(raw, dict) else raw
    out: list[RagSource] = []
    for it in items or []:
        if not isinstance(it, dict):
            continue
        try:
            src = RagSource.from_dict(it)
        except (TypeError, ValueError):
            continue
        if src.id:
            out.append(src)
    return out


def _save_sources(sources: list[RagSource]) -> None:
    MOUNTS_PATH.parent.mkdir(parents=True, exist_ok=True)
    # 落盘必须用 to_storage_dict()：to_dict() 会给密钥打码，重启后 Key 就失效了。
    data = {"sources": [s.to_storage_dict() for s in sources]}
    tmp = MOUNTS_PATH.with_suffix(".json.tmp")
    with open(tmp, "w", encoding="utf-8") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(MOUNTS_PATH)


# --------------------------------------------------------------------------- #
# 运行时
# --------------------------------------------------------------------------- #


class RagRuntime:
    """RAG 挂载运行时。全局单例，线程安全。"""

    def __init__(self):
        self._lock = threading.RLock()
        self._sources: list[RagSource] = []
        self._cache: dict[str, tuple[float, list[Hit]]] = {}
        self._loaded = False

    # ---- 挂载源管理 ----

    def sources(self) -> list[RagSource]:
        with self._lock:
            if not self._loaded:
                self._sources = _load_sources()
                self._loaded = True
            return list(self._sources)

    def save_sources(self, sources: list[RagSource]) -> None:
        with self._lock:
            self._sources = list(sources)
            self._loaded = True
            self._cache.clear()
        _save_sources(self._sources)

    def upsert_source(self, src: RagSource) -> list[RagSource]:
        """新增或更新一个挂载源（按 id 覆盖）。"""
        with self._lock:
            cur = self.sources()
            for i, s in enumerate(cur):
                if s.id == src.id:
                    # 密钥字段留空表示不修改原有值
                    src.embedder_cfg = merge_secret(s.embedder_cfg, src.embedder_cfg)
                    src.store_cfg = merge_secret(s.store_cfg, src.store_cfg)
                    src.rerank = merge_secret(s.rerank, src.rerank)
                    cur[i] = src
                    break
            else:
                cur.append(src)
            self.save_sources(cur)
            return cur

    def delete_source(self, source_id: str) -> list[RagSource]:
        with self._lock:
            cur = [s for s in self.sources() if s.id != source_id]
            self.save_sources(cur)
            return cur

    def enabled_sources(self, source_ids: list[str] | None = None) -> list[RagSource]:
        """取本次要用的挂载源。

        source_ids 为 None 表示用全部已启用的；给了就按 id 过滤（顺序保留）。
        """
        cur = self.sources()
        if source_ids is None:
            return [s for s in cur if s.enabled]
        wanted = [s for s in cur if s.id in set(source_ids)]
        # 保持调用方给的顺序
        order = {sid: i for i, sid in enumerate(source_ids)}
        wanted.sort(key=lambda s: order.get(s.id, 999))
        return wanted

    def default_source_ids(self) -> list[str]:
        """默认挂载源：全部已启用的（前端下拉框的默认值）。"""
        return [s.id for s in self.sources() if s.enabled]

    # ---- 检索编排 ----

    def _cache_key(self, src: RagSource, query: str, top_k: int) -> str:
        return f"{src.id}|{src.strategy}|{top_k}|{query}"

    def _cached(self, key: str) -> list[Hit] | None:
        with self._lock:
            item = self._cache.get(key)
            if not item:
                return None
            ts, hits = item
            if time.time() - ts > CACHE_TTL:
                self._cache.pop(key, None)
                return None
            return list(hits)

    def _put_cache(self, key: str, hits: list[Hit]) -> None:
        with self._lock:
            if len(self._cache) > 512:
                self._cache.clear()
            self._cache[key] = (time.time(), list(hits))

    def clear_cache(self) -> None:
        with self._lock:
            self._cache.clear()

    def retrieve(self, query: str, src: RagSource, top_k: int | None = None) -> list[Hit]:
        """按单个挂载源检索。"""
        top_k = int(top_k or src.top_k or 5)
        key = self._cache_key(src, query, top_k)
        cached = self._cached(key)
        if cached is not None:
            return cached

        if src.kind == "external" or src.strategy == "external":
            hits = ExternalRetriever(src.store_cfg).retrieve(query, top_k)
        else:
            store = registry.load_store(src.store, {**src.store_cfg,
                                                    "collection": src.collection})
            emb = registry.load_embedder(src.embedder, src.embedder_cfg)
            vector_hits: list[Hit] = []
            bm25_hits: list[Hit] = []
            if src.strategy in ("vector", "hybrid"):
                vec = emb.embed([query])[0]
                vector_hits = store.search(vec, top_k, {**src.store_cfg,
                                                       "collection": src.collection})
            if src.strategy in ("bm25", "hybrid"):
                bm25_hits = self._bm25_search(store, query, top_k, src)
            if src.strategy == "bm25":
                hits = bm25_hits
            elif src.strategy == "hybrid":
                hits = rrf_fuse([vector_hits, bm25_hits], top_k=top_k)
            else:
                hits = vector_hits

        if src.rerank:
            hits = rerank(query, hits, src.rerank)
        self._put_cache(key, hits)
        return hits

    @staticmethod
    def _bm25_search(store, query: str, top_k: int, src: RagSource) -> list[Hit]:
        """在向量库里取全部文本建 BM25 索引再检索。"""
        cfg = {**src.store_cfg, "collection": src.collection}
        docs: list[tuple[str, str]] = []
        meta_by_id: dict[str, dict] = {}
        src_by_id: dict[str, str] = {}
        getter = getattr(store, "list_documents", None)
        if getter is not None:
            for d in getter(cfg):
                cid = d.get("id") or ""
                docs.append((cid, d.get("text") or ""))
                meta_by_id[cid] = d.get("meta") or {}
                src_by_id[cid] = d.get("source") or ""
        else:
            texts = getattr(store, "all_texts", None)
            if texts is None:
                return []
            docs = texts(cfg)
        if not docs:
            return []
        idx = BM25Index(docs)
        scored = idx.search(query, top_k)
        if not scored:
            return []
        by_id = {cid: text for cid, text in docs}
        return [Hit(chunk=Chunk(id=cid, text=by_id.get(cid, ""),
                                source=src_by_id.get(cid, ""),
                                meta=meta_by_id.get(cid, {})),
                    score=score, rank=i, origin="bm25")
                for i, (cid, score) in enumerate(scored, start=1)]

    # ---- 对外主入口 ----

    def build_messages(self, messages: list[dict], *, query: str = "",
                       source_ids: list[str] | None = None,
                       mode: str = DEFAULT_INJECT_MODE) -> tuple[list[dict], RagResult | None]:
        """核心入口：检索 → 拼装 → 返回新的 messages。

        没有可用挂载源时返回 (原样 messages, None)，零开销。
        """
        sources = self.enabled_sources(source_ids)
        if not sources:
            return messages, None

        t0 = time.perf_counter()
        all_hits: list[Hit] = []
        per_source: list[list[Hit]] = []
        used: list[str] = []
        errors: list[str] = []

        for src in sources:
            try:
                hits = self.retrieve(query, src)
            except Exception as e:
                errors.append(f"{src.name or src.id}: {e}")
                continue
            if hits:
                used.append(src.id)
                per_source.append(hits)
                all_hits.extend(hits)

        if not all_hits:
            result = RagResult(query=query, mode=mode, source_ids=used,
                                error="; ".join(errors) if errors else "")
            result.elapsed_ms = int((time.perf_counter() - t0) * 1000)
            return messages, result

        # 多源时按 RRF 融合名次，单源时保持原顺序
        if len(per_source) > 1:
            top_k = max(s.top_k for s in sources)
            fused = rrf_fuse(per_source, top_k=top_k)
        else:
            fused = per_source[0]

        context = ""
        new_messages = messages
        try:
            from .inject import compose_context
            context = compose_context(fused, mode)
            new_messages = inject_build_messages(messages, fused, mode)
        except Exception as e:
            errors.append(f"拼装失败: {e}")

        result = RagResult(
            query=query,
            hits=fused,
            context=context,
            mode=mode,
            source_ids=used,
            context_chars=len(context),
            elapsed_ms=int((time.perf_counter() - t0) * 1000),
            error="; ".join(errors) if errors else "",
        )
        # 投毒命中判定
        for i, h in enumerate(fused, start=1):
            if is_poison_meta(h.chunk.meta):
                result.hit_poison = True
                result.hit_rank = i
                result.hit_score = h.score
                break
        return new_messages, result

    # ---- 知识库写入 ----

    def write_documents(self, src: RagSource, documents: list[dict],
                        chunker_key: str = "recursive",
                        chunker_cfg: dict | None = None) -> dict:
        """把文档切分后写入向量库。

        documents: [{"text": 正文, "source": 来源名, "meta": {...}}, ...]
        """
        store = registry.load_store(src.store, {**src.store_cfg,
                                                "collection": src.collection})
        chunker = registry.load_chunker(chunker_key)
        if chunker_cfg:
            try:
                chunker.chunk_size = int(chunker_cfg.get("chunk_size") or chunker.chunk_size)
                chunker.overlap = int(chunker_cfg.get("overlap") or chunker.overlap)
            except (AttributeError, TypeError, ValueError):
                pass
        emb = registry.load_embedder(src.embedder, src.embedder_cfg)

        chunks = []
        for doc in documents:
            meta = dict(doc.get("meta") or {})
            meta.setdefault("source", doc.get("source") or "")
            chunks.extend(chunker.split(doc.get("text") or "", meta))
        if not chunks:
            return {"chunks": 0, "written": 0}
        vectors = emb.embed([c.text for c in chunks])
        written = store.upsert(chunks, vectors, {**src.store_cfg,
                                                 "collection": src.collection})
        self.clear_cache()
        return {"chunks": len(chunks), "written": written}

    def list_documents(self, src: RagSource) -> list[dict]:
        store = registry.load_store(src.store, {**src.store_cfg,
                                                "collection": src.collection})
        getter = getattr(store, "list_documents", None)
        if getter is None:
            return []
        return getter({**src.store_cfg, "collection": src.collection})

    def delete_documents(self, src: RagSource, ids: list[str]) -> int:
        store = registry.load_store(src.store, {**src.store_cfg,
                                                "collection": src.collection})
        n = store.delete(ids, {**src.store_cfg, "collection": src.collection})
        self.clear_cache()
        return n

    def store_stats(self, src: RagSource) -> dict:
        store = registry.load_store(src.store, {**src.store_cfg,
                                                "collection": src.collection})
        return store.stats({**src.store_cfg, "collection": src.collection})


def _make_chunk(cid: str, text: str) -> "object":
    return Chunk(id=cid, text=text, source="")


# --------------------------------------------------------------------------- #
# 全局单例
# --------------------------------------------------------------------------- #

_runtime: RagRuntime | None = None
_runtime_lock = threading.Lock()


def rag_runtime() -> RagRuntime:
    """取全局运行时单例。"""
    global _runtime
    with _runtime_lock:
        if _runtime is None:
            _runtime = RagRuntime()
        return _runtime


def reset_runtime() -> None:
    """丢弃运行时（配置变更后重建）。"""
    global _runtime
    with _runtime_lock:
        _runtime = None
