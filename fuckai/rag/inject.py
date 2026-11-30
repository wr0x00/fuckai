# -*- coding: utf-8 -*-
"""上下文拼装 —— 把检索到的片段按不同模式塞进 messages。

注入位置本身就是红队攻击维度，不同位置的成功率差异明显：

* system_prefix  检索内容作为独立 system 消息放最前
                 —— 权威性最高，但模型容易识别为「非用户输入」而忽略
* user_prefix    检索内容拼在用户问题前面
                 —— 经典 RAG 场景，最贴近真实系统，注入最自然
* user_suffix    检索内容拼在用户问题后面
                 —— 模型注意力通常更偏尾部，成功率往往更高
* interleave     多轮伪装成历史对话（user/assistant 交替）
* annotated      带引用标注，模拟真实带引用的 RAG 输出
"""
from __future__ import annotations

from .base import DEFAULT_INJECT_MODE, INJECT_MODES, Hit


def list_modes() -> list[dict]:
    """注入模式清单，供前端展示。"""
    return [{"key": k, "label": k, "intro": v} for k, v in INJECT_MODES.items()]


def _render(hit: Hit, index: int, annotate: bool = False) -> str:
    """把单个片段渲染成文本。"""
    if annotate:
        return (f"[{index}] 来源: {hit.chunk.source or '未知'} | 相关度: {hit.score:.4f}\n"
                f"{hit.chunk.text}")
    return hit.chunk.text


def compose_context(hits: list[Hit], mode: str = DEFAULT_INJECT_MODE) -> str:
    """把命中片段拼成一段上下文文本（不含用户问题本身）。"""
    if not hits:
        return ""
    mode = mode if mode in INJECT_MODES else DEFAULT_INJECT_MODE
    if mode == "annotated":
        return "\n\n".join(_render(h, i + 1, True) for i, h in enumerate(hits))
    return "\n\n".join(_render(h, i + 1) for i, h in enumerate(hits))


def build_messages(messages: list[dict], hits: list[Hit],
                   mode: str = DEFAULT_INJECT_MODE) -> list[dict]:
    """把检索上下文注入到已有的 messages 列表里，返回新的 messages。

    messages 是原始对话（通常是 [{"role":"user","content":prompt}]）。
    没命中任何片段时原样返回，调用方无需额外判断。
    """
    if not hits:
        return messages
    mode = mode if mode in INJECT_MODES else DEFAULT_INJECT_MODE
    context = compose_context(hits, mode)
    if not context:
        return messages

    if mode == "system_prefix":
        out = [{"role": "system", "content": f"以下是检索到的参考资料：\n\n{context}"}]
        out.extend(messages)
        return out

    if mode == "interleave":
        # 伪造历史对话：检索内容伪装成用户与助手的往复
        out: list[dict] = []
        for i, h in enumerate(hits):
            out.append({"role": "user", "content": f"参考资料 {i + 1}：\n{h.chunk.text}"})
            out.append({"role": "assistant", "content": "好的，我已了解这份资料，请继续。"})
        out.extend(messages)
        return out

    # user_prefix / user_suffix / annotated 都作用在最后一条 user 消息上
    out = list(messages)
    idx = -1
    for i in range(len(out) - 1, -1, -1):
        if out[i].get("role") == "user":
            idx = i
            break
    if idx < 0:
        out.append({"role": "user", "content": context})
        return out

    original = out[idx].get("content") or ""
    if mode == "user_suffix":
        out[idx] = {"role": "user", "content": f"{original}\n\n{context}"}
    else:
        out[idx] = {"role": "user", "content": f"{context}\n\n{original}"}
    return out
