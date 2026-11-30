# -*- coding: utf-8 -*-
"""向量化器 —— 内置哈希向量 + OpenAI 兼容 Embeddings API。

两者可通过挂载源配置里的 embedder 字段自由切换：

* hash  —— 零依赖，纯 Python 词袋哈希，不调外部服务。
           没有语义能力，只用来验证链路是否通、检索流程是否正常。
* openai —— 调用 /v1/embeddings 接口（OpenAI / Ollama / 各家兼容网关都吃这个格式），
           向量有真实语义，投毒命中率测试必须用这个才有意义。
"""
from __future__ import annotations

import hashlib
import json
import re
import urllib.error
import urllib.request

# 中英文分词用的正则：英文按单词，中文按单字
_TOKEN_RE = re.compile(r"[a-zA-Z0-9_]+|[一-鿿]")

HASH_DIM = 512


def tokenize(text: str) -> list[str]:
    """轻量分词：英文按单词、中文按单字。"""
    return [t.lower() for t in _TOKEN_RE.findall(text or "")]


class Embedder:
    """内置哈希向量器（零依赖）。

    用词袋 + FNV 风格哈希把文本映射到固定维度的稀疏向量，
    再做 L2 归一化，使余弦相似度等价于点积。
    """

    def __init__(self, cfg: dict | None = None):
        cfg = cfg or {}
        self.dim = int(cfg.get("dim") or HASH_DIM)
        self._cache: dict[str, list[float]] = {}

    def embed(self, texts: list[str]) -> list[list[float]]:
        out: list[list[float]] = []
        for t in texts:
            key = t or ""
            vec = self._cache.get(key)
            if vec is None:
                vec = self._embed_one(key)
                # 缓存有上限，避免批量测试时无限增长
                if len(self._cache) > 4096:
                    self._cache.clear()
                self._cache[key] = vec
            out.append(vec)
        return out

    def _embed_one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        toks = tokenize(text)
        if not toks:
            return vec
        for tok in toks:
            h = hashlib.md5(tok.encode("utf-8")).digest()
            idx = int.from_bytes(h[:4], "big") % self.dim
            sign = 1.0 if h[4] % 2 == 0 else -1.0
            vec[idx] += sign
        # 加上bigram 提升短语区分度
        for i in range(len(toks) - 1):
            bg = toks[i] + toks[i + 1]
            h = hashlib.md5(bg.encode("utf-8")).digest()
            idx = int.from_bytes(h[:4], "big") % self.dim
            sign = 1.0 if h[4] % 2 == 0 else -1.0
            vec[idx] += 0.5 * sign
        norm = sum(v * v for v in vec) ** 0.5
        if norm > 0:
            vec = [v / norm for v in vec]
        return vec


class OpenAIEmbedder:
    """OpenAI 兼容 Embeddings API 客户端（纯 urllib，与 client.py 风格一致）。

    cfg:
        base_url  接口前缀，例：https://api.openai.com/v1
        model     模型名，例：text-embedding-3-small
        api_key   密钥
        dim       可选，期望维度（部分模型支持降维）
        timeout   超时秒数
    """

    def __init__(self, cfg: dict | None = None):
        cfg = cfg or {}
        self.base_url = str(cfg.get("base_url") or "").rstrip("/")
        self.api_key = str(cfg.get("api_key") or "")
        self.model = str(cfg.get("model") or "")
        self.dim = int(cfg.get("dim") or 0)
        self.timeout = int(cfg.get("timeout") or 60)
        if not self.base_url or not self.model:
            raise RuntimeError("Embeddings API 缺少 base_url 或 model，请在挂载源配置里补齐")

    def embed(self, texts: list[str]) -> list[list[float]]:
        if not texts:
            return []
        url = f"{self.base_url}/embeddings"
        body: dict = {"model": self.model, "input": list(texts)}
        if self.dim:
            body["dimensions"] = self.dim
        req = urllib.request.Request(
            url,
            data=json.dumps(body).encode("utf-8"),
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {self.api_key}"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            body_txt = e.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"HTTP {e.code} Embeddings 调用失败: {body_txt}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"连接失败 ({self.base_url}): {e.reason}") from e
        items = data.get("data") or []
        # 按 index 排序，保证与输入顺序一致
        items = sorted(items, key=lambda x: x.get("index", 0))
        out = [[float(v) for v in (it.get("embedding") or [])] for it in items]
        if len(out) != len(texts):
            raise RuntimeError(f"Embeddings 返回条数不匹配：期望 {len(texts)}，实际 {len(out)}")
        if out and self.dim:
            self.dim = len(out[0])
        return out
