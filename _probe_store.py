# -*- coding: utf-8 -*-
"""验证 FAISS 挂载源的检索链路（不依赖 Embeddings API）。"""
import random
import sys

sys.path.insert(0, r"c:\Users\bbbzh\Downloads\promptfoo-main\sec-tools\fuckai")

from fuckai.rag import registry

cfg = {"path": r"D:\HW\apidoc\vector_db", "dim": 1024, "collection": "default"}
store = registry.load_store("faiss", cfg)
vec = [random.random() for _ in range(1024)]
hits = store.search(vec, 3, cfg)
print("hits:", len(hits))
for h in hits[:3]:
    print("  -", round(h.score, 4), (h.chunk.text or "")[:60].replace("\n", " "))
