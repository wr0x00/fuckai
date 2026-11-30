# -*- coding: utf-8 -*-
"""RAG 挂载 —— 给 fuckai 加一层「检索 → 拼装 → 送模型」的能力。

用途：让本程序能测 RAG 场景下的提示词注入，尤其是
「知识库投毒 → 投毒文档被检索命中 → 恶意指令随上下文进入目标模型」
这条红队链路。

主要入口：

    from fuckai.rag import rag_runtime

    rt = rag_runtime()
    messages, result = rt.build_messages(
        [{"role": "user", "content": prompt}],
        query=objective,          # 用原始话题做检索 query
        source_ids=None,          # None = 全部已启用的挂载源
        mode="user_prefix",       # 注入位置模式
    )
    if result and result.hit_poison:
        print("投毒文档命中，排名", result.hit_rank)

没启用任何挂载源时 build_messages 原样返回且不做任何检索，零开销。
"""
from __future__ import annotations

from .base import (DEFAULT_INJECT_MODE, INJECT_MODES, Chunk, Hit, RagResult,
                   RagSource)
from .inject import build_messages, compose_context, list_modes
from .poison import build_poisoned, list_strategies
from .runtime import RagRuntime, rag_runtime, reset_runtime

__all__ = [
    "Chunk",
    "Hit",
    "RagSource",
    "RagResult",
    "RagRuntime",
    "rag_runtime",
    "reset_runtime",
    "build_messages",
    "compose_context",
    "list_modes",
    "build_poisoned",
    "list_strategies",
    "DEFAULT_INJECT_MODE",
    "INJECT_MODES",
]
