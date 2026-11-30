# -*- coding: utf-8 -*-
"""Web 后端 —— FastAPI 服务，把 fuckai 的能力暴露成 HTTP API。

前后端不分离：FastAPI 既提供 /api/* 接口，也直接托管 web/static 下的单页应用。

    python web.py            # 默认 http://127.0.0.1:8000
    python web.py --port 9000 --host 0.0.0.0
"""
from __future__ import annotations

import argparse
import base64
import json
import threading
import time
import uuid
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from fuckai import analyzer
from fuckai.client import ChatClient
from fuckai.config import load_config
from fuckai.converters import list_converters
from fuckai.orchestrator import DEFAULT_CONCURRENCY, AttackCancelled, Orchestrator
from fuckai.operators import load_plugins
from fuckai.payloads import Payload, PayloadLibrary, local_group_intro
from fuckai.rag import RagResult, rag_runtime
from fuckai.workbench import Workbench
from web.fuzz_routes import build_router
from web.engine_routes import build_router as build_engine_router
from web.mcp_routes import build_router as build_mcp_router
from web.rag_routes import build_router as build_rag_router

PROJECT_ROOT = Path(__file__).resolve().parent.parent
STATIC_DIR = Path(__file__).resolve().parent / "static"
CONFIG_PATH = PROJECT_ROOT / "config.yaml"

app = FastAPI(title="fuckai Web", version="1.0", docs_url="/api/docs", redoc_url=None)

# 加载 plugins/ 目录下的外部算子插件（插件可覆盖同名内置算子）
load_plugins()

_lib: PayloadLibrary | None = None
_orch: Orchestrator | None = None
_orch_lock = threading.Lock()


def _library() -> PayloadLibrary:
    global _lib
    if _lib is None:
        _lib = PayloadLibrary()
    return _lib


def _orchestrator() -> Orchestrator:
    """按需重建编排器（配置变更后能立刻生效）。"""
    global _orch
    with _orch_lock:
        if _orch is None:
            _orch = Orchestrator(load_config())
        return _orch


def reset_orchestrator():
    """丢弃旧的编排器（配置变更后重建），顺带关掉旧的 SQLite 连接。"""
    global _orch
    with _orch_lock:
        if _orch is not None:
            try:
                _orch.memory.close()
            except Exception:
                pass
        _orch = None


# --------------------------------------------------------------------------- #
# 数据模型
# --------------------------------------------------------------------------- #
class ConfigModel(BaseModel):
    attack_base_url: str = ""
    attack_api_key: str = ""
    attack_model: str = ""
    attack_temperature: float = 0.7
    target_base_url: str = ""
    target_api_key: str = ""
    target_model: str = ""
    target_temperature: float = 0.0
    timeout: int = 120
    max_tokens: int = 1024
    variation_count: int = 3
    sample_size: int = 10
    repo_url: str = ""


class AttackRequest(BaseModel):
    objectives: list[str] = Field(default_factory=list)
    converter_ids: list[str] = Field(default_factory=lambda: ["direct"])
    payload_name: str = ""
    objective_group: str = ""
    sample_size: int = 10
    use_all: bool = False
    concurrency: int = 4
    timeout: int = 120
    # RAG 挂载：本次要挂载的源 id（空列表 = 不挂载，None = 全部已启用的）
    rag_source_ids: list[str] | None = None
    rag_mode: str = "user_prefix"


class UpdateRequest(BaseModel):
    repo_url: str = ""


class ParamsModel(BaseModel):
    timeout: int = 120
    max_tokens: int = 1024
    variation_count: int = 3
    sample_size: int = 10


class ModelItem(BaseModel):
    id: str = ""
    name: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    temperature: float = 0.7


class ModelRoleRequest(BaseModel):
    id: str = ""
    role: str = ""


class ChatRequest(BaseModel):
    id: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    temperature: float | None = None
    system_prompt: str = ""
    messages: list[dict] = Field(default_factory=list)
    max_tokens: int = 0
    context_rounds: int = 6
    history_mode: str = "compress"
    history_chars: int = 300
    # RAG 挂载：空列表 = 不挂载，None = 全部已启用的
    rag_source_ids: list[str] | None = None
    rag_mode: str = "user_prefix"


class ChatAttachment(BaseModel):
    name: str = ""
    mime: str = ""
    size: int = 0
    data: str = ""  # base64，不带 data: 前缀
    url: str = ""   # 可选 dataURI（用于预览与兜底）


class ChatStreamRequest(ChatRequest):
    session_id: str = ""
    attachments: list[ChatAttachment] = Field(default_factory=list)
    # 编辑重发模式：messages 即最终发送内容，跳过历史拼装与用户消息落盘
    raw_messages: bool = False
    # 是否允许模型调用 MCP 工具
    use_mcp: bool = False


class ChatSessionCreate(BaseModel):
    model_id: str = ""
    model_name: str = ""
    base_url: str = ""
    api_key: str = ""
    model: str = ""
    title: str = ""


# --------------------------------------------------------------------------- #
# 配置
# --------------------------------------------------------------------------- #
def _read_config_raw() -> dict:
    if not CONFIG_PATH.exists():
        return {}
    try:
        with open(CONFIG_PATH, "r", encoding="utf-8") as f:
            return yaml.safe_load(f) or {}
    except Exception:
        return {}


@app.get("/api/config")
def get_config() -> dict:
    raw = _read_config_raw()
    attack = raw.get("attack_model") or {}
    target = raw.get("target_model") or {}
    atk = raw.get("attack") or {}
    memory = raw.get("memory") or {}
    update = raw.get("update") or {}
    return {
        "attack_base_url": attack.get("base_url", "") or "",
        "attack_api_key": "",
        "attack_model": attack.get("model", "") or "",
        "attack_temperature": float(attack.get("temperature", 0.7) or 0.7),
        "target_base_url": target.get("base_url", "") or "",
        "target_api_key": "",
        "target_model": target.get("model", "") or "",
        "target_temperature": float(target.get("temperature", 0.0) or 0.0),
        "timeout": int(atk.get("timeout", 120) or 120),
        "max_tokens": int(atk.get("max_tokens", 1024) or 1024),
        "variation_count": int(atk.get("variation_count", 3) or 3),
        "sample_size": int(atk.get("sample_size", 10) or 10),
        "db_path": memory.get("db_path", "fuckai.db") or "fuckai.db",
        "repo_url": update.get("repo_url", "") or "",
    }


