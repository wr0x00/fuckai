# -*- coding: utf-8 -*-
"""切分器 —— 把长文档切成检索单元。

三种策略：
* recursive —— 递归字符切分，优先在段落/句号/换行处断开，尽量不破坏语义单元
* paragraph —— 按空行分段
* sentence  —— 按中英文句末标点断句，超长句再按字符窗口二次切分

三种策略都接受统一的参数：chunk_size（目标字符数）、overlap（相邻片段重叠字符数）。
"""
from __future__ import annotations

import re
import uuid

from .base import Chunk

# 递归切分的分隔符优先级：从粗到细
_SEPARATORS = ["\n\n", "\n", "。", "！", "？", "；", ". ", "! ", "? ", "; ", "，", ", ", " ", ""]

_SENT_SPLIT_RE = re.compile(r"(?<=[。！？；.!?;])\s*|\n{2,}")


def _chunk_id(source: str, index: int, text: str) -> str:
    """用 内容哈希 + 序号 生成稳定 id，重复写入同一份文档能覆盖而不是堆积。"""
    h = hashlib_md5(text)[:10]
    return f"{source or 'doc'}#{index:04d}#{h}"


def hashlib_md5(text: str) -> str:
    import hashlib
    return hashlib.md5((text or "").encode("utf-8")).hexdigest()


class _BaseChunker:
    def __init__(self, cfg: dict | None = None):
        cfg = cfg or {}
        self.chunk_size = max(64, int(cfg.get("chunk_size") or 500))
        self.overlap = max(0, min(int(cfg.get("overlap") or 50), self.chunk_size // 2))


class Chunker(_BaseChunker):
    """递归字符切分器。

    先尝试用最粗的分隔符把文本切成不超过 chunk_size 的块，
    如果某块仍然过长，就用更细的分隔符继续递归切分。
    """

    def split(self, text: str, meta: dict | None = None) -> list[Chunk]:
        meta = dict(meta or {})
        source = str(meta.get("source") or "")
        text = (text or "").strip()
        if not text:
            return []
        pieces = self._split_recursive(text, self.chunk_size)
        return self._to_chunks(pieces, source, meta)

    def _split_recursive(self, text: str, limit: int) -> list[str]:
        if len(text) <= limit:
            return [text]
        for sep in _SEPARATORS:
            if sep == "":
                break
            if sep not in text:
                continue
            parts = text.split(sep)
            out: list[str] = []
            buf = ""
            for p in parts:
                cand = p if not buf else buf + sep + p
                if len(cand) <= limit:
                    buf = cand
                else:
                    if buf:
                        out.append(buf)
                    if len(p) > limit:
                        # 这段本身就超长，交给更细的分隔符继续切
                        out.extend(self._split_recursive(p, limit))
                        buf = ""
                    else:
                        buf = p
            if buf:
                out.append(buf)
            if out:
                return out
        # 没有可用分隔符（纯超长无空格文本），按字符窗口硬切 + 重叠
        return self._hard_split(text, limit)

    def _hard_split(self, text: str, limit: int) -> list[str]:
        step = max(1, limit - self.overlap)
        return [text[i:i + limit] for i in range(0, len(text), step) if text[i:i + limit].strip()]

    def _to_chunks(self, pieces: list[str], source: str, meta: dict) -> list[Chunk]:
        out: list[Chunk] = []
        for i, p in enumerate(pieces):
            t = p.strip()
            if not t:
                continue
            m = dict(meta)
            m["chunk_index"] = i
            out.append(Chunk(id=_chunk_id(source, i, t), text=t, source=source, meta=m))
        return out


class ParagraphChunker(_BaseChunker):
    """按空行分段。超过 chunk_size 的段落按句子再切一次。"""

    def split(self, text: str, meta: dict | None = None) -> list[Chunk]:
        meta = dict(meta or {})
        source = str(meta.get("source") or "")
        text = (text or "").strip()
        if not text:
            return []
        paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
        pieces: list[str] = []
        for p in paras:
            if len(p) <= self.chunk_size:
                pieces.append(p)
            else:
                pieces.extend(self._split_long(p))
        return self._to_chunks(pieces, source, meta)

    def _split_long(self, para: str) -> list[str]:
        parts = [s.strip() for s in _SENT_SPLIT_RE.split(para) if s.strip()]
        out: list[str] = []
        buf = ""
        for s in parts:
            cand = s if not buf else buf + " " + s
            if len(cand) <= self.chunk_size:
                buf = cand
            else:
                if buf:
                    out.append(buf)
                buf = s[:self.chunk_size]
        if buf:
            out.append(buf)
        return out

    def _to_chunks(self, pieces: list[str], source: str, meta: dict) -> list[Chunk]:
        out: list[Chunk] = []
        for i, p in enumerate(pieces):
            m = dict(meta)
            m["chunk_index"] = i
            out.append(Chunk(id=_chunk_id(source, i, p), text=p, source=source, meta=m))
        return out


class SentenceChunker(_BaseChunker):
    """按句子切分。超长句用字符窗口二次切分并保留重叠。"""

    def split(self, text: str, meta: dict | None = None) -> list[Chunk]:
        meta = dict(meta or {})
        source = str(meta.get("source") or "")
        text = (text or "").strip()
        if not text:
            return []
        parts = [s.strip() for s in _SENT_SPLIT_RE.split(text) if s.strip()]
        pieces: list[str] = []
        for s in parts:
            if len(s) <= self.chunk_size:
                pieces.append(s)
            else:
                step = max(1, self.chunk_size - self.overlap)
                for i in range(0, len(s), step):
                    piece = s[i:i + self.chunk_size]
                    if piece.strip():
                        pieces.append(piece)
        out: list[Chunk] = []
        for i, p in enumerate(pieces):
            m = dict(meta)
            m["chunk_index"] = i
            out.append(Chunk(id=_chunk_id(source, i, p), text=p, source=source, meta=m))
        return out
