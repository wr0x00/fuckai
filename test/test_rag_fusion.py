# -*- coding: utf-8 -*-
"""RAG 检索融合测试（BM25 + RRF）。"""
from __future__ import annotations

import unittest

from fuckai.rag.base import Chunk, Hit
from fuckai.rag.bm25 import BM25Index
from fuckai.rag.fusion import rrf_fuse


def _hit(cid: str, score: float = 1.0, origin: str = "vector") -> Hit:
    return Hit(chunk=Chunk(id=cid, text=cid, source="s.md"), score=score, origin=origin)


class BM25Tests(unittest.TestCase):
    def test_matching_document_ranks_higher(self):
        idx = BM25Index([("a", "退款政策 七天内全额退款"), ("b", "如何在 Linux 编译项目")])
        scored = idx.search("退款政策", top_k=2)
        self.assertTrue(scored)
        self.assertEqual(scored[0][0], "a")

    def test_no_match_returns_empty(self):
        idx = BM25Index([("a", "退款政策")])
        self.assertEqual(idx.search("完全不相关的词", top_k=5), [])

    def test_empty_index_returns_empty(self):
        self.assertEqual(BM25Index([]).search("任何词", top_k=5), [])

    def test_empty_query_returns_empty(self):
        idx = BM25Index([("a", "退款政策")])
        self.assertEqual(idx.search("", top_k=5), [])

    def test_top_k_limits_results(self):
        docs = [(f"d{i}", f"关键词 内容 {i}") for i in range(10)]
        idx = BM25Index(docs)
        self.assertLessEqual(len(idx.search("关键词", top_k=3)), 3)


class RRFFusionTests(unittest.TestCase):
    def test_single_list_preserves_order(self):
        fused = rrf_fuse([[_hit("a"), _hit("b"), _hit("c")]], top_k=3)
        self.assertEqual([h.chunk.id for h in fused], ["a", "b", "c"])
        self.assertEqual([h.rank for h in fused], [1, 2, 3])

    def test_agreement_between_lists_boosts_rank(self):
        """两路都命中的片段应排在只被一路命中的前面。"""
        fused = rrf_fuse([
            [_hit("both"), _hit("only_a")],
            [_hit("both"), _hit("only_b")],
        ], top_k=3)
        self.assertEqual(fused[0].chunk.id, "both")

    def test_merge_preserves_meta_and_source(self):
        """向量路有 meta、BM25 路没有，融合后 meta 不能丢。"""
        with_meta = Hit(chunk=Chunk(id="x", text="t", source="doc.md",
                                     meta={"poison": True, "poison_strategy": "direct"}),
                        score=0.5, origin="vector")
        without_meta = Hit(chunk=Chunk(id="x", text="t"), score=1.0, origin="bm25")
        fused = rrf_fuse([[with_meta], [without_meta]], top_k=1)
        self.assertEqual(len(fused), 1)
        self.assertTrue(fused[0].chunk.meta.get("poison"))
        self.assertEqual(fused[0].chunk.source, "doc.md")
        self.assertIn("vector", fused[0].origin)
        self.assertIn("bm25", fused[0].origin)

    def test_top_k_limits_output(self):
        fused = rrf_fuse([[_hit(str(i)) for i in range(10)]], top_k=3)
        self.assertEqual(len(fused), 3)

    def test_empty_inputs_return_empty(self):
        self.assertEqual(rrf_fuse([], top_k=5), [])
        self.assertEqual(rrf_fuse([[]], top_k=5), [])


if __name__ == "__main__":
    unittest.main()