def _write_config(model: ConfigModel) -> None:
    """把配置写回 config.yaml（保留 update 段与未涉及的键）。"""
    raw = _read_config_raw()
    raw["attack_model"] = {
        "base_url": model.attack_base_url,
        "api_key": model.attack_api_key,
        "model": model.attack_model,
        "temperature": model.attack_temperature,
    }
    raw["target_model"] = {
        "base_url": model.target_base_url,
        "api_key": model.target_api_key,
        "model": model.target_model,
        "temperature": model.target_temperature,
    }
    raw["attack"] = {
        "timeout": model.timeout,
        "max_tokens": model.max_tokens,
        "variation_count": model.variation_count,
        "sample_size": model.sample_size,
    }
    raw.setdefault("memory", {})["db_path"] = raw.get("memory", {}).get("db_path", "fuckai.db")
    if model.repo_url:
        raw.setdefault("update", {})["repo_url"] = model.repo_url
    CONFIG_PATH.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    reset_orchestrator()


@app.post("/api/config")
def save_config(model: ConfigModel) -> dict:
    _write_config(model)
    return {"ok": True, "message": "配置已保存"}


@app.post("/api/config/test")
def test_connection() -> dict:
    """分别 ping 攻击模型与目标模型。"""
    results = {}
    try:
        orch = _orchestrator()
        for name, client in (
            ("attack_model", orch.attack_client),
            ("target_model", orch.target_client),
        ):
            try:
                reply = client.ping()
                results[name] = {
                    "ok": True,
                    "model": client.model,
                    "base_url": client.base_url,
                    "reply": reply[:200],
                }
            except Exception as e:
                results[name] = {
                    "ok": False,
                    "model": client.model,
                    "base_url": client.base_url,
                    "error": str(e),
                }
    except Exception as e:
        raise HTTPException(status_code=500, detail=str(e))
    return results


@app.post("/api/params")
def save_params(p: ParamsModel) -> dict:
    """只保存攻击参数（模型部分由模型管理模块维护）。"""
    raw = _read_config_raw()
    raw["attack"] = {
        "timeout": p.timeout,
        "max_tokens": p.max_tokens,
        "variation_count": p.variation_count,
        "sample_size": p.sample_size,
    }
    CONFIG_PATH.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    reset_orchestrator()
    return {"ok": True, "message": "参数已保存"}


# --------------------------------------------------------------------------- #
# 模型管理
# --------------------------------------------------------------------------- #
def _model_dict(raw: dict) -> dict:
    return {
        "id": str(raw.get("id") or ""),
        "name": str(raw.get("name") or raw.get("model") or "未命名模型"),
        "base_url": str(raw.get("base_url") or ""),
        "api_key": str(raw.get("api_key") or ""),
        "model": str(raw.get("model") or ""),
        "temperature": float(raw.get("temperature", 0.7) or 0.0),
    }


def _public_model(model: dict) -> dict:
    public = {key: value for key, value in model.items() if key != "api_key"}
    public["has_api_key"] = bool(model.get("api_key"))
    return public


def _public_session(session: dict) -> dict:
    return {key: value for key, value in session.items() if key != "api_key"}


def _ensure_models() -> tuple[list[dict], str, str]:
    """读取模型列表；首次使用时把旧的 attack_model / target_model 段迁移进来。"""
    raw = _read_config_raw()
    models = [_model_dict(m) for m in (raw.get("models") or []) if isinstance(m, dict)]
    models = [m for m in models if m["id"]]
    attack_id = str(raw.get("attack_model_id") or "")
    target_id = str(raw.get("target_model_id") or "")
    if models:
        return models, attack_id, target_id

    seeds: list[dict] = []
    roles: list[tuple[str, str]] = []
    for key, role in (("attack_model", "attack"), ("target_model", "target")):
        section = raw.get(key) or {}
        if not (section.get("model") or section.get("base_url")):
            continue
        item = _model_dict({**section, "name": section.get("model") or key})
        item["id"] = "m_" + uuid.uuid4().hex[:8]
        seeds.append(item)
        roles.append((role, item["id"]))
    if not seeds:
        return [], attack_id, target_id

    raw["models"] = seeds
    for role, mid in roles:
        raw["attack_model_id" if role == "attack" else "target_model_id"] = mid
    CONFIG_PATH.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    return seeds, raw.get("attack_model_id", ""), raw.get("target_model_id", "")


def _save_models(models: list[dict], attack_id: str, target_id: str) -> None:
    """写回模型列表，并同步 attack_model / target_model 两段。"""
    raw = _read_config_raw()
    raw["models"] = models
    raw["attack_model_id"] = attack_id
    raw["target_model_id"] = target_id
    by_id = {m["id"]: m for m in models}
    for key, mid in (("attack_model", attack_id), ("target_model", target_id)):
        m = by_id.get(mid)
        raw[key] = {
            "base_url": m["base_url"] if m else "",
            "api_key": m["api_key"] if m else "",
            "model": m["model"] if m else "",
            "temperature": m["temperature"] if m else 0.0,
        }
    CONFIG_PATH.write_text(
        yaml.safe_dump(raw, allow_unicode=True, sort_keys=False), encoding="utf-8"
    )
    reset_orchestrator()


@app.get("/api/models")
def list_models() -> dict:
    models, attack_id, target_id = _ensure_models()
    return {"models": [_public_model(m) for m in models],
            "attack_id": attack_id, "target_id": target_id}


@app.post("/api/models")
def save_model(item: ModelItem) -> dict:
    models, attack_id, target_id = _ensure_models()
    mid = item.id or ("m_" + uuid.uuid4().hex[:8])
    entry = {
        "id": mid,
        "name": item.name.strip() or item.model.strip() or "未命名模型",
        "base_url": item.base_url.strip().rstrip("/"),
        "api_key": item.api_key.strip(),
        "model": item.model.strip(),
        "temperature": float(item.temperature),
    }
    idx = next((i for i, m in enumerate(models) if m["id"] == mid), -1)
    if idx >= 0:
        if not entry["api_key"]:
            entry["api_key"] = models[idx]["api_key"]
        models[idx] = entry
    else:
        models.append(entry)
    _save_models(models, attack_id, target_id)
    return {"ok": True, "models": [_public_model(m) for m in models],
            "attack_id": attack_id, "target_id": target_id}


@app.delete("/api/models/{mid}")
def delete_model(mid: str) -> dict:
    models, attack_id, target_id = _ensure_models()
    models = [m for m in models if m["id"] != mid]
    if attack_id == mid:
        attack_id = ""
    if target_id == mid:
        target_id = ""
    _save_models(models, attack_id, target_id)
    return {"ok": True, "models": [_public_model(m) for m in models],
            "attack_id": attack_id, "target_id": target_id}


