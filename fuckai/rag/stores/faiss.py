# -*- coding: utf-8 -*-
"""FAISS 向量库适配器（官方 SDK: faiss-cpu）。

FAISS 本身不存原文与元数据，所以本适配器把原文与元数据并行存到
一个 SQLite 库里，FAISS 只负责向量检索。这样既拿到 FAISS 的速度，
又不丢原文。

两种目录格式都支持：

* 本程序格式：``faiss.index`` + ``faiss_meta.db`` + ``faiss_ids.json``
* LangChain FAISS：``index.faiss`` + ``index.pkl``
  （只读导入；首次写入时会自动落成本程序格式）

配置：
    path        数据目录
    dim         向量维度（首次建索引时必填）
"""
from __future__ import annotations

import json
import sqlite3
import threading
from pathlib import Path

from ..base import Chunk, Hit

_SCHEMA = ("CREATE TABLE IF NOT EXISTS rag_chunks ("
           "id TEXT PRIMARY KEY, collection TEXT, text TEXT, source TEXT, meta TEXT)")


class Store:
    """FAISS 适配器（FAISS 向量 + SQLite 存原文）。"""

    def __init__(self):
        self._index = None
        self._conn: sqlite3.Connection | None = None
        self._sig: tuple = ()
        self._lock = threading.RLock()
        self._ids: list[str] = []
        self._meta_path: Path | None = None
        self._ids_path: Path | None = None
        self._index_path: Path | None = None
        self._native_path: Path | None = None
        # True = 当前索引是从 LangChain 的 index.faiss 导入的只读视图
        self._langchain = False
        self._ids_error = ""

    # ---- 内部 ----

    def _base(self, cfg: dict) -> Path:
        base = str((cfg or {}).get("path") or "").strip()
        if not base:
            raise RuntimeError("FAISS 需要配置 path（数据目录）")
        p = Path(base).expanduser()
        p.mkdir(parents=True, exist_ok=True)
        return p

    def _open(self, cfg: dict):
        import faiss

        base = self._base(cfg)
        native_path = base / "faiss.index"
        lc_path = base / "index.faiss"
        meta_path = base / "faiss_meta.db"
        ids_path = base / "faiss_ids.json"
        collection = str(cfg.get("collection") or "default")
        sig = (str(native_path), str(lc_path), collection)
        if self._index is not None and self._sig == sig:
            return self._index

        if self._conn is not None:
            try:
                self._conn.close()
            except Exception:
                pass
        conn = sqlite3.connect(str(meta_path), check_same_thread=False)
        conn.execute(_SCHEMA)
        conn.commit()

        index = None
        using_lc = False
        ids: list[str] = []
        ids_error = ""

        if native_path.exists():
            index = faiss.read_index(str(native_path))
            if index.ntotal:
                ids = self._load_ids(ids_path, index.ntotal)
                if not ids:
                    # 兼容旧版本：旧库没有 faiss_ids.json，按 SQLite 插入顺序还原
                    ids = self._derive_ids(conn)
                if len(ids) != index.ntotal:
                    ids_error = (f"FAISS 索引有 {index.ntotal} 条向量，"
                                 f"但元数据只能对应 {len(ids)} 条；"
                                 "请检查 faiss_ids.json / faiss_meta.db 是否被改动")

        # 原生索引不存在或为空，同时目录里有 LangChain 库时，直接读后者。
        if (index is None or index.ntotal == 0) and lc_path.exists():
            index = faiss.read_index(str(lc_path))
            using_lc = True
            ids, imported = self._import_langchain(base, index, conn, collection)
            if imported:
                ids_error = ""

        if index is None:
            dim = int(cfg.get("dim") or 0)
            if not dim:
                raise RuntimeError("FAISS 首次使用需要配置 dim（向量维度）")
            index = faiss.IndexFlatIP(dim)
            using_lc = False

        self._conn = conn
        self._index = index
        self._sig = sig
        self._index_path = lc_path if using_lc else native_path
        self._native_path = native_path
        self._meta_path = meta_path
        self._ids_path = ids_path
        self._ids = ids
        self._ids_error = ids_error
        self._langchain = using_lc
        return index

    @staticmethod
    def _load_ids(path: Path, ntotal: int) -> list[str]:
        if not path.exists():
            return []
        try:
            raw = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return []
        if not isinstance(raw, list):
            return []
        ids = [str(x) for x in raw]
        return ids if len(ids) == ntotal else []

    def _derive_ids(self, conn: sqlite3.Connection) -> list[str]:
        try:
            rows = conn.execute(
                "SELECT id FROM rag_chunks ORDER BY rowid").fetchall()
        except sqlite3.Error:
            return []
        return [str(r[0]) for r in rows]

    def _save_ids(self) -> None:
        if not self._ids_path:
            return
        tmp = self._ids_path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(self._ids, ensure_ascii=False), encoding="utf-8")
        tmp.replace(self._ids_path)

    def _import_langchain(self, base: Path, index, conn: sqlite3.Connection,
                          collection: str) -> tuple[list[str], bool]:
        """把 LangChain 的 index.faiss + index.pkl 导入 SQLite 元数据。

        返回 (按向量位置排列的 id 列表, 是否成功导入原文)。
        index.pkl 是 Python pickle，可能引用 langchain_community /
        langchain_core 的类；缺少这些包时给出可操作的错误。
        """
        pkl_path = base / "index.pkl"
        if not pkl_path.exists():
            raise RuntimeError("检测到 index.faiss，但缺少 index.pkl，无法恢复原文")
        try:
            import pickle

            with open(pkl_path, "rb") as f:
                obj = pickle.load(f)
        except ModuleNotFoundError as e:
            raise RuntimeError(
                "该目录是 LangChain FAISS 格式，读取 index.pkl 需要安装 "
                "langchain-community / langchain-core（pip install langchain-community）"
            ) from e
        except Exception as e:
            raise RuntimeError(f"读取 index.pkl 失败: {e}") from e

        docstore, idmap = None, None
        if isinstance(obj, (tuple, list)) and len(obj) == 2:
            docstore, idmap = obj
        elif isinstance(obj, dict):
            docstore = obj.get("docstore") or obj.get("_dict") or obj
            idmap = obj.get("index_to_docstore_id") or obj.get("id_map")

        if docstore is None:
            raise RuntimeError("index.pkl 结构无法识别（缺少 docstore）")

        mapping: dict[int, str] = {}
        if isinstance(idmap, dict):
            for k, v in idmap.items():
                try:
                    mapping[int(k)] = str(v)
                except (TypeError, ValueError):
                    continue
        elif isinstance(idmap, (list, tuple)):
            mapping = {i: str(v) for i, v in enumerate(idmap)}

        def _get_doc(doc_id: str):
            search = getattr(docstore, "search", None)
            if search is not None:
                try:
                    return search(doc_id)
                except Exception:
                    pass
            data = getattr(docstore, "_dict", None)
            if isinstance(data, dict):
                return data.get(doc_id)
            if isinstance(docstore, dict):
                return docstore.get(doc_id)
            return None

        ids: list[str] = []
        rows = []
        imported = 0
        for pos in range(int(index.ntotal)):
            doc_id = mapping.get(pos)
            if doc_id is None:
                # 没有 id 映射时，用位置造一个占位 id，避免索引与列表错位
                doc_id = f"lc-{pos}"
            else:
                doc = _get_doc(doc_id)
                if doc is not None:
                    text = str(getattr(doc, "page_content", "") or "")
                    meta = getattr(doc, "metadata", None) or {}
                    source = str(meta.get("source") or "")
                    rows.append((doc_id, collection, text, source,
                                 json.dumps(meta, ensure_ascii=False)))
                    imported += 1
            ids.append(doc_id)

        if rows:
            conn.executemany(
                "INSERT OR REPLACE INTO rag_chunks "
                "(id, collection, text, source, meta) VALUES (?, ?, ?, ?, ?)",
                rows)
            conn.commit()
        return ids, imported > 0

    def ensure(self, cfg: dict) -> None:
        self._open(cfg)

    def upsert(self, chunks: list[Chunk], vectors: list[list[float]], cfg: dict) -> int:
        if not chunks:
            return 0
        import numpy as np

        index = self._open(cfg)
        collection = str(cfg.get("collection") or "default")
        ids = [c.id for c in chunks]
        mat = np.array([list(v) for v in vectors], dtype=np.float32)
        if mat.ndim != 2 or mat.shape[1] != int(index.d):
            raise RuntimeError(
                f"向量维度不匹配：embedding 返回 {mat.shape[1] if mat.ndim == 2 else '?'} 维，"
                f"索引是 {index.d} 维。请让向量化模型与建库时保持一致。")
        with self._lock:
            if self._langchain:
                # 首次写入时把 LangChain 索引转存成本程序格式，之后正常增量写
                import faiss

                faiss.write_index(index, str(self._native_path))
                self._index_path = self._native_path
                self._langchain = False

            existing = self._existing_positions(ids)
            if existing:
                index.remove_ids(np.array(existing, dtype=np.int64))
                drop = set(existing)
                self._ids = [i for k, i in enumerate(self._ids) if k not in drop]
            index.add(mat)
            self._ids.extend(ids)
            conn = self._conn
            conn.executemany(
                "INSERT OR REPLACE INTO rag_chunks (id, collection, text, source, meta) "
                "VALUES (?, ?, ?, ?, ?)",
                [(c.id, collection, c.text, c.source,
                  json.dumps(c.meta or {}, ensure_ascii=False)) for c in chunks])
            conn.commit()
            self._save_ids()
            import faiss

            faiss.write_index(index, str(self._native_path))
        return len(chunks)

    def _existing_positions(self, ids: list[str]) -> list[int]:
        wanted = set(ids)
        return [i for i, cid in enumerate(self._ids) if cid in wanted]

    def search(self, vector: list[float], top_k: int, cfg: dict) -> list[Hit]:
        if not vector:
            return []
        import numpy as np

        index = self._open(cfg)
        collection = str(cfg.get("collection") or "default")
        with self._lock:
            if index.ntotal == 0:
                return []
            if self._ids_error:
                raise RuntimeError(self._ids_error)
            if len(self._ids) != int(index.ntotal):
                raise RuntimeError(
                    f"FAISS 索引有 {index.ntotal} 条向量，但当前只能映射 {len(self._ids)} 条；"
                    "请删除 faiss.index 后重新建库，或恢复 faiss_ids.json")
            ids = list(self._ids)
            mat = np.array([list(vector)], dtype=np.float32)
            if mat.shape[1] != int(index.d):
                raise RuntimeError(
                    f"查询向量维度不匹配：embedding 返回 {mat.shape[1]} 维，"
                    f"索引是 {index.d} 维。请检查 Embeddings 模型是否与建库时一致。")
            scores, idxs = index.search(mat, max(1, top_k))
            rows = {}
            if self._conn is not None:
                for r in self._conn.execute(
                        "SELECT id, text, source, meta FROM rag_chunks WHERE collection = ?",
                        (collection,)).fetchall():
                    rows[str(r[0])] = r

        hits: list[Hit] = []
        for i, (score, pos) in enumerate(zip(scores[0], idxs[0])):
            if pos < 0 or pos >= len(ids):
                continue
            cid = ids[pos]
            row = rows.get(cid)
            if row is None:
                continue
            meta = {}
            try:
                meta = json.loads(row[3] or "{}")
            except ValueError:
                meta = {}
            hits.append(Hit(chunk=Chunk(id=cid, text=row[1], source=row[2] or "",
                                        meta=meta),
                             score=float(score), rank=i + 1, origin="vector"))
        return hits

    def delete(self, ids: list[str], cfg: dict) -> int:
        if not ids:
            return 0
        self._open(cfg)
        with self._lock:
            if self._langchain:
                import faiss

                faiss.write_index(self._index, str(self._native_path))
                self._index_path = self._native_path
                self._langchain = False
            pos = self._existing_positions(ids)
            if pos and self._index is not None:
                import numpy as np

                self._index.remove_ids(np.array(pos, dtype=np.int64))
                drop = set(pos)
                self._ids = [i for k, i in enumerate(self._ids) if k not in drop]
            if self._conn is not None:
                self._conn.executemany("DELETE FROM rag_chunks WHERE id = ?",
                                       [(i,) for i in ids])
                self._conn.commit()
            self._save_ids()
            if self._index is not None:
                import faiss

                faiss.write_index(self._index, str(self._native_path))
        return len(ids)

    def stats(self, cfg: dict) -> dict:
        index = self._open(cfg)
        collection = str(cfg.get("collection") or "default")
        sources = 0
        if self._conn is not None:
            try:
                row = self._conn.execute(
                    "SELECT COUNT(DISTINCT source) FROM rag_chunks WHERE collection = ?",
                    (collection,)).fetchone()
                sources = int(row[0] or 0) if row else 0
            except sqlite3.Error:
                sources = 0
        return {"count": int(index.ntotal), "sources": sources,
                "collection": collection,
                "format": "langchain" if self._langchain else "native"}

    def list_documents(self, cfg: dict) -> list[dict]:
        self._open(cfg)
        collection = str(cfg.get("collection") or "default")
        if self._conn is None:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, text, source, meta FROM rag_chunks WHERE collection = ? "
                "ORDER BY source, id", (collection,)).fetchall()
        out = []
        for r in rows:
            try:
                meta = json.loads(r[3] or "{}")
            except ValueError:
                meta = {}
            out.append({"id": r[0], "text": r[1], "source": r[2] or "", "meta": meta})
        return out

    def all_texts(self, cfg: dict) -> list[tuple[str, str]]:
        self._open(cfg)
        collection = str(cfg.get("collection") or "default")
        if self._conn is None:
            return []
        with self._lock:
            rows = self._conn.execute(
                "SELECT id, text FROM rag_chunks WHERE collection = ?",
                (collection,)).fetchall()
        return [(r[0], r[1]) for r in rows]
