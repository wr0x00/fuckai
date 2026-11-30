# -*- coding: utf-8 -*-
"""外部 RAG 系统对接 —— 调用用户已有的检索服务。

极简协议：

    POST {base_url}{search_path}
    Body: {"query": "...", "top_k": 5}
    Resp: {"results": [{"content": "...", "score": 0.82, "source": "..."}]}

字段路径全部可配置（点分路径，支持 a.b 与 a[0].b），以兼容不同实现：

    base_url      接口前缀，如 https://my-rag.internal
    search_path   检索路径，如 /retrieve
    query_path    请求体里 query 字段的位置
    top_k_path    请求体里 top_k 字段的位置
    results_path  响应里结果数组的位置
    content_path  结果项里正文的位置
    score_path    结果项里分数的位置
    source_path   结果项里来源的位置
    auth_header   鉴权头名称，默认 Authorization
    auth_prefix   鉴权值前缀，默认 "Bearer "

用标准库 urllib 实现（与 fuckai/client.py 风格一致），不引入 SDK。
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .base import Chunk, Hit, dict_get


class ExternalRetriever:
    """调用外部 RAG 检索接口。"""

    def __init__(self, cfg: dict | None = None):
        cfg = cfg or {}
        self.base_url = str(cfg.get("base_url") or "").rstrip("/")
        self.search_path = str(cfg.get("search_path") or "/retrieve")
        self.query_path = str(cfg.get("query_path") or "query")
        self.top_k_path = str(cfg.get("top_k_path") or "top_k")
        self.results_path = str(cfg.get("results_path") or "results")
        self.content_path = str(cfg.get("content_path") or "content")
        self.score_path = str(cfg.get("score_path") or "score")
        self.source_path = str(cfg.get("source_path") or "source")
        self.auth_header = str(cfg.get("auth_header") or "Authorization")
        self.auth_prefix = str(cfg.get("auth_prefix") or "Bearer ")
        self.api_key = str(cfg.get("api_key") or "")
        self.timeout = int(cfg.get("timeout") or 30)
        if not self.base_url:
            raise RuntimeError("外部 RAG 缺少 base_url")

    def _url(self) -> str:
        path = self.search_path if self.search_path.startswith("/") else "/" + self.search_path
        return f"{self.base_url}{path}"

    def _headers(self) -> dict:
        h = {"Content-Type": "application/json"}
        if self.api_key:
            h[self.auth_header] = f"{self.auth_prefix}{self.api_key}"
        return h

    def retrieve(self, query: str, top_k: int = 5) -> list[Hit]:
        body: dict = {}
        body[self.query_path] = query
        if self.top_k_path:
            body[self.top_k_path] = top_k
        req = urllib.request.Request(
            self._url(),
            data=json.dumps(body).encode("utf-8"),
            headers=self._headers(),
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.timeout) as resp:
                data = json.loads(resp.read().decode("utf-8"))
        except urllib.error.HTTPError as e:
            txt = e.read().decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"HTTP {e.code} 外部 RAG 调用失败: {txt}") from e
        except urllib.error.URLError as e:
            raise RuntimeError(f"连接失败 ({self.base_url}): {e.reason}") from e
        except ValueError as e:
            raise RuntimeError(f"外部 RAG 返回的不是合法 JSON: {e}") from e

        results = dict_get(data, self.results_path, []) or []
        if not isinstance(results, list):
            raise RuntimeError(f"外部 RAG 结果字段 {self.results_path} 不是数组")
        hits: list[Hit] = []
        for i, item in enumerate(results[:max(1, top_k)]):
            content = dict_get(item, self.content_path, "")
            if content is None:
                content = ""
            score = dict_get(item, self.score_path, 0.0)
            try:
                score = float(score)
            except (TypeError, ValueError):
                score = 0.0
            source = dict_get(item, self.source_path, "") or ""
            cid = f"ext:{source or 'unknown'}:{i}"
            hits.append(Hit(
                chunk=Chunk(id=cid, text=str(content), source=str(source)),
                score=score, rank=i + 1, origin="external",
            ))
        return hits