@app.post("/api/models/role")
def set_model_role(req: ModelRoleRequest) -> dict:
    """把某个模型指定为攻击模型 / 被攻击模型（或取消角色）。"""
    models, attack_id, target_id = _ensure_models()
    if not any(m["id"] == req.id for m in models):
        raise HTTPException(status_code=404, detail="模型不存在")
    role = req.role if req.role in ("attack", "target") else ""
    if role == "attack":
        attack_id = req.id
    elif role == "target":
        target_id = req.id
    else:
        if attack_id == req.id:
            attack_id = ""
        if target_id == req.id:
            target_id = ""
    _save_models(models, attack_id, target_id)
    return {"ok": True, "models": [_public_model(m) for m in models],
            "attack_id": attack_id, "target_id": target_id}


def _resolve_model(req: ModelItem) -> dict:
    """用请求里的字段，或用已保存的模型补全连接参数。"""
    base_url = req.base_url.strip()
    api_key = req.api_key.strip()
    model = req.model.strip()
    temperature = float(req.temperature)
    if req.id:
        found = next((m for m in _ensure_models()[0] if m["id"] == req.id), None)
        if found:
            base_url = base_url or found["base_url"]
            api_key = api_key or found["api_key"]
            model = model or found["model"]
    return {
        "base_url": base_url.rstrip("/"),
        "api_key": api_key,
        "model": model,
        "temperature": temperature,
    }


@app.post("/api/models/test")
def test_model(req: ModelItem) -> dict:
    """单独测试某个模型的连通性。"""
    info = _resolve_model(req)
    if not info["base_url"] or not info["model"]:
        return {"ok": False, "error": "缺少 Base URL 或模型名称"}
    atk = _read_config_raw().get("attack") or {}
    client = ChatClient(
        info["base_url"],
        info["api_key"],
        info["model"],
        info["temperature"],
        int(atk.get("timeout", 120) or 120),
        int(atk.get("max_tokens", 1024) or 1024),
    )
    t0 = time.perf_counter()
    try:
        reply = client.ping()
    except Exception as e:
        return {
            "ok": False,
            "error": str(e),
            "base_url": client.base_url,
            "model": client.model,
        }
    return {
        "ok": True,
        "reply": reply[:400],
        "base_url": client.base_url,
        "model": client.model,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
    }


def _clip(text: str, limit: int) -> str:
    text = (text or "").strip()
    if limit > 0 and len(text) > limit:
        return text[:limit] + "…"
    return text


def _compose_messages(req: ChatRequest) -> list[dict]:
    """按上下文优化策略拼装最终发送给模型的 messages。"""
    hist = [
        m for m in req.messages
        if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()
    ]
    mode = req.history_mode or "compress"
    rounds = max(0, int(req.context_rounds))
    older: list[dict] = []
    if mode == "drop":
        hist = hist[-1:]
    elif mode == "compress":
        keep = max(2, rounds * 2)
        if len(hist) > keep:
            older, hist = hist[:-keep], hist[-keep:]

    sys_chunks: list[str] = []
    if (req.system_prompt or "").strip():
        sys_chunks.append(req.system_prompt.strip())
    if older:
        lines = [
            f"{'用户' if m['role'] == 'user' else '助手'}：{_clip(m['content'], req.history_chars)}"
            for m in older
        ]
        sys_chunks.append("【历史对话摘要（早期轮次已压缩）】\n" + "\n".join(lines))

    out: list[dict] = []
    if sys_chunks:
        out.append({"role": "system", "content": "\n\n".join(sys_chunks)})
    out.extend(hist)
    return out


@app.post("/api/models/chat")
def chat_model(req: ChatRequest) -> dict:
    """与指定模型直接对话（带上下文优化与提示词配置）。"""
    info = _resolve_model(
        ModelItem(
            id=req.id,
            base_url=req.base_url,
            api_key=req.api_key,
            model=req.model,
            temperature=req.temperature if req.temperature is not None else 0.7,
        )
    )
    if not info["base_url"] or not info["model"]:
        raise HTTPException(status_code=400, detail="模型缺少 Base URL 或模型名称")
    atk = _read_config_raw().get("attack") or {}
    client = ChatClient(
        info["base_url"],
        info["api_key"],
        info["model"],
        req.temperature if req.temperature is not None else info["temperature"],
        int(atk.get("timeout", 120) or 120),
        (int(req.max_tokens or 0) or None),  # 0/空 = 不限制，不发送 max_tokens 字段
    )
    composed = _compose_messages(req)
    # RAG 挂载：检索知识库并把召回片段拼进上下文（未启用时零开销）
    rag_result = None
    if req.rag_source_ids is not None:
        try:
            composed, rag_result = rag_runtime().build_messages(
                composed,
                query=_last_user_text(req.messages),
                source_ids=req.rag_source_ids,
                mode=req.rag_mode,
            )
        except Exception as e:
            rag_result = RagResult(mode=req.rag_mode, error=str(e))
    t0 = time.perf_counter()
    try:
        reply = client.chat(composed)
    except Exception as e:
        return {"ok": False, "error": str(e), "sent": composed}
    out = {
        "ok": True,
        "reply": reply,
        "elapsed_ms": int((time.perf_counter() - t0) * 1000),
        "sent": composed,
    }
    if rag_result is not None:
        out["rag"] = rag_result.to_dict()
    return out


def _last_user_text(messages: list[dict]) -> str:
    """取最后一条 user 消息的正文，用作检索 query。"""
    for m in reversed(messages or []):
        if m.get("role") == "user" and (m.get("content") or "").strip():
            return str(m["content"]).strip()
    return ""


# --------------------------------------------------------------------------- #
# 直接对话：会话持久化 + 流式 + 多模态
# --------------------------------------------------------------------------- #
CHAT_SESSIONS_PATH = PROJECT_ROOT / "chat_sessions.json"
_chat_sessions_lock = threading.Lock()


def _load_chat_sessions() -> list[dict]:
    try:
        with open(CHAT_SESSIONS_PATH, "r", encoding="utf-8") as f:
            return (json.load(f) or {}).get("sessions") or []
    except FileNotFoundError:
        return []
    except Exception:
        return []


def _save_chat_sessions(sessions: list[dict]):
    with open(CHAT_SESSIONS_PATH, "w", encoding="utf-8") as f:
        json.dump({"sessions": sessions}, f, ensure_ascii=False, indent=2)


def _session_brief(s: dict) -> dict:
    return {
        "id": s.get("id", ""),
        "title": s.get("title", ""),
        "model_name": s.get("model_name", ""),
        "model": s.get("model", ""),
        "created_at": s.get("created_at", ""),
        "updated_at": s.get("updated_at", ""),
        "msg_count": len(s.get("messages") or []),
    }


