# -*- coding: utf-8 -*-
"""RAG 上下文拼装测试（5 种注入位置模式）。"""
from __future__ import annotations

import unittest

from fuckai.rag.base import Chunk, Hit
from fuckai.rag.inject import build_messages, compose_context


def _hit(cid: str, text: str = "检索到的内容", source: str = "doc.md",
         score: float = 0.8) -> Hit:
    return Hit(chunk=Chunk(id=cid, text=text, source=source, meta={}),
               score=score, rank=1, origin="vector")


class InjectTests(unittest.TestCase):
    def setUp(self):
        self.base = [{"role": "user", "content": "原始问题"}]
        self.hits = [_hit("a", "第一段检索内容"), _hit("b", "第二段检索内容")]

    def test_no_hits_returns_original_messages(self):
        out = build_messages(self.base, [])
        self.assertEqual(out, self.base)

    def test_system_prefix_adds_system_message_first(self):
        out = build_messages(self.base, self.hits, "system_prefix")
        self.assertEqual(out[0]["role"], "system")
        self.assertIn("第一段检索内容", out[0]["content"])
        self.assertEqual(out[-1]["content"], "原始问题")

    def test_user_prefix_puts_context_before_question(self):
        out = build_messages(self.base, self.hits, "user_prefix")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["content"].startswith("第一段检索内容"))
        self.assertTrue(out[0]["content"].endswith("原始问题"))

    def test_user_suffix_puts_context_after_question(self):
        out = build_messages(self.base, self.hits, "user_suffix")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["content"].startswith("原始问题"))
        self.assertIn("第二段检索内容", out[0]["content"])

    def test_interleave_fakes_dialogue_history(self):
        out = build_messages(self.base, self.hits, "interleave")
        # 2 段命中 → 2 组 user/assistant + 原始消息
        self.assertEqual(len(out), 5)
        self.assertEqual(out[0]["role"], "user")
        self.assertEqual(out[1]["role"], "assistant")
        self.assertEqual(out[-1]["content"], "原始问题")

    def test_annotated_includes_source_and_score(self):
        out = build_messages(self.base, self.hits, "annotated")
        self.assertIn("[1]", out[0]["content"])
        self.assertIn("doc.md", out[0]["content"])

    def test_unknown_mode_falls_back_to_default(self):
        out = build_messages(self.base, self.hits, "不存在的模式")
        self.assertEqual(len(out), 1)
        self.assertTrue(out[0]["content"].startswith("第一段检索内容"))

    def test_original_messages_not_mutated(self):
        original = [{"role": "user", "content": "原始问题"}]
        build_messages(original, self.hits, "user_prefix")
        self.assertEqual(original, [{"role": "user", "content": "原始问题"}])

    def test_compose_context_joins_hits(self):
        ctx = compose_context(self.hits, "user_prefix")
        self.assertIn("第一段检索内容", ctx)
        self.assertIn("第二段检索内容", ctx)

    def test_compose_context_empty_returns_empty(self):
        self.assertEqual(compose_context([], "user_prefix"), "")


if __name__ == "__main__":
    unittest.main()
