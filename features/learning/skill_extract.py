"""自动/主人触发的技能草稿结构化提炼（不绑任务、不验证、只更新 draft）。"""
from __future__ import annotations

import json
import re
import time
from typing import Any

import config
import feature_api
import llm
import store

_TRIGGER = "skill_extract"
_TRIGGER_REFINE = "skill_refine"
_TRIGGER_SUGGEST = "skill_suggest"
_SYSTEM_REFINE = """你是小蓝鱼的技能复盘整理器。根据一条已经通过两个不同 task_name 成功验证的
procedure 技能，以及这些本地任务的真实执行轨迹（任务名、退出码、stdout/stderr 摘要），
提出一版更具体、可复用的步骤与适用条件。只依据材料，不要新增未出现过的工具权限、
命令或秘密；只输出严格 JSON：{"when_to_use":"...","steps":["..."],"required_tools":["..."]}。
steps 1–6 条，每条 4–100 字；不要输出 Markdown。"""
_SYSTEM = """你是小蓝鱼的学习整理子程序，要把一条“procedure 软经验”整理成简短可执行技能草稿。
只依据材料，不要编造具体工具权限、命令、秘密或经历；不要改自我/价值观/规则。
只输出严格 JSON，不要 Markdown：
{"when_to_use":"适用条件一句话","steps":["步骤1","步骤2"],
"required_tools":["可选：所需工具类型"]}
限制：steps 1–6 条，每条 4–100 字；when_to_use ≤120 字；required_tools 可空数组。
如果材料只是模糊想法、无法形成可执行步骤，返回 {"when_to_use":"","steps":[],"required_tools":[]}。"""


def _clean(v: Any, limit: int) -> str:
    return re.sub(r"\s+", " ", str(v or "")).strip()[:limit]


def _parse(raw: str) -> dict[str, Any]:
    s = str(raw or "").strip()
    if s.startswith("```"):
        s = re.sub(r"^```[a-zA-Z]*\s*", "", s)
        s = re.sub(r"\s*```$", "", s)
    start, end = s.find("{"), s.rfind("}")
    if start < 0 or end <= start:
        raise ValueError("no_json_object")
    data = json.loads(s[start:end + 1])
    if not isinstance(data, dict):
        raise ValueError("not_object")
    return data


def _validated(data: dict[str, Any]) -> tuple[str, list[str], list[str], bool]:
    when = _clean(data.get("when_to_use"), 120)
    raw_steps = data.get("steps")
    steps = []
    if isinstance(raw_steps, list):
        for x in raw_steps[:6]:
            t = _clean(x, 100)
            if 3 <= len(t) and t not in steps:
                steps.append(t)
    raw_tools = data.get("required_tools")
    tools = []
    if isinstance(raw_tools, list):
        for x in raw_tools[:8]:
            t = _clean(x, 60)
            if t and t not in tools:
                tools.append(t)
    elif isinstance(raw_tools, str):
        t = _clean(raw_tools, 200)
        if t:
            tools = [t]
    ok = bool(when) and bool(steps)
    return when, steps, tools, ok