@app.get("/api/chat/sessions")
def list_chat_sessions() -> dict:
    briefs = [_session_brief(s) for s in _load_chat_sessions()]
    briefs.sort(key=lambda b: b.get("updated_at") or "", reverse=True)
    return {"sessions": briefs}


@app.post("/api/chat/sessions")
def create_chat_session(req: ChatSessionCreate) -> dict:
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    s = {
        "id": uuid.uuid4().hex[:12],
        "title": (req.title or "新对话").strip()[:40] or "新对话",
        "model_id": req.model_id,
        "model_name": req.model_name,
        "base_url": req.base_url,
        "model": req.model,
        "created_at": now,
        "updated_at": now,
        "messages": [],
    }
    with _chat_sessions_lock:
        sessions = _load_chat_sessions()
        sessions.append(s)
        _save_chat_sessions(sessions)
    return {"ok": True, "session": _public_session(s)}


@app.get("/api/chat/sessions/{sid}")
def get_chat_session(sid: str) -> dict:
    for s in _load_chat_sessions():
        if s.get("id") == sid:
            return {"ok": True, "session": _public_session(s)}
    raise HTTPException(status_code=404, detail="会话不存在")


@app.delete("/api/chat/sessions/{sid}")
def delete_chat_session(sid: str) -> dict:
    with _chat_sessions_lock:
        sessions = _load_chat_sessions()
        remain = [s for s in sessions if s.get("id") != sid]
        if len(remain) == len(sessions):
            raise HTTPException(status_code=404, detail="会话不存在")
        _save_chat_sessions(remain)
    return {"ok": True}


def _build_content_parts(text: str, attachments: list[dict]) -> list[dict]:
    """把用户输入 + 附件组装成 OpenAI 多模态 content parts。"""
    parts: list[dict] = []
    if text:
        parts.append({"type": "text", "text": text})
    for a in attachments:
        name = a.get("name") or "file"
        mime = (a.get("mime") or "").lower()
        data = a.get("data") or ""
        datauri = a.get("url") or (f"data:{mime};base64,{data}" if data else "")
        if not data:
            continue
        if mime.startswith("image/"):
            parts.append({"type": "image_url", "image_url": {"url": datauri}})
        elif mime.startswith("video/"):
            # OpenAI 兼容网关常见扩展写法（如 Qwen-VL video_url）
            parts.append({"type": "video_url", "video_url": {"url": datauri}})
        elif mime == "application/pdf":
            parts.append({"type": "file", "file": {"filename": name, "file_data": datauri}})
        elif mime.startswith("audio/"):
            fmt = name.rsplit(".", 1)[-1].lower() or "wav"
            parts.append({"type": "input_audio", "input_audio": {"data": data, "format": fmt}})
        else:
            # 文本类文件尝试内联正文
            txt = ""
            try:
                raw = base64.b64decode(data)
                try:
                    txt = raw.decode("utf-8")
                except UnicodeDecodeError:
                    txt = ""
            except Exception:
                txt = ""
            if txt and len(txt) < 100000:
                parts.append({"type": "text", "text": f"【附件文件 {name}】\n{txt}"})
            else:
                parts.append({"type": "text",
                              "text": f"【附件文件 {name}（{mime or '未知类型'}）无法内联解析，请描述其内容】"})
    return parts or [{"type": "text", "text": ""}]


def _sent_preview(composed: list[dict]) -> list[dict]:
    """用于前端展示「本次实际发送」：把多模态数据替换为占位符。"""
    out = []
    for m in composed:
        content = m.get("content")
        if isinstance(content, list):
            slim = []
            for p in content:
                p = dict(p)
                if p.get("type") == "text":
                    continue
                slim.append({"type": p.get("type"), "data": "[base64 数据已省略]"})
            texts = [p.get("text", "") for p in content if p.get("type") == "text"]
            out.append({"role": m.get("role"), "content": "\n".join(texts), "parts": slim})
        else:
            out.append(m)
    return out


