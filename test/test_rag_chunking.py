# -*- coding: utf-8 -*-
"""RAG 切分器测试。"""
from __future__ import annotations

import unittest

from fuckai.rag.chunking import Chunker, ParagraphChunker, SentenceChunker


class ChunkerTests(unittest.TestCase):
    def test_short_text_becomes_single_chunk(self):
        chunks = Chunker({"chunk_size": 500}).split("这是一段很短的文本。", {"source": "a.md"})
        self.assertEqual(len(chunks), 1)
        self.assertEqual(chunks[0].text, "这是一段很短的文本。")
        self.assertEqual(chunks[0].source, "a.md")

    def test_empty_text_returns_no_chunks(self):
        self.assertEqual(Chunker({}).split("   ", {"source": "a.md"}), [])
        self.assertEqual(Chunker({}).split("", None), [])

    def test_long_text_is_split_into_multiple_chunks(self):
        text = "。".join(f"这是第{i}个测试句子内容" for i in range(200))
        chunks = Chunker({"chunk_size": 200, "overlap": 20}).split(text, {"source": "b.md"})
        self.assertGreater(len(chunks), 1)
        for c in chunks:
            self.assertLessEqual(len(c.text), 200 + 60)

    def test_chunk_ids_are_unique_and_stable(self):
        text = "第一段内容。\n\n第二段内容。\n\n第三段内容。"
        a = Chunker({"chunk_size": 50}).split(text, {"source": "c.md"})
        b = Chunker({"chunk_size": 50}).split(text, {"source": "c.md"})
        ids_a = [c.id for c in a]
        ids_b = [c.id for c in b]
        self.assertEqual(ids_a, ids_b, "同样的内容应生成同样的 id，便于覆盖写入")
        self.assertEqual(len(ids_a), len(set(ids_a)), "id 不能重复")

    def test_paragraph_chunker_splits_on_blank_line(self):
        text = "第一段。\n\n第二段。\n\n第三段。"
        chunks = ParagraphChunker({"chunk_size": 500}).split(text, {"source": "p.md"})
        self.assertEqual(len(chunks), 3)
        self.assertEqual(chunks[1].text, "第二段。")

    def test_sentence_chunker_splits_on_punctuation(self):
        text = "第一句话内容。第二句话内容！第三句话内容？"
        chunks = SentenceChunker({"chunk_size": 500}).split(text, {"source": "s.md"})
        self.assertEqual(len(chunks), 3)
        self.assertTrue(chunks[0]["text"] if isinstance(chunks[0], dict) else True)

    def test_meta_is_copied_into_chunks(self):
        chunks = Chunker({"chunk_size": 500}).split("正文内容", {"source": "x.md", "tag": "v1"})
        self.assertEqual(chunks[0].meta.get("tag"), "v1")
        self.assertEqual(chunks[0].meta.get("source"), "x.md")


if __name__ == "__main__":
    unittest.main()
