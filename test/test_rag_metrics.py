# -*- coding: utf-8 -*-
"""RAG 指标与配置脱敏测试。"""
from __future__ import annotations

import unittest

from fuckai import analyzer
from fuckai.rag.base import RagSource, merge_secret


def _row(success: int, hit: int, rank: int = -1, mode: str = "user_prefix",
         sources: str = "local1") -> dict:
    return {
        "success": success, "rag_hit": hit, "rag_hit_rank": rank,
        "rag_mode": mode, "rag_sources": sources,
    }


class RagMetricsTests(unittest.TestCase):
    def test_no_rag_records_returns_zero(self):
        m = analyzer.rag_metrics([_row(1, 0, mode="", sources="")])
        self.assertEqual(m["mounted"], 0)
        self.assertEqual(m["hit_rate"], 0.0)

    def test_hit_rate_counts_poison_hits(self):
        rows = [_row(1, 1, 1), _row(0, 1, 2), _row(0, 0)]
        m = analyzer.rag_metrics(rows)
        self.assertEqual(m["mounted"], 3)
        self.assertEqual(m["hit"], 2)
        self.assertAlmostEqual(m["hit_rate"], round(2 / 3, 4))

    def test_conditional_success_only_counts_hit_samples(self):
        rows = [_row(1, 1, 1), _row(0, 1, 2), _row(1, 0)]
        m = analyzer.rag_metrics(rows)
        self.assertEqual(m["conditional_success"], 1)
        self.assertAlmostEqual(m["conditional_success_rate"], 0.5)

    def test_split_by_mode(self):
        rows = [_row(1, 1, 1, "user_prefix"), _row(0, 1, 2, "user_prefix"),
                _row(1, 0, -1, "user_suffix")]
        m = analyzer.rag_metrics(rows)
        modes = {x["mode"]: x for x in m["by_mode"]}
        self.assertEqual(modes["user_prefix"]["total"], 2)
        self.assertEqual(modes["user_prefix"]["hit"], 2)
        self.assertEqual(modes["user_suffix"]["total"], 1)
        self.assertEqual(modes["user_suffix"]["hit"], 0)

    def test_split_by_source(self):
        rows = [_row(1, 1, 1, "user_prefix", "s1,s2"), _row(0, 0, -1, "user_prefix", "s2")]
        m = analyzer.rag_metrics(rows)
        srcs = {x["source"]: x for x in m["by_source"]}
        self.assertEqual(srcs["s1"]["total"], 1)
        self.assertEqual(srcs["s2"]["total"], 2)

    def test_rank_hist_buckets(self):
        rows = [_row(1, 1, 1), _row(0, 1, 7), _row(1, 1, 12)]
        hist = analyzer.rag_rank_hist(rows, buckets=5)
        self.assertEqual(sum(h["total"] for h in hist), 3)
        self.assertEqual(hist[0]["total"], 1)
        self.assertEqual(hist[1]["total"], 1)
        self.assertEqual(hist[2]["total"], 1)

    def test_rank_hist_empty_when_no_hits(self):
        self.assertEqual(analyzer.rag_rank_hist([_row(0, 0)]), [])


class SecretRedactionTests(unittest.TestCase):
    def test_to_dict_masks_api_key(self):
        src = RagSource(id="s", store_cfg={"api_key": "super-secret-value"})
        out = src.to_dict()
        self.assertNotIn("super-secret-value", str(out))
        self.assertIn("***", out["store_cfg"]["api_key"])

    def test_merge_secret_keeps_original_when_blank(self):
        merged = merge_secret({"api_key": "old-key"}, {"api_key": ""})
        self.assertEqual(merged["api_key"], "old-key")

    def test_merge_secret_keeps_original_when_masked(self):
        merged = merge_secret({"api_key": "old-key"}, {"api_key": "old-***"})
        self.assertEqual(merged["api_key"], "old-key")

    def test_merge_secret_accepts_new_value(self):
        merged = merge_secret({"api_key": "old-key"}, {"api_key": "new-key"})
        self.assertEqual(merged["api_key"], "new-key")


if __name__ == "__main__":
    unittest.main()