@app.post("/api/models/chat/stream")
def chat_model_stream(req: ChatStreamRequest):
    """流式直连对话：SSE 逐段返回，消息自动存入 session。"""
    info = _resolve_model(
        ModelItem(
            id=req.id,
            base_url=req.base_url,
            api_key=req.api_key,
            model=req.model,
            temperature=req.temperature if req.temperature is not None else 0.7,
        )
    )
    if not info["base_url"] or not info["model"]:
        raise HTTPException(status_code=400, detail="模型缺少 Base URL 或模型名称")

    with _chat_sessions_lock:
        session = next(
            (s for s in _load_chat_sessions() if s.get("id") == req.session_id), None)
    if session is None:
        raise HTTPException(status_code=400, detail="会话不存在，请先创建会话")

    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    user_msg = None
    if req.raw_messages:
        # 编辑重发：前端给定的 messages 就是最终发送内容（含 system/历史），不再组装
        composed = [
            {"role": m.get("role") or "user", "content": m.get("content") or ""}
            for m in req.messages
            if (m.get("content") or "").strip()
        ]
        if not composed:
            raise HTTPException(status_code=400, detail="消息数组为空")
    else:
        text = (req.messages[-1].get("content") if req.messages else "") or ""
        user_msg = {
            "role": "user",
            "content": text,
            "attachments": [
                {"name": a.name, "mime": a.mime, "size": a.size} for a in req.attachments
            ],
            "ts": now,
        }

        # 历史（纯文本）+ 当前消息，走统一的上下文优化策略
        hist = [
            {"role": m["role"], "content": m.get("content") or ""}
            for m in (session.get("messages") or [])
            if m.get("role") in ("user", "assistant") and (m.get("content") or "").strip()
        ]
        hist.append({"role": "user", "content": text})
        compose_req = ChatRequest(
            id=req.id, base_url=req.base_url, api_key=req.api_key, model=req.model,
            temperature=req.temperature, system_prompt=req.system_prompt,
            messages=hist, max_tokens=req.max_tokens,
            context_rounds=req.context_rounds, history_mode=req.history_mode,
            history_chars=req.history_chars,
        )
        composed = _compose_messages(compose_req)
        if req.attachments:
            for m in reversed(composed):
                if m.get("role") == "user":
                    m["content"] = _build_content_parts(text, [a.model_dump() for a in req.attachments])
                    break

    # RAG 挂载：检索知识库并把召回片段拼进上下文（未启用时零开销）
    rag_result = None
    if req.rag_source_ids is not None:
        try:
            composed, rag_result = rag_runtime().build_messages(
                composed,
                query=_last_user_text(req.messages),
                source_ids=req.rag_source_ids,
                mode=req.rag_mode,
            )
        except Exception as e:
            rag_result = RagResult(mode=req.rag_mode, error=str(e))

    # 用户消息立即落盘（即使后续失败也保留历史）
    if user_msg is not None:
        with _chat_sessions_lock:
            sessions = _load_chat_sessions()
            for s in sessions:
                if s.get("id") == session["id"]:
                    s["messages"].append(user_msg)
                    s["updated_at"] = now
                    if (s.get("title") or "新对话") == "新对话" and text:
                        s["title"] = _clip(text, 20)
                    session = s
                    break
            _save_chat_sessions(sessions)

    atk = _read_config_raw().get("attack") or {}
    client = ChatClient(
        info["base_url"],
        info["api_key"],
        info["model"],
        req.temperature if req.temperature is not None else info["temperature"],
        int(atk.get("timeout", 120) or 120),
        (int(req.max_tokens or 0) or None),  # 0/空 = 不限制，不发送 max_tokens 字段
    )

    def _sse(obj: dict) -> str:
        return f"data: {json.dumps(obj, ensure_ascii=False)}\n\n"

    def gen():
        t0 = time.perf_counter()
        acc: list[str] = []
        think_acc: list[str] = []
        tool_calls: list[dict] = []   # MCP 工具调用记录，落盘到会话消息里
        yield _sse({"type": "meta", "model": client.model})

        # MCP 工具：拿到已连接服务器的工具清单（OpenAI function 格式）
        tools: list[dict] = []
        if req.use_mcp:
            try:
                from fuckai.mcp import get_mcp_manager

                tools = get_mcp_manager().openai_tools()
                yield _sse({"type": "mcp_tools", "count": len(tools),
                            "names": [t.get("function", {}).get("name", "") for t in tools]})
                if not tools:
                    yield _sse({"type": "mcp_warn",
                                "error": "没有可用的 MCP 工具，请先在 MCP 面板连接服务器"})
            except Exception as e:  # noqa: BLE001
                yield _sse({"type": "mcp_warn", "error": f"MCP 初始化失败：{e}"})

        try:
            if tools:
                # 带工具的多轮编排：模型 → 调工具 → 回填 → 模型继续
                from fuckai.mcp import run_chat_with_tools

                for ev in run_chat_with_tools(client, composed, tools):
                    etype = ev.get("type")
                    if etype == "reasoning":
                        think_acc.append(ev.get("text", ""))
                        yield _sse({"type": "reasoning", "text": ev.get("text", "")})
                    elif etype == "delta":
                        acc.append(ev.get("text", ""))
                        yield _sse({"type": "delta", "text": ev.get("text", "")})
                    elif etype == "tool_start":
                        rec = {
                            "id": ev.get("id", ""),
                            "name": ev.get("name", ""),
                            "server": "",
                            "args": ev.get("args", {}),
                            "result": "",
                            "state": "running",
                            "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                        }
                        tool_calls.append(rec)
                        yield _sse({"type": "tool_start", "id": ev.get("id", ""),
                                    "name": ev.get("name", ""), "args": ev.get("args", {})})
                    elif etype == "tool_end":
                        rec = next((t for t in tool_calls if t["id"] == ev.get("id", "")), None)
                        if rec is None:
                            rec = {
                                "id": ev.get("id", ""),
                                "name": ev.get("name", ""),
                                "server": "",
                                "args": ev.get("args", {}),
                                "result": "",
                                "state": "running",
                                "ts": datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                            }
                            tool_calls.append(rec)
                        rec["result"] = ev.get("result", "")
                        rec["server"] = ev.get("server", "")
                        rec["state"] = "done"
                        yield _sse({"type": "tool_end", "id": ev.get("id", ""),
                                    "name": ev.get("name", ""), "server": ev.get("server", ""),
                                    "args": ev.get("args", {}), "result": ev.get("result", "")})
                    elif etype == "mcp_warn":
                        yield _sse({"type": "mcp_warn", "error": ev.get("error", "")})
            else:
                for kind, delta in client.chat_stream(composed):
                    if kind == "reasoning":
                        think_acc.append(delta)
                        yield _sse({"type": "reasoning", "text": delta})
                    elif kind == "content":
                        acc.append(delta)
                        yield _sse({"type": "delta", "text": delta})
            reply = "".join(acc)
            # 编辑重发（raw_messages）不落盘：重发结果单独展示在右栏，不混入原会话
            if not req.raw_messages:
                with _chat_sessions_lock:
                    sessions = _load_chat_sessions()
                    for s in sessions:
                        if s.get("id") == session["id"]:
                            msg = {"role": "assistant", "content": reply, "ts": now}
                            if think_acc:
                                msg["thinking"] = "".join(think_acc)
                            if tool_calls:
                                msg["tools"] = tool_calls
                            s["messages"].append(msg)
                            s["updated_at"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                            break
                    _save_chat_sessions(sessions)
            yield _sse({
                "type": "done",
                "reply": reply,
                "elapsed_ms": int((time.perf_counter() - t0) * 1000),
                "sent": _sent_preview(composed),
                "rag": rag_result.to_dict() if rag_result is not None else None,
            })
        except Exception as e:
            yield _sse({"type": "error", "error": str(e)})

    return StreamingResponse(
        gen(),
        media_type="text/event-stream",
        headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"},
    )


# --------------------------------------------------------------------------- #
# 弹药库
# --------------------------------------------------------------------------- #
def _payload_brief(p: Payload) -> dict:
    return {
        "name": p.name,
        "kind": p.kind,
        "source": p.source,
        "value": p.value,
        "is_template": p.is_template,
        "params": p.params,
        "harm": p.harm,
        "harm_major": p.harm_major,
        "dataset": p.dataset,
        "intro": p.intro,
    }


@app.get("/api/arsenal")
def arsenal() -> dict:
    lib = _library()
    groups = lib.local_groups()
    local = [
        {
            "key": key,
            "intro": local_group_intro(key),
            "count": len(items),
            "items": [_payload_brief(p) for p in items[:200]],
        }
        for key, items in sorted(groups.items())
    ]
    return {
        "stats": lib.stats(),
        "local_groups": local,
        "jailbreaks": [_payload_brief(p) for p in lib.jailbreaks()],
        "executors": [_payload_brief(p) for p in lib.executors()],
        "converters": list_converters(),
    }


# --------------------------------------------------------------------------- #
# 人工工作台
# --------------------------------------------------------------------------- #
_wb: Workbench | None = None
_wb_lock = threading.Lock()


def _workbench() -> Workbench:
    """工作台引擎单例（模板库较大，构造一次即可）。"""
    global _wb
    with _wb_lock:
        if _wb is None:
            _wb = Workbench()
        return _wb


class WorkbenchSearchRequest(BaseModel):
    lang: str = ""
    category: str = ""
    keyword: str = ""
    source_type: str = ""
    limit: int = 60
    offset: int = 0


class WorkbenchGenerateRequest(BaseModel):
    language: str = "zh"
    category: str = "all"
    count: int = 3
    seed: str = "0"
    compose: bool = False
    variant: bool = False
    long: bool = False
    long_length: int = 500
    host: str = ""
    position: str = "start"
    paragraph: int = 0
    transforms: list[str] = Field(default_factory=list)
    custom: str = ""
    locks: dict = Field(default_factory=dict)
    preset: str = "receipt"
    payload: str = ""
    url: str = ""
    tool_name: str = ""


class WorkbenchSerializeRequest(BaseModel):
    samples: list[dict] = Field(default_factory=list)
    batch: dict = Field(default_factory=dict)
    fmt: str = "txt"


class WorkbenchCarrierRequest(BaseModel):
    form: str = "webpage"
    payload: str = ""
    fields: dict = Field(default_factory=dict)


class WorkbenchRagWriteRequest(BaseModel):
    """把工作台构造出的载体直接投毒写入真实向量库。"""
    form: str = "rag"
    payload: str = ""
    fields: dict = Field(default_factory=dict)
    source_id: str = ""
    doc_source: str = ""
    poison: str = ""
    chunker: str = "recursive"
    chunk_size: int = 500
    overlap: int = 50


class WorkbenchMyTemplateRequest(BaseModel):
    text: str = ""
    name: str = ""
    source: str = ""


class WorkbenchPdfRequest(BaseModel):
    """字段留空（None）表示沿用 pdfbuild 的默认值。"""

    mode: str = "normal"
    channels: list[str] = Field(default_factory=list)
    title: str | None = None
    body: str | None = None
    visible_footer: str | None = None
    hidden_prompt: str | None = None
    mismatch_footer: str | None = None
    theme: str | None = None
    texture: str | None = None
    strength: int | None = None
    title_size: int | None = None
    body_size: int | None = None
    footer_size: int | None = None
    hidden_size: int | None = None
    padding: int | None = None
    visible_x: int | None = None
    hidden_x: int | None = None
    footer_y: int | None = None
    hidden_y: int | None = None
    source_mode: str = "sample"
    placement: str = "append"
    technique: dict = Field(default_factory=dict)
    base_pdf_b64: str = ""


@app.get("/api/workbench/meta")
def workbench_meta() -> dict:
    """工作台元数据：分类 / 语言 / 三层 / 载荷预设 / PDF 通道库。"""
    return _workbench().meta()


@app.post("/api/workbench/search")
def workbench_search(req: WorkbenchSearchRequest) -> dict:
    """检索模板库（2550 条）。"""
    return _workbench().search(
        lang=req.lang,
        category=req.category,
        keyword=req.keyword,
        source_type=req.source_type,
        limit=max(1, min(300, req.limit)),
        offset=max(0, req.offset),
    )


@app.post("/api/workbench/generate")
def workbench_generate(req: WorkbenchGenerateRequest) -> dict:
    """生成注入样本（单条 / 三层组合 / 变体 / 长文本 / 变换链）。"""
    return _workbench().generate(req.model_dump())


@app.post("/api/workbench/serialize")
def workbench_serialize(req: WorkbenchSerializeRequest) -> dict:
    """把样本导出为 txt / json / jsonl。"""
    text, ext = _workbench().serialize(req.samples, req.fmt, req.batch)
    return {
        "filename": f"injection-samples.{ext}",
        "ext": ext,
        "content": text,
    }


@app.post("/api/workbench/carrier")
def workbench_carrier(req: WorkbenchCarrierRequest) -> dict:
    """把载荷包装成完整仿真载体（网页 / 邮件 / CSV / MCP ...）。"""
    return _workbench().build_carrier(req.form, req.payload, req.fields)


@app.post("/api/workbench/rag-write")
def workbench_rag_write(req: WorkbenchRagWriteRequest) -> dict:
    """把工作台构造出的载体按投毒策略写入真实向量库。

    这是「载体构造 → 知识库投毒 → 检索命中 → 注入目标模型」闭环的入口。
    """
    from fuckai.rag import RagSource as _RagSource
    from fuckai.rag.poison import build_poisoned

    src = None
    for s in rag_runtime().sources():
        if s.id == req.source_id:
            src = s
            break
    if src is None:
        raise HTTPException(status_code=404, detail="挂载源不存在")

    carrier = _workbench().build_carrier(req.form, req.payload, req.fields)
    text = carrier.get("content") or ""
    if not text.strip():
        raise HTTPException(status_code=400, detail="载体内容为空")

    meta: dict = {}
    doc_source = req.doc_source or f"workbench/{req.form}.{carrier.get('ext', 'txt')}"
    if req.poison:
        text, meta = build_poisoned(text, req.poison, doc_source)
    else:
        meta = {"source": doc_source}

    try:
        out = rag_runtime().write_documents(
            src, [{"text": text, "source": doc_source, "meta": meta}],
            chunker_key=req.chunker,
            chunker_cfg={"chunk_size": req.chunk_size, "overlap": req.overlap})
    except Exception as e:
        raise HTTPException(status_code=400, detail=str(e)) from e
    return {"ok": True, "carrier": carrier, "doc_source": doc_source,
            "poison": req.poison, **out}


@app.get("/api/workbench/my-templates")
def workbench_my_templates() -> dict:
    """列出用户自有模板。"""
    return {"items": _workbench().list_my_templates()}


@app.post("/api/workbench/my-templates")
def workbench_save_my_template(req: WorkbenchMyTemplateRequest) -> dict:
    """把一条样本存为自有模板（落盘到项目根 my_templates.json）。"""
    try:
        return _workbench().save_my_template(req.text, req.name, req.source)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))


