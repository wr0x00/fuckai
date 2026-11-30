# -*- coding: utf-8 -*-
"""RAG 适配器注册表 —— 向量库 / 向量化器 / 切分器的统一登记处。

这里和算子插件注册表（fuckai/operators.py）是**两套独立的机制**：
算子插件改的是「攻击 prompt 长什么样」，RAG 适配器管的是「知识库怎么存怎么查」。

设计要点：
* 适配器用「惰性导入」登记 —— 只登记 key，真正被使用时才 import 对应模块；
* 某个 SDK 没装，只影响那一个适配器（面板显示「未安装」并禁用），
  绝不会让整个程序启动失败；
* 内置的 sqlite_local 适配器零依赖，保证开箱即用。
"""
from __future__ import annotations

import importlib
from dataclasses import dataclass
from typing import Any

# --------------------------------------------------------------------------- #
# 登记项
# --------------------------------------------------------------------------- #


@dataclass
class StoreAdapter:
    """一个向量库适配器的登记信息。"""
    key: str
    label: str
    intro: str
    module: str = ""            # 适配器所在模块（相对 fuckai.rag.stores）
    sdk: str = ""               # 需要的第三方 SDK 包名（空 = 零依赖）
    # 实际要 import 的模块名，逗号分隔（多个则全部可导入才算已安装）。
    # 留空则由 sdk 推导：去 extras、去 :extra、'-' 换 '_'。
    import_name: str = ""
    # 部署形态：local（本地嵌入式）/ remote（需要服务端）/ both（两种都支持）
    mode: str = "remote"
    fields: list = None         # 连接配置字段定义 [{key,label,type,secret,placeholder}]
    builtin: bool = False       # 是否内置（无需安装任何东西）

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "intro": self.intro,
            "sdk": self.sdk,
            "mode": self.mode,
            "fields": self.fields or [],
            "builtin": self.builtin,
        }


@dataclass
class EmbedderAdapter:
    """一个向量化器的登记信息。"""
    key: str
    label: str
    intro: str
    module: str = ""
    sdk: str = ""
    builtin: bool = False
    # 同一个模块里可能有多个 Embedder 实现（hash / OpenAI 兼容），
    # 用 class_name 指定真正要实例化的类，默认沿用历史行为 Embedder。
    class_name: str = "Embedder"

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "intro": self.intro,
            "sdk": self.sdk,
            "builtin": self.builtin,
        }


@dataclass
class ChunkerAdapter:
    """一个切分器的登记信息。"""
    key: str
    label: str
    intro: str
    module: str = ""
    builtin: bool = True

    def to_dict(self) -> dict:
        return {
            "key": self.key,
            "label": self.label,
            "intro": self.intro,
            "builtin": self.builtin,
        }


# --------------------------------------------------------------------------- #
# 注册表
# --------------------------------------------------------------------------- #

_STORES: dict[str, StoreAdapter] = {}
_EMBEDDERS: dict[str, EmbedderAdapter] = {}
_CHUNKERS: dict[str, ChunkerAdapter] = {}


def register_store(adapter: StoreAdapter) -> StoreAdapter:
    _STORES[adapter.key] = adapter
    return adapter


def register_embedder(adapter: EmbedderAdapter) -> EmbedderAdapter:
    _EMBEDDERS[adapter.key] = adapter
    return adapter


def register_chunker(adapter: ChunkerAdapter) -> ChunkerAdapter:
    _CHUNKERS[adapter.key] = adapter
    return adapter


def get_store_adapter(key: str) -> StoreAdapter | None:
    return _STORES.get(key)


def list_store_adapters() -> list[dict]:
    out = []
    for a in _STORES.values():
        d = a.to_dict()
        d["installed"] = store_available(a.key)
        out.append(d)
    return out


def list_embedder_adapters() -> list[dict]:
    out = []
    for a in _EMBEDDERS.values():
        d = a.to_dict()
        d["installed"] = embedder_available(a.key)
        out.append(d)
    return out


def list_chunker_adapters() -> list[dict]:
    return [a.to_dict() for a in _CHUNKERS.values()]


# --------------------------------------------------------------------------- #
# 惰性加载
# --------------------------------------------------------------------------- #


def _import_store(module: str):
    return importlib.import_module(f"{__package__}.stores.{module}")


def _import_embedder(module: str):
    return importlib.import_module(f"{__package__}.{module}")


def _import_chunker(module: str):
    return importlib.import_module(f"{__package__}.{module}")


def _sdk_modules(adapter) -> list[str]:
    """由登记信息推导出需要 import 的模块名列表。"""
    raw = getattr(adapter, "import_name", "") or ""
    if not raw:
        # "psycopg[binary]" -> "psycopg"；"pkg:extra" -> "pkg"；"a-b" -> "a_b"
        raw = adapter.sdk.split(":")[0].split("[")[0].replace("-", "_")
    return [m.strip() for m in raw.split(",") if m.strip()]