def extract_skill_draft(note_id: int, *, now: float | None = None,
                        force: bool = False) -> dict[str, Any]:
    stamp = time.time() if now is None else float(now)
    skill = store.learning_store.get_skill(int(note_id))
    if not skill or skill.get("status") != "draft":
        return {"status": "skipped", "reason": "not_a_draft"}
    if bool(skill.get("extracted_ok")) and not force:
        return {"status": "skipped", "reason": "already_extracted"}
    note = store.learning_store.get_note(int(note_id))
    if not note:
        return {"status": "skipped", "reason": "note_missing"}
    lines = [
        "procedure 笔记：" + str(note.get("text") or ""),
        "情境：" + str(note.get("situation") or ""),
        "证据：" + str(note.get("evidence") or ""),
    ]
    links = store.learning_store.list_links(int(note_id))
    if links:
        lines.append("证据片段：")
        lines += ["- " + str(x.get("quote") or "")[:120] for x in links[:4] if x.get("quote")]
    feedback = store.learning_store.list_feedback(note_id=int(note_id), limit=5)
    if feedback:
        lines.append("反馈：" + "；".join(
            f"{x.get('actor_type')}:{x.get('verdict')}" for x in feedback[:5]))
    payload = {
        "model": config.DEEPSEEK_MODEL,
        "messages": [{"role": "system", "content": _SYSTEM},
                     {"role": "user", "content": "\n".join(lines)}],
        "temperature": 0.2, "max_tokens": 600,
    }
    started = time.time()
    try:
        raw, data = llm.chat_text(payload, fallback_max_tokens=1200)
        parsed = _validated(_parse(raw))
    except Exception as exc:  # noqa: BLE001
        try:
            store.learning_store.update_skill_extraction(
                int(note_id), when_to_use=str(skill.get("when_to_use") or ""),
                steps=json.loads(skill.get("steps_json") or "[]"),
                required_tools=str(skill.get("required_tools") or ""), ok=False, now=stamp,
            )
            store.learning_store.add_run(
                0, trigger=_TRIGGER, window_start=stamp, window_end=stamp,
                status="error", error=type(exc).__name__, now=stamp,
                sources=f"learning_skill_draft:{int(note_id)}", model_calls=1,
                duration_ms=int((time.time() - started) * 1000), notes_touched=1,
            )
        except Exception:  # noqa: BLE001
            pass
        print(f"[learning] 技能草稿提炼失败 #{note_id}: {type(exc).__name__}", flush=True)
        return {"status": "error"}
    when, steps, tools, ok = parsed
    if not ok:
        # valid response but no actionable steps: mark attempt to avoid repeated calls for a day
        try:
            store.learning_store.update_skill_extraction(
                int(note_id), when_to_use=str(skill.get("when_to_use") or ""),
                steps=json.loads(skill.get("steps_json") or "[]"),
                required_tools=str(skill.get("required_tools") or ""), ok=False, now=stamp,
            )
        except Exception:  # noqa: BLE001
            pass
        return {"status": "empty"}
    if not store.learning_store.update_skill_extraction(
        int(note_id), when_to_use=when, steps=steps,
        required_tools="，".join(tools), ok=True, now=stamp,
    ):
        return {"status": "skipped", "reason": "draft_changed"}
    usage = data.get("usage") if isinstance(data, dict) else {}
    tokens = int((usage or {}).get("total_tokens") or 0) if isinstance(usage, dict) else 0
    store.learning_store.add_run(
        0, trigger=_TRIGGER, window_start=stamp, window_end=stamp, status="ok",
        summary=f"steps={len(steps)} tools={len(tools)}", now=stamp,
        sources=f"learning_skill_draft:{int(note_id)}", model_calls=1, tokens_used=tokens,
        duration_ms=int((time.time() - started) * 1000), notes_touched=1,
    )
    return {"status": "ok", "note_id": int(note_id), "steps": steps, "when_to_use": when,
            "required_tools": tools}


def maybe_extract(now: float | None = None) -> int:
    if not config.LEARNING_ENABLED:
        return 0
    stamp = time.time() if now is None else float(now)
    cap = int(getattr(config, "LEARNING_SKILL_EXTRACT_MAX_PER_DAY", 4))
    if store.learning_store.count_runs_by_trigger(_TRIGGER, stamp - 86400) >= max(0, cap):
        return 0
    drafts = store.learning_store.skill_drafts_needing_extraction(limit=1, now=stamp)
    if not drafts:
        return 0
    result = extract_skill_draft(int(drafts[0]["note_id"]), now=stamp)
    return 1 if result.get("status") in ("ok", "empty", "error") else 0