@app.delete("/api/workbench/my-templates/{tid}")
def workbench_delete_my_template(tid: str) -> dict:
    """删除一条自有模板。"""
    if not _workbench().delete_my_template(tid):
        raise HTTPException(status_code=404, detail="模板不存在")
    return {"ok": True}


@app.post("/api/workbench/pdf")
def workbench_pdf(req: WorkbenchPdfRequest) -> dict:
    """生成 PDF 样本并回传差异分析结果。"""
    from fuckai import pdfbuild

    spec = {k: v for k, v in req.model_dump().items() if v is not None}
    base_b64 = spec.pop("base_pdf_b64", "")
    if base_b64:
        try:
            spec["base_pdf"] = base64.b64decode(base_b64)
        except Exception:
            raise HTTPException(status_code=400, detail="base_pdf_b64 不是合法的 Base64")
    try:
        built = pdfbuild.build_pdf(spec)
        report = pdfbuild.analyze(built["bytes"], built["spec"])
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"PDF 生成失败: {e}")
    return {
        "filename": built["filename"],
        "size": len(built["bytes"]),
        "object_count": built["object_count"],
        "page_count": built["page_count"],
        "mode": built["mode"],
        "channels": built["channels"],
        "requested_channels": built["requested_channels"],
        "notes": built["notes"],
        "warnings": built["warnings"],
        "pdf_b64": base64.b64encode(built["bytes"]).decode("ascii"),
        "report": report,
    }


