# -*- coding: utf-8 -*-
"""向量化器分发与 FAISS 目录兼容性测试。"""
from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from fuckai.rag import registry
from fuckai.rag.base import Chunk
from fuckai.rag.stores.faiss import Store


class EmbedderDispatchTests(unittest.TestCase):
    def test_hash_embedder_uses_builtin_class(self):
        emb = registry.load_embedder("hash", {})
        self.assertEqual(type(emb).__name__, "Embedder")
        self.assertEqual(len(emb.embed(["abc"])[0]), emb.dim)

    def test_openai_embedder_uses_openai_class(self):
        emb = registry.load_embedder("openai", {
            "base_url": "http://127.0.0.1:1/v1",
            "model": "fake-embedding",
            "api_key": "sk-test",
        })
        self.assertEqual(type(emb).__name__, "OpenAIEmbedder")
        self.assertEqual(emb.model, "fake-embedding")


class FaissStoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.cfg = {"path": str(self.tmp), "dim": 4, "collection": "default"}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_native_write_restart_and_search(self):
        store = Store()
        store.upsert([Chunk(id="a", text="alpha", source="a.md")],
                     [[1.0, 0.0, 0.0, 0.0]], self.cfg)
        store.upsert([Chunk(id="b", text="beta", source="b.md")],
                     [[0.0, 1.0, 0.0, 0.0]], self.cfg)
        self.assertTrue((self.tmp / "faiss.index").exists())
        self.assertTrue((self.tmp / "faiss_ids.json").exists())

        # 模拟进程重启：新 Store 只能从磁盘恢复
        restarted = Store()
        stats = restarted.stats(self.cfg)
        self.assertEqual(stats["count"], 2)
        hits = restarted.search([1.0, 0.0, 0.0, 0.0], 2, self.cfg)
        self.assertEqual(hits[0].chunk.id, "a")
        self.assertEqual(hits[0].chunk.text, "alpha")

    def test_langchain_index_is_imported(self):
        try:
            import faiss
            from langchain_community.vectorstores import FAISS
            from langchain_core.embeddings import Embeddings
            from langchain_core.documents import Document
        except Exception as e:  # pragma: no cover - 依赖缺失时跳过
            self.skipTest(f"langchain/faiss 不可用: {e}")

        class FakeEmbeddings(Embeddings):
            def embed_documents(self, texts):
                out = []
                for t in texts:
                    out.append([1.0, 0.0, 0.0, 0.0] if t == "alpha"
                               else [0.0, 1.0, 0.0, 0.0])
                return out

            def embed_query(self, text):
                return self.embed_documents([text])[0]

        kb = FAISS.from_documents(
            [Document(page_content="alpha", metadata={"source": "a.md"}),
             Document(page_content="beta", metadata={"source": "b.md"})],
            FakeEmbeddings(),
        )
        kb.save_local(str(self.tmp))
        self.assertTrue((self.tmp / "index.faiss").exists())
        self.assertTrue((self.tmp / "index.pkl").exists())

        store = Store()
        stats = store.stats(self.cfg)
        self.assertEqual(stats["count"], 2)
        self.assertEqual(stats["format"], "langchain")
        hits = store.search([1.0, 0.0, 0.0, 0.0], 2, self.cfg)
        self.assertTrue(hits)
        self.assertEqual(hits[0].chunk.text, "alpha")
        self.assertEqual(hits[0].chunk.meta.get("source"), "a.md")

        # 首次写入应转成本程序格式，并且新实例还能读到 3 条
        store.upsert([Chunk(id="c", text="gamma", source="c.md")],
                     [[0.0, 0.0, 1.0, 0.0]], self.cfg)
        self.assertTrue((self.tmp / "faiss.index").exists())
        restarted = Store()
        self.assertEqual(restarted.stats(self.cfg)["count"], 3)
        hits = restarted.search([0.0, 0.0, 1.0, 0.0], 1, self.cfg)
        self.assertEqual(hits[0].chunk.text, "gamma")


if __name__ == "__main__":
    unittest.main()
