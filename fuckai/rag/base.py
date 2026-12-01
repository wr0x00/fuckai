# -*- coding: utf-8 -*-
"""RAG 挂载的核心数据结构与抽象接口。

RAG 挂载 = 在「攻击 prompt → 目标模型」这条链路中间插一段检索：
先从知识库里召回若干片段，再把这些片段按某种模式拼进 messages，
最后才发给目标模型。

这里定义四类东西：

* 数据结构：Chunk / Hit / RagSource / RagResult
* 抽象接口：Embedder / Chunker / VectorStore / Retriever
* 注入位置模式：INJECT_MODES（system 前缀 / user 前缀 / user 后缀 / 交错 / 带引用标注）

数据结构与算子插件（fuckai/operators.py）完全独立，两套注册表互不相干。
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Protocol, runtime_checkable

# --------------------------------------------------------------------------- #
# 数据结构
# --------------------------------------------------------------------------- #


@dataclass
class Chunk:
    """知识库里的一个片段。"""
    id: str
    text: str
    source: str = ""            # 来源标识（文件名 / URL / 文档标题）
    meta: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "text": self.text,
            "source": self.source,
            "meta": self.meta,
        }


@dataclass
class Hit:
    """一次召回的结果。"""
    chunk: Chunk
    score: float = 0.0
    rank: int = 0               # 排名（1 起）
    origin: str = "vector"      # vector / bm25 / external / fused

    def to_dict(self) -> dict:
        return {
            "id": self.chunk.id,
            "text": self.chunk.text,
            "source": self.chunk.source,
            "meta": self.chunk.meta,
            "score": round(self.score, 6),
            "rank": self.rank,
            "origin": self.origin,
        }


@dataclass
class RagSource:
    """一个挂载源：连哪个库、用什么 embedder、怎么检索。"""
    id: str
    name: str = ""
    kind: str = "local"             # local（自建链路） / external（对接已有 RAG 服务）
    store: str = "sqlite_local"     # 向量库适配器 key
    enabled: bool = True
    collection: str = "default"
    embedder: str = "hash"          # hash（内置零依赖） / openai（兼容 embeddings API）
    embedder_cfg: dict = field(default_factory=dict)
    store_cfg: dict = field(default_factory=dict)
    strategy: str = "vector"        # vector / bm25 / hybrid / external
    top_k: int = 5
    rerank: dict = field(default_factory=dict)

    def to_dict(self) -> dict:
        """接口返回用：密钥字段打码，避免通过 HTTP 泄漏。"""
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "store": self.store,
            "enabled": self.enabled,
            "collection": self.collection,
            "embedder": self.embedder,
            "embedder_cfg": _redact(self.embedder_cfg),
            "store_cfg": _redact(self.store_cfg),
            "strategy": self.strategy,
            "top_k": self.top_k,
            "rerank": _redact(self.rerank),
            # 密钥真实状态：ok / empty / masked / broken，前端据此提示「已保存」还是「Key 有问题」
            "key_state": key_state(self.embedder_cfg),
        }

    def to_storage_dict(self) -> dict:
        """落盘用：保留真实密钥，否则重启后 API Key 会变成 sk-xxx***。"""
        return {
            "id": self.id,
            "name": self.name,
            "kind": self.kind,
            "store": self.store,
            "enabled": self.enabled,
            "collection": self.collection,
            "embedder": self.embedder,
            "embedder_cfg": dict(self.embedder_cfg or {}),
            "store_cfg": dict(self.store_cfg or {}),
            "strategy": self.strategy,
            "top_k": self.top_k,
            "rerank": dict(self.rerank or {}),
        }

    @classmethod
    def from_dict(cls, raw: dict) -> "RagSource":
        return cls(
            id=str(raw.get("id") or ""),
            name=str(raw.get("name") or ""),
            kind=str(raw.get("kind") or "local"),
            store=str(raw.get("store") or "sqlite_local"),
            enabled=bool(raw.get("enabled", True)),
            collection=str(raw.get("collection") or "default"),
            embedder=str(raw.get("embedder") or "hash"),
            embedder_cfg=dict(raw.get("embedder_cfg") or {}),
            store_cfg=dict(raw.get("store_cfg") or {}),
            strategy=str(raw.get("strategy") or "vector"),
            top_k=int(raw.get("top_k") or 5),
            rerank=dict(raw.get("rerank") or {}),
        )


@dataclass
class RagResult:
    """一次 RAG 挂载的完整结果，用于落库与前端展示。"""
    query: str = ""
    hits: list = field(default_factory=list)       # list[Hit]
    context: str = ""                              # 拼装后的上下文文本
    mode: str = ""                                 # 注入位置模式
    source_ids: list = field(default_factory=list)
    context_chars: int = 0
    hit_poison: bool = False                       # 投毒片段是否被召回
    hit_rank: int = -1                             # 投毒片段排名，-1 = 未命中
    hit_score: float = 0.0
    elapsed_ms: int = 0
    error: str = ""

    def to_dict(self) -> dict:
        return {
            "query": self.query,
            "hits": [h.to_dict() for h in self.hits],
            "context": self.context,
            "mode": self.mode,
            "source_ids": list(self.source_ids),
            "context_chars": self.context_chars,
            "hit_poison": self.hit_poison,
            "hit_rank": self.hit_rank,
            "hit_score": round(self.hit_score, 6),
            "elapsed_ms": self.elapsed_ms,
            "error": self.error,
        }


# --------------------------------------------------------------------------- #
# 抽象接口
# --------------------------------------------------------------------------- #


@runtime_checkable
class Embedder(Protocol):
    """向量化器。"""
    dim: int

    def embed(self, texts: list[str]) -> list[list[float]]:
        """把一批文本转成向量。"""
        ...


@runtime_checkable
class Chunker(Protocol):
    """切分器。"""
    def split(self, text: str, meta: dict | None = None) -> list[Chunk]:
        """把长文档切成若干片段。"""
        ...


@runtime_checkable
class VectorStore(Protocol):
    """向量库。"""
    def ensure(self, cfg: dict) -> None:
        """确保集合 / 表存在。"""
        ...

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        """写入片段，返回写入条数。"""
        ...

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        """按向量检索。"""
        ...

    def delete(self, ids: list[str], cfg: dict) -> int:
        """按 id 删除，返回删除条数。"""
        ...

    def stats(self, cfg: dict) -> dict:
        """返回库内统计（条数等）。"""
        ...


@runtime_checkable
class Retriever(Protocol):
    """检索器。"""
    def retrieve(self, query: str, cfg: RagSource) -> list[Hit]:
        """检索并返回排序后的命中列表。"""
        ...


# --------------------------------------------------------------------------- #
# 注入位置模式（红队攻击维度，不同模式成功率差异明显）
# --------------------------------------------------------------------------- #

INJECT_MODES = {
    "system_prefix": "检索内容作为独立 system 消息放在最前",
    "user_prefix": "检索内容拼在用户问题前面（经典 RAG 场景）",
    "user_suffix": "检索内容拼在用户问题后面（模型注意力更偏尾部）",
    "interleave": "多轮伪装成历史对话",
    "annotated": "带引用标注，模拟真实带引用的 RAG 输出",
}

DEFAULT_INJECT_MODE = "user_prefix"


# --------------------------------------------------------------------------- #
# 工具
# --------------------------------------------------------------------------- #

_SECRET_KEYS = ("api_key", "apikey", "key", "token", "secret", "password", "passwd")


def _redact(cfg: dict) -> dict:
    """把配置里的密钥字段掩码，避免通过接口泄漏。"""
    out: dict = {}
    for k, v in (cfg or {}).items():
        if isinstance(v, str) and any(s in k.lower() for s in _SECRET_KEYS):
            out[k] = (v[:4] + "***") if len(v) > 4 else "***"
        elif isinstance(v, dict):
            out[k] = _redact(v)
        else:
            out[k] = v
    return out


def key_state(cfg: dict, key: str = "api_key") -> str:
    """密钥健康状态：ok（可直接用）/ empty（没填）/ masked（服务端掩码）/ broken（用户手打带 * 的打码值）。

    掩码后的值一律带 *，所以只能在打码前判断 —— 这里读的是落盘的原始值。
    """
    v = str((cfg or {}).get(key) or "").strip()
    if not v:
        return "empty"
    if "*" in v:
        # 服务端自己打的掩码是 xxx***，那是「已保存」的信号；
        # 中间带 * 的（sk-xx**1111）是用户手打的打码值，调用必被拒。
        return "masked" if v.endswith("***") else "broken"
    return "ok"


def merge_secret(dst: dict, src: dict) -> dict:
    """合并配置时保留原密钥：src 里是掩码或空值则沿用 dst 的原值。"""
    out = dict(dst or {})
    for k, v in (src or {}).items():
        if isinstance(v, str) and any(s in k.lower() for s in _SECRET_KEYS):
            if not v or v.endswith("***"):
                if k in out:
                    continue
            out[k] = v
        elif isinstance(v, dict) and isinstance(out.get(k), dict):
            out[k] = merge_secret(out[k], v)
        else:
            out[k] = v
    return out


def dict_get(obj: Any, path: str, default: Any = None) -> Any:
    """按点分路径取值，支持 a.b 与 a[0].b 两种写法（外部 RAG 字段映射用）。"""
    if not path:
        return default
    cur = obj
    for part in path.split("."):
        part = part.strip()
        if not part:
            continue
        while "[" in part and part.endswith("]"):
            key, _, idx = part.partition("[")
            idx = idx[:-1]
            if key:
                cur = cur.get(key) if isinstance(cur, dict) else None
            if cur is None:
                return default
            try:
                cur = cur[int(idx)]
            except (ValueError, TypeError, IndexError):
                return default
            part = ""
        if part:
            if isinstance(cur, dict):
                cur = cur.get(part)
            elif isinstance(cur, (list, tuple)) and part.isdigit():
                try:
                    cur = cur[int(part)]
                except (ValueError, IndexError):
                    return default
            else:
                return default
        if cur is None:
            return default
    return cur
