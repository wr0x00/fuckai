# -*- coding: utf-8 -*-
"""纯 Python BM25 —— 关键词检索通道。

刻意不引入 sklearn / scipy 等重依赖：项目整体是纯标准库实现的，
BM25 本身也不复杂，词频统计 + 逆文档频率 + 长度归一化就够了。

用法：

    idx = BM25Index()
    idx.build([(chunk_id, text), ...])
    hits = idx.search("退款 政策", top_k=5)
"""
from __future__ import annotations

import math
from collections import Counter

from .embedding import tokenize

K1 = 1.5     # 词频饱和参数
B = 0.75     # 长度归一化强度


class BM25Index:
    """针对一组文档片段的 BM25 索引。"""

    def __init__(self, docs: list[tuple[str, str]] | None = None):
        self.ids: list[str] = []
        self._tf: list[Counter] = []
        self._len: list[int] = []
        self._df: Counter = Counter()
        self._avg_len = 0.0
        self._idf: dict[str, float] = {}
        if docs:
            self.build(docs)

    def build(self, docs: list[tuple[str, str]]) -> None:
        """重建索引。docs 为 [(id, 文本), ...]。"""
        self.ids = []
        self._tf = []
        self._len = []
        self._df = Counter()
        total = 0
        for doc_id, text in docs:
            toks = tokenize(text)
            tf = Counter(toks)
            self.ids.append(doc_id)
            self._tf.append(tf)
            self._len.append(len(toks))
            total += len(toks)
            for t in tf:
                self._df[t] += 1
        n = len(self.ids)
        self._avg_len = (total / n) if n else 0.0
        self._idf = {}
        if n:
            for term, df in self._df.items():
                # 平滑的 IDF，保证非负
                self._idf[term] = math.log(1 + (n - df + 0.5) / (df + 0.5))

    def search(self, query: str, top_k: int = 5) -> list[tuple[str, float]]:
        """返回 [(doc_id, score), ...]，按分数降序。"""
        if not self.ids or not query:
            return []
        q_tokens = tokenize(query)
        if not q_tokens:
            return []
        scored: list[tuple[str, float]] = []
        for i, doc_id in enumerate(self.ids):
            tf = self._tf[i]
            dl = self._len[i]
            score = 0.0
            for term in q_tokens:
                f = tf.get(term, 0)
                if not f:
                    continue
                idf = self._idf.get(term, 0.0)
                denom = f + K1 * (1 - B + B * (dl / self._avg_len if self._avg_len else 1.0))
                score += idf * (f * (K1 + 1)) / (denom or 1.0)
            if score > 0:
                scored.append((doc_id, score))
        scored.sort(key=lambda x: (-x[1], x[0]))
        return scored[:max(1, top_k)]