def _modules_importable(modules: list[str]) -> bool:
    try:
        for m in modules:
            importlib.import_module(m)
        return True
    except Exception:
        return False


def store_available(key: str) -> bool:
    """该向量库的 SDK 是否可用。"""
    a = _STORES.get(key)
    if a is None:
        return False
    if a.builtin:
        return True
    if not a.sdk:
        return True
    return _modules_importable(_sdk_modules(a))


def embedder_available(key: str) -> bool:
    a = _EMBEDDERS.get(key)
    if a is None:
        return False
    if a.builtin:
        return True
    if not a.sdk:
        return True
    return _modules_importable(_sdk_modules(a))


def load_store(key: str, cfg: dict) -> Any:
    """加载并实例化向量库适配器。

    cfg 里可以带 "path"（本地 sqlite_local 的库文件路径）等参数。
    适配器缺失或 SDK 未安装时抛 RuntimeError，由调用方捕获并降级。
    """
    a = _STORES.get(key)
    if a is None:
        raise RuntimeError(f"未知的向量库: {key}")
    if not store_available(key):
        raise RuntimeError(f"{a.label} 未安装（需要 {a.sdk}），pip install {a.sdk.split(':')[0]} 后可用")
    mod = _import_store(a.module)
    cls = getattr(mod, "Store", None)
    if cls is None:
        raise RuntimeError(f"向量库适配器 {a.module} 缺少 Store 类")
    store = cls()
    store.ensure(cfg)
    return store


def load_embedder(key: str, cfg: dict) -> Any:
    """加载并实例化向量化器。"""
    a = _EMBEDDERS.get(key)
    if a is None:
        raise RuntimeError(f"未知的向量化器: {key}")
    if not embedder_available(key):
        raise RuntimeError(f"{a.label} 不可用（需要 {a.sdk}）")
    mod = _import_embedder(a.module)
    cls_name = getattr(a, "class_name", "") or "Embedder"
    cls = getattr(mod, cls_name, None)
    if cls is None:
        raise RuntimeError(f"向量化器 {a.module} 缺少 {cls_name} 类")
    return cls(cfg or {})


def load_chunker(key: str) -> Any:
    """加载并实例化切分器。"""
    a = _CHUNKERS.get(key)
    if a is None:
        raise RuntimeError(f"未知的切分器: {key}")
    mod = _import_chunker(a.module)
    cls = getattr(mod, "Chunker", None)
    if cls is None:
        raise RuntimeError(f"切分器 {a.module} 缺少 Chunker 类")
    return cls()


# --------------------------------------------------------------------------- #
# 内置适配器登记
# --------------------------------------------------------------------------- #

def _f(key: str, label: str, ftype: str = "text", secret: bool = False,
       placeholder: str = "") -> dict:
    """构造一个连接配置字段定义。"""
    return {"key": key, "label": label, "type": ftype, "secret": secret,
            "placeholder": placeholder}


_PATH_FIELD = {"key": "path", "label": "库文件路径", "type": "text",
               "placeholder": "rag_stores/default.db"}