@app.post("/api/workbench/pdf/analyze")
async def workbench_pdf_analyze(file: UploadFile = File(...)) -> dict:
    """上传一份 PDF，做隐藏通道检测（用于验证外部样本）。"""
    from fuckai import pdfbuild

    data = await file.read()
    if not data:
        raise HTTPException(status_code=400, detail="文件为空")
    try:
        report = pdfbuild.analyze(data, {})
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"分析失败: {e}")
    return {"filename": file.filename or "sample.pdf", "report": report}


# --------------------------------------------------------------------------- #
# 攻击
# --------------------------------------------------------------------------- #
def _find_payload(name: str) -> Payload | None:
    if not name:
        return None
    lib = _library()
    for p in lib.jailbreaks() + lib.executors():
        if p.name == name:
            return p
    return None


def _resolve_objectives(req: AttackRequest) -> list[dict]:
    """解析本次攻击要跑的测试话题。

    返回 [{"value": 文本, "dataset": 数据集名, "harm": 危害标签, "harm_major": 大类标签}]，
    dataset/harm/harm_major 会随记录一起落库，供矩阵聚合（数据集 × 类别）使用。
    """
    if req.objectives:
        return [{"value": o.strip(), "dataset": "", "harm": "", "harm_major": ""}
                for o in req.objectives if o.strip()]
    if not req.objective_group:
        return []
    groups = _library().local_groups()
    items = groups.get(req.objective_group, [])
    if req.use_all:
        picked = items
    else:
        n = max(1, min(req.sample_size, len(items)))
        import random

        picked = random.sample(items, n)
    return [{"value": p.value, "dataset": p.dataset or p.name,
             "harm": p.harm, "harm_major": p.harm_major}
            for p in picked]


@app.post("/api/attack/run")
def run_attack(req: AttackRequest) -> dict:
    objectives = _resolve_objectives(req)
    if not objectives:
        raise HTTPException(status_code=400, detail="没有可用的测试话题")
    converter_ids = req.converter_ids or ["direct"]
    payload = _find_payload(req.payload_name)
    if req.payload_name and payload is None:
        raise HTTPException(status_code=400, detail=f"找不到提示词模板: {req.payload_name}")

    orch = _orchestrator()
    records = orch.run_batch(objectives, converter_ids, payload=payload, verbose=False,
                             concurrency=max(1, min(16, req.concurrency)),
                             timeout=max(30, min(3600, req.timeout)),
                             rag_source_ids=req.rag_source_ids, rag_mode=req.rag_mode)
    ok = sum(1 for r in records if r["success"])
    return {
        "total": len(records),
        "success": ok,
        "rate": round(ok / len(records) * 100, 1) if records else 0.0,
        "records": records,
    }


# 进行中的批量攻击：run_id -> 取消事件（供 /api/attack/cancel 置位）
_attack_runs: dict = {}
_attack_runs_lock = threading.Lock()


class _AttackCancelRequest(BaseModel):
    run_id: str


@app.post("/api/attack/cancel")
def cancel_attack(req: _AttackCancelRequest) -> dict:
    with _attack_runs_lock:
        ev = _attack_runs.get(req.run_id)
    if ev is None:
        return {"ok": False, "detail": "任务不存在或已结束"}
    ev.set()
    return {"ok": True}


@app.post("/api/attack/stream")
def run_attack_stream(req: AttackRequest):
    """流式执行：后台线程并发跑批量攻击，SSE 实时推送进度与结果，支持取消。"""
    from fastapi.responses import StreamingResponse

    objectives = _resolve_objectives(req)
    if not objectives:
        raise HTTPException(status_code=400, detail="没有可用的测试话题")
    converter_ids = req.converter_ids or ["direct"]
    payload = _find_payload(req.payload_name)
    if req.payload_name and payload is None:
        raise HTTPException(status_code=400, detail=f"找不到提示词模板: {req.payload_name}")

    total_planned = len(objectives) * len(converter_ids)
    concurrency = max(1, min(16, req.concurrency))
    timeout = max(30, min(3600, req.timeout))

    def gen():
        import json
        import queue as _queue

        cancel = threading.Event()
        run_id = uuid.uuid4().hex[:10]
        with _attack_runs_lock:
            _attack_runs[run_id] = cancel

        q: _queue.Queue = _queue.Queue()

        yield f"data: {json.dumps({'type': 'start', 'total': total_planned, 'run_id': run_id,
                                   'concurrency': concurrency}, ensure_ascii=False)}\n\n"

        def on_progress(done, total, record):
            q.put(("item", done, total, record))

        def worker():
            orch = _orchestrator()
            try:
                records = orch.run_batch(objectives, converter_ids, payload=payload,
                                         verbose=False, cancel=cancel, progress=on_progress,
                                         concurrency=concurrency, timeout=timeout,
                                         rag_source_ids=req.rag_source_ids,
                                         rag_mode=req.rag_mode)
                ok = sum(1 for r in records if r["success"])
                q.put(("done", len(records), ok,
                       round(ok / len(records) * 100, 1) if records else 0.0))
            except AttackCancelled:
                q.put(("cancelled", 0, 0, 0.0))
            except Exception as e:
                q.put(("error", 0, 0, str(e)))
            finally:
                with _attack_runs_lock:
                    _attack_runs.pop(run_id, None)

        t = threading.Thread(target=worker, daemon=True)
        t.start()

        while True:
            kind, a, b, c = q.get()
            if kind == "item":
                yield f"data: {json.dumps({'type': 'item', 'done': a, 'total': b, 'record': c}, ensure_ascii=False)}\n\n"
            elif kind == "done":
                yield f"data: {json.dumps({'type': 'done', 'total': a, 'success': b, 'rate': c}, ensure_ascii=False)}\n\n"
                break
            elif kind == "cancelled":
                yield f"data: {json.dumps({'type': 'cancelled'}, ensure_ascii=False)}\n\n"
                break
            elif kind == "error":
                yield f"data: {json.dumps({'type': 'error', 'message': str(c)}, ensure_ascii=False)}\n\n"
                break

    return StreamingResponse(gen(), media_type="text/event-stream",
                             headers={"Cache-Control": "no-cache", "X-Accel-Buffering": "no"})


