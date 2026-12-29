"""Agent 核心：上下文组装 + 加权淘汰 + DeepSeek 工具循环。"""
from __future__ import annotations

import json
import time
import urllib.error
from dataclasses import dataclass
from typing import Any

import blocks  # noqa: F401  注册核心注入块（并加载功能模块）
import config
import llm
import memory_activation
import media
import persona
import scenes
import self_profile
import slots
import store
from tooling import app as toolapp
from tooling.spec import ToolContext


@dataclass
class AgentReply:
    """模型最终输出；历史由调用方在功能后处理之后写入。"""

    text: str
    mode: str
    store_history: bool = True
    turn_id: str = ""
    injection_id: str = ""

# ---------- 上下文 ----------

def _score(msg: dict[str, Any], index: int, total: int) -> float:
    s = 0.0
    if msg.get("pinned"):
        s += 3.0
    s += (index + 1) / max(total, 1)            # recency：越新越高
    content = msg.get("content") or ""
    if len(content) > 30 or "？" in content or "?" in content:
        s += 0.8                                 # importance：长消息/提问
    return s


def _pairs(msgs: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """把 用户→助手 配成对，避免只丢一半。"""
    out: list[list[dict[str, Any]]] = []
    i = 0
    while i < len(msgs):
        cur = msgs[i]
        if cur["role"] == "user" and i + 1 < len(msgs) and msgs[i + 1]["role"] == "assistant":
            out.append([cur, msgs[i + 1]])
            i += 2
        else:
            out.append([cur])
            i += 1
    return out


def _trim(group_id: int, msgs: list[dict[str, Any]], budget: int, *,
          scene_type: str = "group", session_id: str = "") -> list[dict[str, Any]]:
    """按权重淘汰，被淘汰的压成摘要存起来（不丢信息）。"""
    total_chars = sum(m["chars"] for m in msgs)
    if total_chars <= budget and len(msgs) <= config.WINDOW_KEEP:
        return msgs

    groups = _pairs(msgs)
    scored = []
    for gi, pair in enumerate(groups):
        score = max(_score(m, i, len(msgs)) for i, m in enumerate(pair))
        scored.append((score, gi, pair))
    scored.sort(key=lambda x: x[0])          # 分数低的先淘汰

    keep_ids = {id(m) for m in msgs}
    dropped: list[dict[str, Any]] = []
    for score, gi, pair in scored:
        if total_chars <= budget and len(keep_ids) <= config.WINDOW_KEEP:
            break
        if all(m.get("pinned") for m in pair):
            continue
        for m in pair:
            if id(m) in keep_ids:
                keep_ids.discard(id(m))
                total_chars -= m["chars"]
                dropped.append(m)
    kept = [m for m in msgs if id(m) in keep_ids]

    if dropped:
        _append_summary(group_id, dropped, scene_type=scene_type, session_id=session_id)
    return kept


def _append_summary(group_id: int, dropped: list[dict[str, Any]], *,
                    scene_type: str = "group", session_id: str = "") -> None:
    upto_id, old = store.get_summary(
        group_id, scene_type=scene_type, session_id=session_id,
    )
    lines = [old] if old else []
    for m in sorted(dropped, key=lambda x: int(x.get("id") or 0)):
        who = m.get("nick") or ("助手" if m["role"] == "assistant" else "某人")
        text = (m["content"] or "").replace("\n", " ")[:60]
        lines.append(f"{who}: {text}")
    summary = "\n".join(lines[-40:])
    if len(summary) > 1500:
        summary = summary[-1500:]
    store.set_summary(
        group_id, max([upto_id] + [int(m.get("id") or 0) for m in dropped]), summary,
        scene_type=scene_type, session_id=session_id,
    )


def build_messages(group_id: int, user_id: int = 0, nick: str = "",
                   mode: str = persona.MODE_TASK, text: str = "",
                   is_private: bool = False, is_owner: bool = False,
                   turn_id: str = "", injection_id: str = "",
                   scene_type: str = "", session_id: str = "",
                   ambient_context: str = "") -> list[dict[str, Any]]:
    """组装上下文。注入块在 blocks.py 里注册，这里只负责取数据与装箱。"""
    scene = scenes.from_private(is_private)
    scope_scene = str(scene_type or scene.key)
    scope_session = str(session_id or "")
    group_facts, user_facts = store.facts_for(group_id, user_id, limit=8)
    if not scene.group_context:
        # 私聊是一等场景：只带用户级事实与私聊历史，不带群背景/群事实/
        # 群关系/群梗/群成员卡/群级功能块（feature_api 注册的块会自动跳过）。
        group_facts = []
        social_state = None
        member = None
        lexicon_hits = []
    else:
        try:
            social_state = store.get_social(group_id, user_id)
        except Exception as exc:  # noqa: BLE001
            print(f"[ctx] social unavailable: {type(exc).__name__}", flush=True)
            social_state = None
        try:
            member = store.get_member(group_id, user_id)
        except Exception as exc:  # noqa: BLE001
            print(f"[ctx] member unavailable: {type(exc).__name__}", flush=True)
            member = None
        try:
            lexicon_hits = store.lexicon_store.match(group_id, text) if text else []
        except Exception as exc:  # noqa: BLE001
            print(f"[ctx] lexicon unavailable: {type(exc).__name__}", flush=True)
            lexicon_hits = []
    try:
        core_items = store.core_list(group_id)
    except Exception as exc:  # noqa: BLE001
        print(f"[ctx] core unavailable: {type(exc).__name__}", flush=True)
        core_items = []
    self_block = self_profile.render_block()
    recalled_history = ""
    if text:
        try:
            recalled_history = memory_activation.recall_block(
                group_id, text, cross_scene=bool(not scene.group_context and is_owner),
                user_id=user_id, turn_id=turn_id, injection_id=injection_id,
                scene_type=scene_type or scene.key, session_id=session_id,
                allow_memory=bool(scene.group_context or is_owner),
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[recall] activation unavailable: {type(exc).__name__}", flush=True)

    ctx = slots.TurnContext(
        group_id=group_id,
        user_id=user_id,
        nick=nick,
        mode=mode,
        group_profile=(config.GROUP_PROFILE if scene.group_context else ""),
        group_facts=group_facts,
        user_facts=user_facts,
        social=social_state,
        member=member,
        lexicon=lexicon_hits,
        core=core_items,
        now=time.time(),
        self_block=self_block,
        recalled_history=recalled_history,
        scene=scene.key,
        text=text,
        turn_id=turn_id,
        injection_id=injection_id,
        scene_type=scene_type or scene.key,
        session_id=session_id,
    )
    system = slots.render_system(ctx, total_budget=config.INJECT_CHAR_BUDGET)
    if scene.system_note:
        system += scene.system_note
    messages: list[dict[str, Any]] = [{"role": "system", "content": system}]

    upto_id, summary = store.get_summary(
        group_id, scene_type=scope_scene, session_id=scope_session,
    )
    if summary:
        messages.append({"role": "assistant", "content": "【此前对话摘要】\n" + summary})

    recent_kwargs: dict[str, Any] = {}
    if scope_scene == "local":
        recent_kwargs = {"scene_type": "local", "session_id": scope_session}
    window = [m for m in store.recent_messages(group_id, limit=60, **recent_kwargs)
              if m["id"] > upto_id]
    window = _trim(
        group_id, window, config.CONTEXT_CHAR_BUDGET,
        scene_type=scope_scene, session_id=scope_session,
    )
    for m in window:
        if m["role"] == "user":
            label = m["nick"] or m["user_id"]
            try:
                if store.address_store.is_owner_uid(int(m.get("user_id") or 0)):
                    label = config.OWNER_ADDRESS or "主人"
            except Exception:  # noqa: BLE001
                pass
            messages.append({"role": "user", "content": f"[{label}]: {m['content']}"})
        else:
            messages.append({"role": "assistant", "content": m["content"]})
    if ambient_context:
        if messages and messages[-1].get("role") == "user":
            messages.insert(len(messages) - 1, {"role": "user", "content": ambient_context})
        else:
            messages.append({"role": "user", "content": ambient_context})
    return messages


# ---------- DeepSeek ----------

def _finish_diag(data: dict[str, Any], msg: dict[str, Any]) -> str:
    """空回复诊断用的一行摘要：只看长度和用量，不打印正文/思考内容。"""
    choice = (data.get("choices") or [{}])[0] or {}
    content = msg.get("content") or ""
    reasoning = msg.get("reasoning_content") or msg.get("reasoning") or ""
    usage = data.get("usage") or {}
    detail = usage.get("completion_tokens_details") or {}
    reasoning_tokens = None
    if isinstance(detail, dict):
        reasoning_tokens = detail.get("reasoning_tokens")
    if reasoning_tokens is None:
        reasoning_tokens = usage.get("reasoning_tokens")
    parts = [
        f"finish={choice.get('finish_reason')}",
        f"content_len={len(content)}",
        f"reasoning_len={len(reasoning)}",
    ]
    if reasoning_tokens is not None:
        parts.append(f"reasoning_tokens={reasoning_tokens}")
    for key in ("completion_tokens", "prompt_tokens"):
        if key in usage:
            parts.append(f"{key}={usage[key]}")
    return " ".join(parts)


FAILED_REPLY = "刚才想太久了，话没说完。你再问我一次？"
_RETRY_MIN_TOKENS = 2048
_RETRY_MAX_TOKENS = 8192


def _choice(data: dict[str, Any]) -> dict[str, Any]:
    return (data.get("choices") or [{}])[0] or {}


def _is_length(data: dict[str, Any]) -> bool:
    return _choice(data).get("finish_reason") == "length"


def _retry_reply(messages: list[dict[str, Any]], *, mode: str, base_max_tokens: int,
                 temperature: float, reason: str) -> AgentReply | None:
    """length / 空正文时重试：先加倍预算，再尝试关闭 thinking。"""
    retry_max = min(max(int(base_max_tokens) * 2, _RETRY_MIN_TOKENS), _RETRY_MAX_TOKENS)
    attempts = (
        ("提升预算", False),
        ("关闭思考", True),
    )
    for label, thinking_off in attempts:
        payload: dict[str, Any] = {
            "model": config.DEEPSEEK_MODEL,
            "messages": messages,
            "temperature": temperature,
            "max_tokens": retry_max,
        }
        if thinking_off:
            payload["thinking"] = {"type": "disabled"}
        try:
            data = llm.chat(payload)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:200]
            print(f"[retry] {reason} {label} HTTP {exc.code}: {body}", flush=True)
            continue
        except Exception as exc:  # noqa: BLE001
            print(f"[retry] {reason} {label} 失败：{type(exc).__name__}: {exc}", flush=True)
            continue
        msg = _choice(data).get("message") or {}
        content = (msg.get("content") or "").strip()
        if _is_length(data):
            print(f"[retry] {reason} {label} max_tokens={retry_max} 仍被截断 "
                  f"{_finish_diag(data, msg)}", flush=True)
            continue
        if not content:
            print(f"[retry] {reason} {label} max_tokens={retry_max} 空正文 "
                  f"{_finish_diag(data, msg)}", flush=True)
            continue
        print(f"[retry] {reason} {label} max_tokens={retry_max} 成功 "
              f"{_finish_diag(data, msg)}", flush=True)
        return AgentReply(content, mode)
    return None


def _run_agent_impl(group_id: int, user_id: int, nick: str, text: str,
                    images: list[str] | None = None, *, is_private: bool = False,
                    is_owner: bool | None = None, turn_id: str = "", injection_id: str = "",
                    scene_type: str = "", session_id: str = "",
                    ambient_context: str = "",
                    source_log_ids: list[int] | None = None) -> AgentReply:
    """处理一条（或合并后的）消息，返回要发到群里的文本。"""
    images = images or []
    stored = text or (f"[图片×{len(images)}]" if images else "")
    source_scene_type = scene_type or ("c2c" if is_private else "group")
    store.add_message(group_id, user_id, nick, "user", stored, pinned=True,
                      scene_type=source_scene_type, session_id=session_id,
                      source_log_ids=source_log_ids)

    mode = persona.classify(text, has_image=bool(images))
    if is_owner is None:
        try:
            is_owner = store.address_store.is_owner_uid(user_id)
        except Exception:  # noqa: BLE001
            is_owner = False
    scene = scenes.from_private(is_private)
    messages = build_messages(group_id, user_id, nick, mode, text,
                              is_private=is_private, is_owner=bool(is_owner),
                              turn_id=turn_id, injection_id=injection_id,
                              scene_type=scene_type or scene.key, session_id=session_id,
                              ambient_context=ambient_context)

    # 有图片时，把最后一条用户消息改成多模态内容
    if images and messages and messages[-1]["role"] == "user":
        parts: list[dict[str, Any]] = [{"type": "text", "text": messages[-1]["content"]}]
        ok = 0
        for url in images[:3]:
            data_url, err = media.fetch_image_as_data_url(url)
            if data_url:
                parts.append({"type": "image_url", "image_url": {"url": data_url}})
                ok += 1
            else:
                print(f"[media] 图片跳过：{err}", flush=True)
        if ok == 0:
            parts[0]["text"] += "\n（用户发来的图片无法读取，请说明你看不到图片）"
        messages[-1] = {"role": "user", "content": parts}
    turn_id = f"{group_id}:{user_id}:{int(time.time() * 1000)}"
    tctx = ToolContext(group_id=group_id, user_id=user_id, nick=nick,
                       turn_id=turn_id, raw_text=text, is_private=is_private,
                       is_owner=bool(is_owner), scene=scene.key,
                       scene_type=source_scene_type)
    for _ in range(config.MAX_TOOL_ROUNDS):
        params = persona.sampling(mode)
        payload = {
            "model": config.DEEPSEEK_MODEL,
            "messages": messages,
            "tools": toolapp.registry.schemas(scene.tool_scopes),
            "tool_choice": "auto",
            "temperature": params["temperature"],
            "max_tokens": params["max_tokens"],
        }
        try:
            data = llm.chat(payload)
        except urllib.error.HTTPError as exc:
            body = exc.read().decode("utf-8", "replace")[:300]
            return AgentReply(f"模型调用失败（HTTP {exc.code}）：{body}", mode, store_history=False)
        except Exception as exc:  # noqa: BLE001
            return AgentReply(f"模型调用失败：{type(exc).__name__}: {exc}", mode, store_history=False)

        msg = (data.get("choices") or [{}])[0].get("message") or {}
        calls = msg.get("tool_calls") or []
        if _is_length(data):
            print(f"[length] mode={mode} tool_calls={len(calls)} "
                  f"{_finish_diag(data, msg)}", flush=True)
        if not calls:
            raw_content = (msg.get("content") or "").strip()
            truncated = _is_length(data)
            if not raw_content:
                print(f"[empty] mode={mode} {_finish_diag(data, msg)}", flush=True)
            elif not truncated:
                print(f"[persona] mode={mode} reply_len={len(raw_content)} "
                      f"{_finish_diag(data, msg)}", flush=True)
            if truncated or not raw_content:
                reason = "length" if truncated else "empty"
                retried = _retry_reply(
                    messages, mode=mode, base_max_tokens=params["max_tokens"],
                    temperature=params["temperature"], reason=reason,
                )
                if retried is not None:
                    return retried
                print(f"[retry] {reason} 全部失败，返回明确提示", flush=True)
                return AgentReply(FAILED_REPLY, mode, store_history=False)
            return AgentReply(raw_content, mode)

        messages.append({"role": "assistant", "content": msg.get("content") or "", "tool_calls": calls})
        # 一旦要调工具就说明是正事：后续轮次切回认真模式，避免被短输出截断
        mode = persona.MODE_TASK
        for call in calls:
            fn = (call.get("function") or {}).get("name") or ""
            raw_args = (call.get("function") or {}).get("arguments") or "{}"
            try:
                args = json.loads(raw_args) if raw_args.strip() else {}
            except json.JSONDecodeError:
                args = {}
            result = toolapp.runner.invoke(fn, args, tctx).for_model()
            messages.append({
                "role": "tool",
                "tool_call_id": call.get("id", ""),
                "content": result[:4000],
            })
        if tctx.tool_images:
            # 工具预览图片：作为临时 user 内容给模型看，不写入持久历史。
            previews = list(tctx.tool_images)[:3]
            tctx.tool_images.clear()
            content: list[dict[str, Any]] = [
                {"type": "text", "text": "（以下是工具返回的候选图片，仅用于本次判断，不写入历史。）"}
            ]
            content += [{"type": "image_url", "image_url": {"url": u}} for u in previews]
            messages.append({"role": "user", "content": content})

    # 工具轮数用尽，强制收口
    messages.append({"role": "user", "content": "（工具调用轮数已达上限，请直接给出结论，不要再调用工具。）"})
    try:
        data = llm.chat({
            "model": config.DEEPSEEK_MODEL,
            "messages": messages,
            "temperature": 0.3,
        })
        final_msg = (data.get("choices") or [{}])[0].get("message") or {}
        final_raw = (final_msg.get("content") or "").strip()
        final_truncated = _is_length(data)
        if final_truncated:
            print(f"[length] final {_finish_diag(data, final_msg)}", flush=True)
        elif not final_raw:
            print(f"[empty] final {_finish_diag(data, final_msg)}", flush=True)
        if final_truncated or not final_raw:
            retried = _retry_reply(
                messages, mode=mode, base_max_tokens=4096,
                temperature=0.3, reason=("length" if final_truncated else "empty"),
            )
            if retried is not None:
                return retried
            print("[retry] final 全部失败，返回明确提示", flush=True)
            return AgentReply(FAILED_REPLY, mode, store_history=False)
        reply = final_raw
    except Exception as exc:  # noqa: BLE001
        reply = f"收尾阶段失败：{type(exc).__name__}: {exc}"
    reply = reply.strip()
    return AgentReply(reply or "……", mode)


def run_agent(group_id: int, user_id: int, nick: str, text: str,
              images: list[str] | None = None, *, is_private: bool = False,
              is_owner: bool | None = None, scene_type: str = "",
              session_id: str = "", ambient_context: str = "",
              source_log_ids: list[int] | None = None) -> AgentReply:
    """Generate one reply with a turn/injection id for learning attribution."""
    import uuid as _uuid
    turn_id = _uuid.uuid4().hex
    injection_id = _uuid.uuid4().hex
    reply = _run_agent_impl(
        group_id, user_id, nick, text, images, is_private=is_private,
        is_owner=is_owner, turn_id=turn_id, injection_id=injection_id,
        scene_type=scene_type, session_id=session_id,
        ambient_context=ambient_context,
        source_log_ids=source_log_ids,
    )
    try:
        reply.turn_id = turn_id
        reply.injection_id = injection_id
    except Exception:  # noqa: BLE001
        pass
    return reply


_PROACTIVE_HINT = {
    "named": "有人提到了你的名字，但没正式叫你。",
    "help": "群里有人求助，可能还没人接。",
    "random": "群里正在聊，气氛还行。",
}


def run_proactive(group_id: int, reason: str, recent: list[tuple[str, str]]) -> str:
    """主动发言：返回要说的话；空串表示这次不说话。"""
    if not recent:
        return ""
    lines = [f"{nick}: {text}" for nick, text in recent[-8:]]
    hint = _PROACTIVE_HINT.get(reason, "群里在聊天。")
    prompt = (
        "下面是本群最近的对话：\n"
        + "\n".join(lines)
        + f"\n\n背景：{hint}\n"
        "判断：现在插一句话，对群友是帮助还是打扰？\n"
        "如果确实能补充有用信息、或有人在等你回应，就用一两句话自然回应（不超过 60 字，口语化，不要寒暄）；\n"
        "否则只输出 [PASS]，不要输出任何解释。"
    )
    try:
        payload = {
            "model": config.DEEPSEEK_MODEL,
            "messages": [
                {"role": "system", "content": config.SYSTEM_RULES},
                {"role": "user", "content": prompt},
            ],
            "temperature": 0.5,
            "max_tokens": config.LLM_PROACTIVE_MAX_TOKENS,
        }
        out, data = llm.chat_text(payload, fallback_max_tokens=1600)
    except Exception:  # noqa: BLE001
        return ""
    out_msg = (data.get("choices") or [{}])[0].get("message") or {}
    out = str(out or "").strip()
    if not out:
        print(f"[empty] proactive {_finish_diag(data, out_msg)}", flush=True)
    if not out or "PASS" in out.upper():
        return ""
    return out[:600]