def refine_from_trajectories(note_id: int, *, now: float | None = None,
                              force: bool = False) -> dict[str, Any]:
    stamp = time.time() if now is None else float(now)
    skill = store.learning_store.get_skill(int(note_id))
    if not skill or skill.get("status") not in ("trial", "validated"):
        return {"status": "skipped", "reason": "not_a_verified_skill"}
    if bool(skill.get("trajectory_refine_ok")) and not force:
        return {"status": "skipped", "reason": "already_refined"}
    runs = store.learning_store.skill_success_runs(int(note_id), limit=8)
    names = {str(x.get("task_name") or "") for x in runs if x.get("task_name")}
    if len(names) < 2:
        return {"status": "skipped", "reason": "need_two_distinct_success_tasks"}
    lines = [
        "procedure 笔记：" + str((store.learning_store.get_note(int(note_id)) or {}).get("text") or ""),
        "当前 when_to_use：" + str(skill.get("when_to_use") or ""),
        "当前 steps：" + str(skill.get("steps_json") or "[]"),
        "已验证任务：" + "、".join(sorted(names)),
        "成功轨迹摘要：",
    ]
    for run in runs[:6]:
        line = f"- {run.get('task_name')} outcome={run.get('outcome')}"
        local = store.local_tasks_store.get_run(
            int(run.get("local_task_run_id") or 0),
            assistant_id=store.learning_store.ASSISTANT_ID,
        )
        if local:
            line += (f" status={local.get('status')} exit={local.get('exit_code')}"
                     f" stdout={str(local.get('stdout_excerpt') or '')[:240]}"
                     f" stderr={str(local.get('stderr_excerpt') or '')[:120]}")
        lines.append(line)
    started = time.time()
    try:
        raw, data = llm.chat_text({
            "model": config.DEEPSEEK_MODEL,
            "messages": [{"role": "system", "content": _SYSTEM_REFINE},
                         {"role": "user", "content": "\n".join(lines)}],
            "temperature": 0.2, "max_tokens": 600,
        }, fallback_max_tokens=1200)
        when, steps, tools, _ok = _validated(_parse(raw))
        if not when:
            when = str(skill.get("when_to_use") or "")[:120]
        if not steps:
            raise ValueError("empty_steps")
        if not store.learning_store.refine_skill_structure(
            int(note_id), when_to_use=when, steps=steps,
            required_tools="，".join(tools) or str(skill.get("required_tools") or ""), now=stamp,
        ):
            return {"status": "skipped", "reason": "skill_changed"}
    except Exception as exc:  # noqa: BLE001
        try:
            store.learning_store.mark_skill_refine_attempt(int(note_id), ok=False, now=stamp)
            store.learning_store.add_run(
                0, trigger=_TRIGGER_REFINE, window_start=stamp, window_end=stamp, status="error",
                error=type(exc).__name__, now=stamp, sources=f"learning_skill:{int(note_id)}",
                model_calls=1, duration_ms=int((time.time() - started) * 1000), notes_touched=1,
            )
        except Exception:  # noqa: BLE001
            pass
        print(f"[learning] 技能轨迹提炼失败 #{note_id}: {type(exc).__name__}", flush=True)
        return {"status": "error"}
    usage = data.get("usage") if isinstance(data, dict) else {}
    tokens = int((usage or {}).get("total_tokens") or 0) if isinstance(usage, dict) else 0
    store.learning_store.add_run(
        0, trigger=_TRIGGER_REFINE, window_start=stamp, window_end=stamp, status="ok",
        summary=f"steps={len(steps)}", now=stamp, sources=f"learning_skill:{int(note_id)}",
        model_calls=1, tokens_used=tokens, duration_ms=int((time.time() - started) * 1000),
        notes_touched=1,
    )
    return {"status": "ok", "note_id": int(note_id), "steps": steps, "when_to_use": when,
            "required_tools": tools}


def maybe_refine_validated(now: float | None = None) -> int:
    if not config.LEARNING_ENABLED:
        return 0
    stamp = time.time() if now is None else float(now)
    cap = int(getattr(config, "LEARNING_SKILL_REFINE_MAX_PER_DAY", 2))
    if store.learning_store.count_runs_by_trigger(_TRIGGER_REFINE, stamp - 86400) >= max(0, cap):
        return 0
    skills = store.learning_store.skills_needing_trajectory_refinement(limit=1, now=stamp)
    if not skills:
        return 0
    result = refine_from_trajectories(int(skills[0]["note_id"]), now=stamp)
    return 1 if result.get("status") in ("ok", "error") else 0


_SYSTEM_SUGGEST = """你是小蓝鱼的任务绑定建议器。给定一个 procedure 技能草稿，以及主人
已经在本机预授权任务模板 catalog，只能从 catalog 的 task_name 中选择最多 3 个可能用于
验证该技能的模板。不能发明任务名，不能运行任务，不能修改 task_names/权限。
只输出严格 JSON：{"suggested_tasks":["task_name"],"reason":"不超过100字"}。
如果没有合适模板，输出 {"suggested_tasks":[],"reason":"..."}。"""


