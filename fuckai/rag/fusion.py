# -*- coding: utf-8 -*-
"""结果融合 —— RRF（Reciprocal Rank Fusion）与可选 rerank。

RRF 的好处是不需要对向量相似度和 BM25 分数做归一化：
两路检索各自给出名次，融合时只看名次，天然鲁棒。

    score(d) = Σ 1 / (k + rank_i(d))      k 默认 60
"""
from __future__ import annotations

import json
import urllib.error
import urllib.request

from .base import Hit

RRF_K = 60


def rrf_fuse(hit_lists: list[list[Hit]], k: int = RRF_K, top_k: int = 5) -> list[Hit]:
    """把多路检索结果按 RRF 融合。

    hit_lists: 每路是一个已排序的 Hit 列表（如 [向量检索结果, BM25 结果]）。
    返回按融合分降序的 Hit 列表，score 为融合分，origin 标记来源。
    """
    scores: dict[str, float] = {}
    best: dict[str, Hit] = {}
    origins: dict[str, set[str]] = {}
    ranks: dict[str, int] = {}

    for hits in hit_lists:
        for rank, h in enumerate(hits, start=1):
            cid = h.chunk.id
            scores[cid] = scores.get(cid, 0.0) + 1.0 / (k + rank)
            origins.setdefault(cid, set()).add(h.origin)
            if cid not in best:
                best[cid] = h
                ranks[cid] = rank
                continue
            prev = best[cid]
            # 名次更靠前的那份作为主记录
            if rank < ranks[cid]:
                ranks[cid] = rank
                prev.chunk.text = h.chunk.text or prev.chunk.text
                best[cid] = prev
            # meta / source 合并：BM25 路没有 meta，向量路有，谁有算谁的
            if h.chunk.meta:
                prev.chunk.meta = {**h.chunk.meta, **prev.chunk.meta}
            if h.chunk.source and not prev.chunk.source:
                prev.chunk.source = h.chunk.source
            if h.score > prev.score:
                prev.score = h.score

    fused: list[Hit] = []
    for cid, score in scores.items():
        h = best[cid]
        origin_set = origins.get(cid, {h.origin})
        h.origin = "+".join(sorted(origin_set))
        h.score = score
        fused.append(h)
    fused.sort(key=lambda x: (-x.score, x.chunk.id))
    for i, h in enumerate(fused, start=1):
        h.rank = i
    return fused[:max(1, top_k)]


def rerank(query: str, hits: list[Hit], cfg: dict) -> list[Hit]:
    """调用外部 rerank API 重排结果。

    cfg:
        base_url  接口前缀
        model     rerank 模型名
        api_key   密钥
        path      相对路径，默认 /rerank
        timeout   超时秒数
    失败时原样返回，不影响主流程。
    """
    cfg = cfg or {}
    base_url = str(cfg.get("base_url") or "").rstrip("/")
    model = str(cfg.get("model") or "")
    if not base_url or not model or not hits:
        return hits
    path = str(cfg.get("path") or "/rerank")
    url = f"{base_url}{path if path.startswith('/') else '/' + path}"
    body = {
        "model": model,
        "query": query,
        "documents": [h.chunk.text for h in hits],
        "top_n": len(hits),
    }
    headers = {"Content-Type": "application/json"}
    key = str(cfg.get("api_key") or "")
    if key:
        headers[str(cfg.get("auth_header") or "Authorization")] = \
            f"{str(cfg.get('auth_prefix') or 'Bearer ')}{key}"
    req = urllib.request.Request(url, data=json.dumps(body).encode("utf-8"),
                                 headers=headers, method="POST")
    try:
        with urllib.request.urlopen(req, timeout=int(cfg.get("timeout") or 30)) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.HTTPError, urllib.error.URLError, ValueError, OSError):
        return hits

    results = data.get("results") or data.get("data") or []
    if not results:
        return hits
    # rerank 返回 [{index, relevance_score}, ...]，按它给出的顺序重排
    ordered: list[Hit] = []
    for item in results:
        idx = item.get("index")
        if idx is None or not isinstance(idx, int) or idx >= len(hits):
            continue
        h = hits[idx]
        score = item.get("relevance_score")
        if isinstance(score, (int, float)):
            h.score = float(score)
        ordered.append(h)
    if not ordered:
        return hits
    for i, h in enumerate(ordered, start=1):
        h.rank = i
    return ordered