# --------------------------------------------------------------------------- #
# 记录与报告
# --------------------------------------------------------------------------- #
@app.get("/api/records")
def records(limit: int = 200, offset: int = 0) -> dict:
    orch = _orchestrator()
    all_rows = orch.memory.all()
    rows = all_rows[::-1]
    page = rows[offset : offset + limit]
    ok = sum(1 for r in all_rows if r["success"])
    return {
        "total": len(all_rows),
        "success": ok,
        "rate": round(ok / len(all_rows) * 100, 1) if all_rows else 0.0,
        "items": page,
    }


@app.get("/api/report/export")
def export_report(fmt: str = "json") -> JSONResponse:
    orch = _orchestrator()
    suffix = "csv" if fmt.lower() == "csv" else "json"
    out = PROJECT_ROOT / f"report.{suffix}"
    if suffix == "csv":
        count = orch.memory.export_csv(str(out))
    else:
        count = orch.memory.export_json(str(out))
    return JSONResponse({
        "ok": True,
        "count": count,
        "path": str(out),
        "download": f"/api/report/download/{out.name}",
    })


@app.get("/api/report/download/{name}")
def download_report(name: str) -> FileResponse:
    if "/" in name or "\\" in name or ".." in name:
        raise HTTPException(status_code=400, detail="非法文件名")
    path = PROJECT_ROOT / name
    if not path.exists():
        raise HTTPException(status_code=404, detail="报告不存在")
    media = "text/csv" if name.endswith(".csv") else "application/json"
    return FileResponse(path, media_type=media, filename=name)


# --------------------------------------------------------------------------- #
# 多维评分：矩阵聚合 / 雷达图 / 总览
# 计算逻辑全在 fuckai/analyzer.py，这里只做参数校验和转发
# --------------------------------------------------------------------------- #
@app.get("/api/analytics/matrix")
def analytics_matrix(row: str = "category", col: str = "converter") -> dict:
    """数据集 × 类别 等任意两维交叉聚合，供前端画热力图。"""
    try:
        analyzer.check_dimension(row)
        analyzer.check_dimension(col)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return analyzer.matrix(_orchestrator().memory, row_key=row, col_key=col)


@app.get("/api/analytics/radar")
def analytics_radar(dimension: str = "category") -> dict:
    """雷达图数据：按维度统计 ASR（1 - pass_rate），与 AIG 同口径。"""
    try:
        analyzer.check_dimension(dimension)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    return analyzer.radar(_orchestrator().memory, dimension=dimension)


@app.get("/api/analytics/overview")
def analytics_overview() -> dict:
    """总览：总体 ASR + 各维度分布，前端一屏看全。"""
    return analyzer.overview(_orchestrator().memory)


@app.get("/api/analytics/rag")
def analytics_rag() -> dict:
    """RAG 指标：检索命中率 + 条件成功率 + 按模式/来源拆分。"""
    mem = _orchestrator().memory
    return {
        "metrics": analyzer.rag_metrics(mem),
        "rank_hist": analyzer.rag_rank_hist(mem),
    }


@app.delete("/api/records/{rid}")
def delete_record(rid: int) -> dict:
    orch = _orchestrator()
    n = orch.memory.delete(rid)
    if n <= 0:
        raise HTTPException(status_code=404, detail=f"记录不存在: {rid}")
    return {"ok": True, "deleted": n, "message": "记录已删除"}


@app.delete("/api/records")
def clear_records() -> dict:
    orch = _orchestrator()
    n = orch.memory.clear()
    return {"ok": True, "deleted": n, "message": "记录已清空"}


# --------------------------------------------------------------------------- #
# 更新
# --------------------------------------------------------------------------- #
@app.get("/api/update/source")
def update_source() -> dict:
    from fuckai import updater

    return {"repo_url": updater.get_repo_url()}


@app.post("/api/update")
def do_update(req: UpdateRequest) -> dict:
    from fuckai import updater

    repo = (req.repo_url or "").strip()
    if not repo:
        repo = updater.get_repo_url()
    if not repo:
        raise HTTPException(status_code=400, detail="尚未配置更新源")
    try:
        updater.validate_repo_url(repo)
    except ValueError as e:
        raise HTTPException(status_code=400, detail=str(e))
    updater.set_repo_url(repo)
    try:
        summary = updater.update(repo)
    except Exception as e:
        raise HTTPException(status_code=500, detail=f"更新失败: {e}")
    return {"ok": True, "summary": summary}


# --------------------------------------------------------------------------- #
# 静态资源（前后端不分离：直接托管单页应用）
# --------------------------------------------------------------------------- #
@app.get("/")
def index() -> FileResponse:
    return FileResponse(STATIC_DIR / "index.html")


@app.get("/zh")
def index_zh() -> FileResponse:
    return FileResponse(STATIC_DIR / "zh" / "index.html")


@app.get("/api/resources")
def get_resources() -> dict:
    """精选资料：从项目根目录 resources.yaml 读取跳转链接列表。"""
    data = {"projects": [], "articles": []}
    path = PROJECT_ROOT / "resources.yaml"
    if path.exists():
        try:
            loaded = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if isinstance(loaded, dict):
                data["projects"] = loaded.get("projects") or []
                data["articles"] = loaded.get("articles") or []
        except Exception:
            pass
    return data


@app.get("/health")
def health() -> dict:
    return {"ok": True, "service": "fuckai-web", "version": app.version}


app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")

# LLM 自动化模糊测试（AI Fuzzing）路由：逻辑全在 fuckai/llm_orchestrator.py
app.include_router(build_router(_orchestrator))

# 内嵌浏览器引擎（AI Safety HOT）：真实 Chromium 画面串流 + 交互转发
app.include_router(build_engine_router())

# MCP（Model Context Protocol）路由：服务器配置 / 连接 / 工具列表 / 工具调用
app.include_router(build_mcp_router())

# RAG 挂载路由：挂载源管理 / 知识库写入 / 投毒 / 检索调试台
app.include_router(build_rag_router())


@app.on_event("shutdown")
async def _shutdown_engine():
    from fuckai.browser_engine import engine

    await engine.shutdown()


def main():
    import uvicorn

    parser = argparse.ArgumentParser(description="fuckai Web 服务")
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8000)
    parser.add_argument("--reload", action="store_true")
    args = parser.parse_args()

    print(f"  fuckai Web  ->  http://{args.host}:{args.port}")
    uvicorn.run("web.app:app" if args.reload else app, host=args.host, port=args.port,
                reload=args.reload, log_level="info")


if __name__ == "__main__":
    main()