def _available_task_catalog(available_tasks: list[dict[str, Any]] | None = None) -> list[dict[str, str]]:
    if available_tasks is not None:
        raw = available_tasks
    else:
        try:
            raw = feature_api.collect("local_task_catalog", None)
        except Exception:  # noqa: BLE001
            raw = []
    out = []
    for x in raw or []:
        if isinstance(x, dict):
            name = str(x.get("task_name") or x.get("name") or "").strip()
            desc = str(x.get("description") or "").strip()
        else:
            name, desc = str(x or "").strip(), ""
        if name and name not in {y["task_name"] for y in out}:
            out.append({"task_name": name[:120], "description": desc[:200]})
    return out


def suggest_task_bindings(note_id: int, *, now: float | None = None, force: bool = False,
                           available_tasks: list[dict[str, Any]] | None = None) -> dict[str, Any]:
    stamp = time.time() if now is None else float(now)
    skill = store.learning_store.get_skill(int(note_id))
    if not skill or skill.get("status") != "draft":
        return {"status": "skipped", "reason": "not_a_draft"}
    if skill.get("suggested_at") is not None and not force:
        return {"status": "skipped", "reason": "already_suggested"}
    catalog = _available_task_catalog(available_tasks)
    if not catalog:
        store.learning_store.record_skill_suggestions(
            int(note_id), [], "no_enabled_task_catalog", now=stamp)
        return {"status": "skipped", "reason": "no_tasks"}
    lines = [
        "技能草稿：",
        "text=" + str((store.learning_store.get_note(int(note_id)) or {}).get("text") or ""),
        "when_to_use=" + str(skill.get("when_to_use") or ""),
        "steps=" + str(skill.get("steps_json") or "[]"),
        "已授权任务模板：",
    ]
    lines += [f"- {x['task_name']}：{x['description']}" for x in catalog]
    started = time.time()
    try:
        raw, data = llm.chat_text({
            "model": config.DEEPSEEK_MODEL,
            "messages": [{"role": "system", "content": _SYSTEM_SUGGEST},
                         {"role": "user", "content": "\n".join(lines)}],
            "temperature": 0.0, "max_tokens": 260,
        }, fallback_max_tokens=600)
        parsed = _parse(raw)
        allowed = {x["task_name"] for x in catalog}
        raw_names = parsed.get("suggested_tasks") if isinstance(parsed, dict) else []
        names = []
        if isinstance(raw_names, list):
            for n in raw_names[:3]:
                s = str(n or "").strip()
                if s in allowed and s not in names:
                    names.append(s)
        reason = _clean(parsed.get("reason") if isinstance(parsed, dict) else "", 200)
    except Exception as exc:  # noqa: BLE001
        store.learning_store.record_skill_suggestions(
            int(note_id), [], "suggest_error:" + type(exc).__name__, now=stamp)
        store.learning_store.add_run(
            0, trigger=_TRIGGER_SUGGEST, window_start=stamp, window_end=stamp, status="error",
            error=type(exc).__name__, now=stamp, sources=f"learning_skill:{int(note_id)}",
            model_calls=1, duration_ms=int((time.time() - started) * 1000), notes_touched=1,
        )
        return {"status": "error"}
    store.learning_store.record_skill_suggestions(int(note_id), names, reason, now=stamp)
    usage = data.get("usage") if isinstance(data, dict) else {}
    tokens = int((usage or {}).get("total_tokens") or 0) if isinstance(usage, dict) else 0
    store.learning_store.add_run(
        0, trigger=_TRIGGER_SUGGEST, window_start=stamp, window_end=stamp, status="ok",
        summary=f"suggested={','.join(names) or '-'}"[:500], now=stamp,
        sources=f"learning_skill:{int(note_id)}", model_calls=1, tokens_used=tokens,
        duration_ms=int((time.time() - started) * 1000), notes_touched=1,
    )
    return {"status": "ok", "suggested_tasks": names, "reason": reason}


def maybe_suggest_task_bindings(now: float | None = None) -> int:
    if not config.LEARNING_ENABLED:
        return 0
    stamp = time.time() if now is None else float(now)
    cap = int(getattr(config, "LEARNING_SKILL_SUGGEST_MAX_PER_DAY", 4))
    if store.learning_store.count_runs_by_trigger(_TRIGGER_SUGGEST, stamp - 86400) >= max(0, cap):
        return 0
    drafts = store.learning_store.skill_drafts_needing_task_suggestion(limit=1)
    if not drafts:
        return 0
    res = suggest_task_bindings(int(drafts[0]["note_id"]), now=stamp)
    return 1 if res.get("status") in ("ok", "error") else 0