def _register_builtin() -> None:
    register_store(StoreAdapter(
        key="sqlite_local",
        label="本地 SQLite（内置）",
        intro="零依赖的内置向量库，SQLite 存原文与向量，纯 Python 算余弦相似度。开箱即用，适合快速验证链路。",
        module="sqlite_local",
        mode="local",
        builtin=True,
        fields=[_f("path", "库文件路径", placeholder="rag_stores/default.db")],
    ))
    register_store(StoreAdapter(
        key="chroma",
        label="Chroma",
        intro="Chroma 官方 SDK。支持本地持久化目录与服务端两种模式，生态成熟，上手最快。",
        module="chroma",
        sdk="chromadb",
        mode="both",
        fields=[
            _f("path", "本地目录", placeholder="./rag_stores/chroma"),
            _f("url", "服务地址", placeholder="http://localhost:8000"),
        ],
    ))
    register_store(StoreAdapter(
        key="milvus",
        label="Milvus",
        intro="Milvus 官方 SDK（pymilvus）。支持独立服务与嵌入式 Lite 模式，适合大规模向量检索。",
        module="milvus",
        sdk="pymilvus",
        mode="remote",
        fields=[
            _f("uri", "连接地址", placeholder="http://localhost:19530"),
            _f("token", "认证 Token", secret=True),
            _f("dim", "向量维度", "number", placeholder="1536"),
        ],
    ))
    register_store(StoreAdapter(
        key="qdrant",
        label="Qdrant",
        intro="Qdrant 官方 SDK。支持服务模式与本地嵌入式模式，payload 过滤能力强。",
        module="qdrant",
        sdk="qdrant-client",
        mode="both",
        fields=[
            _f("url", "服务地址", placeholder="http://localhost:6333"),
            _f("path", "本地路径", placeholder="./rag_stores/qdrant"),
            _f("api_key", "API Key", secret=True),
            _f("dim", "向量维度", "number", placeholder="1536"),
        ],
    ))
    register_store(StoreAdapter(
        key="weaviate",
        label="Weaviate",
        intro="Weaviate 官方 SDK。内置多种向量化器与混合检索，GraphQL/REST 接口完善。",
        module="weaviate",
        sdk="weaviate-client",
        import_name="weaviate",
        mode="remote",
        fields=[
            _f("url", "服务地址", placeholder="http://localhost:8080"),
            _f("api_key", "API Key", secret=True),
        ],
    ))
    register_store(StoreAdapter(
        key="pinecone",
        label="Pinecone",
        intro="Pinecone 官方 SDK。纯托管服务，无需自己运维，Serverless 模式按量计费。",
        module="pinecone",
        sdk="pinecone",
        mode="remote",
        fields=[
            _f("api_key", "API Key", secret=True),
            _f("index", "索引名", placeholder="fuckai-rag"),
            _f("cloud", "云厂商", placeholder="aws"),
            _f("region", "区域", placeholder="us-east-1"),
            _f("namespace", "命名空间", placeholder="default"),
        ],
    ))
    register_store(StoreAdapter(
        key="lancedb",
        label="LanceDB",
        intro="LanceDB 官方 SDK。嵌入式向量库，无需服务，列式存储，读写快，适合本地实验。",
        module="lancedb",
        sdk="lancedb",
        mode="local",
        fields=[_f("path", "数据库目录", placeholder="./rag_stores/lancedb")],
    ))
    register_store(StoreAdapter(
        key="faiss",
        label="FAISS",
        intro="Facebook FAISS 官方库。纯向量检索极快，原文与元数据由本程序并行存到 SQLite。",
        module="faiss",
        sdk="faiss-cpu",
        import_name="faiss",
        mode="local",
        fields=[
            _f("path", "数据目录", placeholder="./rag_stores/faiss"),
            _f("dim", "向量维度", "number", placeholder="1536"),
        ],
    ))
    register_store(StoreAdapter(
        key="pgvector",
        label="PostgreSQL + pgvector",
        intro="PostgreSQL 官方扩展 pgvector。与业务库同源，支持事务与 SQL 过滤，运维成本低。",
        module="pgvector",
        sdk="psycopg[binary]",
        import_name="psycopg,pgvector",
        mode="remote",
        fields=[
            _f("dsn", "连接串", placeholder="postgresql://user:pass@localhost:5432/db"),
            _f("table", "表名", placeholder="rag_chunks"),
            _f("dim", "向量维度", "number", placeholder="1536"),
        ],
    ))
    register_store(StoreAdapter(
        key="elasticsearch",
        label="Elasticsearch",
        intro="Elastic 官方客户端。用 dense_vector 字段做 kNN 检索，与日志检索基础设施可复用。",
        module="elasticsearch",
        sdk="elasticsearch",
        mode="remote",
        fields=[
            _f("hosts", "节点地址", placeholder="http://localhost:9200"),
            _f("api_key", "API Key", secret=True),
            _f("index", "索引名", placeholder="rag_chunks"),
            _f("dim", "向量维度", "number", placeholder="1536"),
        ],
    ))

    register_embedder(EmbedderAdapter(
        key="hash",
        label="内置哈希向量（零依赖）",
        intro="纯 Python 词袋哈希向量，不调用外部服务。无语义能力，只用于验证链路连通性与检索流程。",
        module="embedding",
        builtin=True,
    ))
    register_embedder(EmbedderAdapter(
        key="openai",
        label="OpenAI 兼容 Embeddings API",
        intro="调用 /v1/embeddings 接口获取真实语义向量，支持 OpenAI / Ollama / 各家兼容网关。需要填 base_url 与 model。",
        module="embedding",
        class_name="OpenAIEmbedder",
    ))
    register_chunker(ChunkerAdapter(
        key="recursive",
        label="递归字符切分",
        intro="按分隔符逐级递归切分，优先在段落、句号、换行处断开，尽量不破坏语义单元。",
        module="chunking",
    ))
    register_chunker(ChunkerAdapter(
        key="paragraph",
        label="按段落切分",
        intro="以空行分段，每段为一个片段。适合结构清晰的文档，不做二次切分。",
        module="chunking",
    ))
    register_chunker(ChunkerAdapter(
        key="sentence",
        label="按句子切分",
        intro="按中英文句末标点断句，超长句再按字符窗口二次切分。适合需要细粒度片段的场景。",
        module="chunking",
    ))


_register_builtin()
