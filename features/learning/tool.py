"""学习层主人工具：查看/遗忘软笔记，手动触发整理。"""
from __future__ import annotations

import json
import time
from typing import Any

import config
import store
from tooling.spec import ToolContext, tool

from . import dream, reflection, research, skill_extract

_KIND_LABEL = {
    "observation": "观察", "hypothesis": "假设",
    "procedure": "做法", "interest": "想学",
}


def _owner(ctx: ToolContext) -> bool:
    return bool(getattr(ctx, "is_owner", False))


def _line(note: dict[str, Any]) -> str:
    label = _KIND_LABEL.get(str(note.get("kind") or ""), str(note.get("kind") or ""))
    conf = int(round(float(note.get("confidence") or 0.0) * 100))
    text = str(note.get("text") or "").strip()
    return (f"#{note.get('id')} [{note.get('status')} · {label} · {conf}%] {text}"
            f"（来源 {note.get('source_scene_type') or '?'}:{note.get('source_scene_id') or '?'}，"
            f"曝光 {int(note.get('times_used') or 0)} 次）")


@tool(
    name="learning_notes",
    description=(
        "仅主人私聊可用：查看助手最近的软学习笔记（观察/假设/做法/想学）。这些不是硬规则；"
        "可按 status 或 kind 筛选。需要整理新的经历用 learning_dream_now。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "status": {"type": "string", "enum": ["candidate", "trial", "active", "dormant", "retired", "rejected"]},
            "kind": {"type": "string", "enum": ["observation", "hypothesis", "procedure", "interest"]},
            "limit": {"type": "integer", "description": "最多返回条数，默认 15，最多 30"},
        },
    },
    timeout=5, max_chars=2600, scope=("private",),
)
def learning_notes(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        limit = max(1, min(int(args.get("limit", 15)), 30))
    except (TypeError, ValueError):
        limit = 15
    status = str(args.get("status") or "").strip() or None
    kind = str(args.get("kind") or "").strip() or None
    rows = store.learning_store.list_notes(status=status, kind=kind, limit=limit)
    if not rows:
        return "还没有学习笔记。可以先用 learning_dream_now 让我整理最近群聊。"
    return "【我的软学习笔记】\n" + "\n".join(_line(r) for r in rows)


@tool(
    name="learning_forget",
    description="仅主人私聊可用：把一条软学习笔记标记为不用（rejected），之后不再召回；记录保留供回查。",
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_forget(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if not store.learning_store.set_status(nid, "rejected"):
        return "没有这条笔记，或已经改过了。"
    return f"已把学习笔记 #{nid} 标记为不用，之后不会再召回。"


@tool(
    name="learning_accept",
    description="仅主人私聊可用：把一条候选软学习笔记（candidate）启用为 active，之后可被按需召回。",
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_accept(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if not store.learning_store.set_status(nid, "active"):
        return "没有这条笔记，或已经改过了。"
    return f"已启用学习笔记 #{nid}，之后会在相关话题里作为软经验参考。"


@tool(
    name="learning_feedback",
    description=(
        "仅主人私聊可用：对一条软学习笔记给出明确反馈。helpful=有用；harmful=有害/不合适；"
        "corrected=主人纠正（记录反馈并立即将该笔记否决停用，可恢复）。这不是审批队列，"
        "只是监护人纠错。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "note_id": {"type": "integer"},
            "verdict": {"type": "string", "enum": ["helpful", "harmful", "corrected"]},
            "text": {"type": "string", "description": "可选：主人纠正/理由"},
        },
        "required": ["note_id", "verdict"],
    },
    timeout=5, max_chars=400, scope=("private",),
)
def learning_feedback(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    verdict = str(args.get("verdict") or "").strip().lower()
    if verdict not in ("helpful", "harmful", "corrected"):
        return "反馈类型不对。"
    note = store.learning_store.get_note(nid)
    if not note:
        return "没有这条笔记。"
    raw = str(args.get("text") or "").strip()[:500]
    store.learning_store.record_feedback(
        nid, verdict, actor_type="owner", actor_id=int(getattr(ctx, "user_id", 0) or 0),
        raw_text=raw, evidence="owner_tool", now=None,
    )
    if verdict in ("corrected", "harmful"):
        store.learning_store.set_status(nid, "rejected")
        return f"已记录主人反馈，并停用学习笔记 #{nid}；记录保留，可恢复。"
    return f"已记录：学习笔记 #{nid} 被主人认为有用。"


@tool(
    name="learning_summary",
    description="仅主人私聊可用：查看学习成长摘要（各状态数量、近 7 天反馈概览、进行中的试用）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=1000, scope=("private",),
)
def learning_summary(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    s = store.learning_store.summary()
    statuses = "，".join(f"{k}:{v}" for k, v in sorted(s["statuses"].items())) or "暂无"
    fb = "，".join(f"{k}:{v}" for k, v in sorted(s["feedback_7d"].items())) or "暂无"
    return (f"学习成长摘要\n状态：{statuses}\n近 7 天反馈：{fb}\n"
            f"进行中的试用：{s['running_trials']} 条\n"
            "默认不推送；需要纠正或查看请使用主人学习工具。")


@tool(
    name="learning_promote",
    description=(
        "仅主人私聊可用：把一条已生效的软笔记脱敏后提升为跨场景可见。"
        "必须显式给出目标场景键列表（如 group:123456）；只批准笔记摘要，不复制证据摘录；"
        "新接入场景不会自动包含，可随时撤销。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "note_id": {"type": "integer"},
            "target_scene_keys": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["note_id", "target_scene_keys"],
    },
    timeout=5, max_chars=500, scope=("private",),
)
def learning_promote(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    note = store.learning_store.get_note(nid)
    if not note or note.get("status") != "active":
        return "只有 active 的软笔记才能提升为跨场景。"
    keys = args.get("target_scene_keys")
    if not isinstance(keys, list) or not keys:
        return "请给出目标场景键列表。"
    clean = []
    for k in keys:
        k = str(k or "").strip()
        if ":" in k and k not in clean:
            clean.append(k)
    if not clean:
        return "目标场景键格式不对。"
    store.learning_store.promote_visibility(nid, clean, approved_by=int(getattr(ctx, "user_id", 0) or 0))
    return f"已把学习笔记 #{nid} 的脱敏摘要提升为跨场景可见：{', '.join(clean)}。"


@tool(
    name="learning_reflect_now",
    description=(
        "仅主人私聊可用：立即触发一次“有意反思”。只允许修订成长字段"
        "（自我叙事/看重的事/目标/兴趣）；称呼和身份不改，大幅改写会变成待确认提案。"
        "通常每周自动一次，这属于主人主动要求。"
    ),
    parameters={"type": "object", "properties": {}},
    timeout=90, max_chars=500, scope=("private",),
)
def learning_reflect_now(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        result = reflection.run_reflection(now=time.time())
    except Exception as exc:  # noqa: BLE001
        return f"这次反思没完成（{type(exc).__name__}），未改动自我。"
    if result.get("status") == "empty":
        return "最近没有足够的经历供有意反思，本次不改自我。"
    return (f"有意反思完成：应用了 {result.get('applied', 0)} 处成长修订，"
            f"{result.get('pending', 0)} 条大幅改动待主人确认（可回滚）。")


@tool(
    name="learning_restore",
    description="仅主人私聊可用：恢复一条被否决/退役/休眠的软学习笔记到 candidate，重新走 trial 验证；记录保留。",
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_restore(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if not store.learning_store.restore_note(nid):
        return "没有可恢复的笔记（需要是 rejected/retired/dormant）。"
    return f"已把学习笔记 #{nid} 恢复为 candidate，之后可重新进入试用。"


@tool(
    name="learning_delete_local_history",
    description=(
        "仅主人私聊可用：删除本机终端对话原文。可按 session_id、日期 YYYY-MM-DD，"
        "或 all=true 删除全部本机场景消息；不会删除群聊/私聊，不影响已存在的学习摘录。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "session_id": {"type": "string"},
            "date": {"type": "string", "description": "YYYY-MM-DD"},
            "all": {"type": "boolean"},
        },
    },
    timeout=10, max_chars=300, scope=("private",),
)
def learning_delete_local_history(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    delete_all = bool(args.get("all"))
    session_id = str(args.get("session_id") or "").strip()
    date = str(args.get("date") or "").strip()
    if not (delete_all or session_id or date):
        return "请给出 session_id、date 或 all=true，不能无范围删除。"
    n = store.messages_store.delete_local(session_id=session_id, date=date, delete_all=delete_all)
    return f"已删除 {n} 条本机对话消息。"


@tool(
    name="learning_skill_prepare",
    description=(
        "仅主人私聊可用：把一条 procedure 笔记绑定为技能试用，并指定允许用于验证的"
        "本机预授权任务模板名列表（task_names）。任务结果由 local_task_run 的客观退出码"
        "自动写入；两个不同任务类型成功且无主人纠正后转为 validated。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "note_id": {"type": "integer"},
            "task_names": {"type": "array", "items": {"type": "string"}},
            "when_to_use": {"type": "string"},
            "steps": {"type": "array", "items": {"type": "string"}},
        },
        "required": ["note_id", "task_names"],
    },
    timeout=5, max_chars=500, scope=("private",),
)
def learning_skill_prepare(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    names = args.get("task_names")
    if not isinstance(names, list) or not names:
        return "请给出允许验证的本地任务模板名列表。"
    steps = args.get("steps") if isinstance(args.get("steps"), list) else None
    sid = store.learning_store.prepare_skill(
        nid, [str(x) for x in names], when_to_use=str(args.get("when_to_use") or ""),
        steps=steps,
    )
    if sid is None:
        return "只有未否决/未退役的 procedure 笔记才能准备成技能。"
    return f"已把笔记 #{nid} 绑定为技能试用（绑定 {len(names)} 个任务模板）；版本已记录。"


@tool(
    name="learning_skill_rollback",
    description="仅主人私聊可用：把技能/笔记的步骤与任务绑定回退到上一版本。",
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=5, max_chars=400, scope=("private",),
)
def learning_skill_rollback(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if not store.learning_store.rollback_skill(nid):
        return "没有可回退的技能版本，或该笔记没有技能记录。"
    return f"已把笔记 #{nid} 的技能回退到上一版本（状态回到 trial）。"


@tool(
    name="learning_skills",
    description="仅主人私聊可用：查看结构化技能、绑定的任务模板名、版本与状态（draft/trial/validated/retired）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=2500, scope=("private",),
)
def learning_skills(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    rows = store.learning_store.list_skills(limit=50)
    if not rows:
        return "还没有结构化技能。"
    lines = ["【结构化技能】"]
    for r in rows:
        try:
            sugg = json.loads(r.get("suggested_tasks") or "[]")
        except Exception:  # noqa: BLE001
            sugg = []
        hint = f" 建议任务={','.join(sugg)}" if sugg else ""
        lines.append(
            f"- 笔记#{r.get('note_id')} [{r.get('status')} v{r.get('version')}] "
            f"任务={','.join(r.get('task_names_list') or []) or '未绑定'}："
            f"{str(r.get('when_to_use') or '')[:120]}{hint}"
        )
    return "\n".join(lines)[:2400]


@tool(
    name="learning_skill_extract",
    description=(
        "仅主人私聊可用：立即用 LLM 把一条技能草稿（draft）重新提炼为结构化步骤/"
        "适用条件/所需工具。只更新 draft，不绑定任务、不改变 validated 状态。"
    ),
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=90, max_chars=500, scope=("private",),
)
def learning_skill_extract(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    res = skill_extract.extract_skill_draft(nid, force=True)
    if res.get("status") == "ok":
        return f"已提炼技能草稿 #{nid}：{len(res.get('steps') or [])} 步；when={res.get('when_to_use', '')}"
    if res.get("status") == "empty":
        return "材料不足以形成结构化步骤，草稿保持原状。"
    if res.get("status") == "error":
        return "提炼这次没有成功，草稿保持原样。"
    return "没有可提炼的 draft 技能（或状态已变化）。"


@tool(
    name="learning_skill_refine",
    description=(
        "仅主人私聊可用：根据一条已验证技能的最近成功任务轨迹，让 LLM 再提炼一版"
        "步骤/适用条件。会归档旧版本并递增版本，但保持原 trial/validated 状态，不自动改任务绑定。"
    ),
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=90, max_chars=500, scope=("private",),
)
def learning_skill_refine(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    res = skill_extract.refine_from_trajectories(nid, force=True)
    if res.get("status") == "ok":
        return f"已按成功任务轨迹重提炼技能 #{nid}：{len(res.get('steps') or [])} 步，版本 +1。"
    return "没有足够成功任务轨迹或当前技能状态不可提炼。"


@tool(
    name="learning_skill_suggest",
    description=(
        "仅主人私聊可用：让 LLM 从已授权本机任务模板中，为一条 draft 技能建议最多 3 个"
        "可能的验证任务。只写建议字段，不修改 task_names/status，不执行任务。"
    ),
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}},
        "required": ["note_id"],
    },
    timeout=90, max_chars=500, scope=("private",),
)
def learning_skill_suggest(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    res = skill_extract.suggest_task_bindings(nid, force=True)
    if res.get("status") == "ok":
        names = res.get("suggested_tasks") or []
        return f"技能 #{nid} 的建议任务：{', '.join(names) or '无'}；仅建议，未绑定。"
    if res.get("status") == "skipped" and res.get("reason") == "no_tasks":
        return "当前没有已启用任务模板可建议。"
    return "当前技能不是 draft 或建议失败，未改任何绑定。"


@tool(
    name="learning_curiosities",
    description="仅主人私聊可用：查看助手的兴趣/好奇队列（interest 类笔记，只供以后探索，不会自动注入或触发对外动作）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=1800, scope=("private",),
)
def learning_curiosities(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    rows = store.learning_store.list_curiosities(limit=20)
    if not rows:
        return "还没有好奇队列条目。"
    return "【好奇队列（不会自动注入）】\n" + "\n".join(_line(r) for r in rows)


@tool(
    name="learning_curiosity_prompts",
    description="仅主人私聊可用：查看最近的低频内部好奇探索提示（只供留意/询问，不自动执行工具或对外动作）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=1500, scope=("private",),
)
def learning_curiosity_prompts(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    rows = store.learning_store.list_curiosity_runs(limit=5)
    if not rows:
        return "还没有好奇探索提示。"
    lines = ["【最近的好奇探索提示（无对外动作）】"]
    for r in rows:
        lines.append(f"- #{r.get('id')} [{time.strftime('%m-%d', time.localtime(float(r.get('created') or 0)))}] "
                     f"{str(r.get('prompt') or '')[:240]}")
    return "\n".join(lines)[:1400]


@tool(
    name="learning_curiosity_feedback",
    description=(
        "仅主人私聊可用：标记一条好奇探索提示为 done / not_interested / snoozed / ready。"
        "not_interested 会让对应兴趣候选休眠；不自动执行任务或对外动作。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "run_id": {"type": "integer"},
            "status": {"type": "string", "enum": ["ready", "done", "not_interested", "snoozed"]},
        },
        "required": ["run_id", "status"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_curiosity_feedback(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        rid = int(args.get("run_id"))
    except (TypeError, ValueError):
        return "提示编号不对。"
    status = str(args.get("status") or "").strip()
    res = store.learning_store.set_curiosity_status(rid, status)
    if not res:
        return "没有这条好奇提示或状态不对。"
    return f"已把好奇提示 #{rid} 标记为 {status}。"


@tool(
    name="learning_digest",
    description="仅主人私聊可用：查看最近 7 天的学习成长摘要（新建/状态、反馈、技能状态、研究结果与关闭试用计数）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=1600, scope=("private",),
)
def learning_digest(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    d = store.learning_store.weekly_digest()
    st = "，".join(f"{k}:{v}" for k, v in sorted(d["statuses"].items())) or "暂无"
    fb = "，".join(f"{k}:{v}" for k, v in sorted(d["feedback_7d"].items())) or "暂无"
    sk = "，".join(f"{k}:{v}" for k, v in sorted(d["skills"].items())) or "暂无"
    inj = "，".join(f"{k}:{v}" for k, v in sorted(d.get("injections_7d", {}).items())) or "暂无"
    skr = "，".join(f"{k}:{v}" for k, v in sorted(d.get("skill_runs_7d", {}).items())) or "暂无"
    rev = "，".join(f"{k}:{v}" for k, v in sorted(d.get("conflict_reviews_7d", {}).items())) or "暂无"
    rr = "，".join(f"{k}:{v}" for k, v in sorted(d.get("research_finished_7d", {}).items())) or "暂无"
    tc = "，".join(f"{k}:{v}" for k, v in sorted(d.get("trials_closed_7d", {}).items())) or "暂无"
    return (f"【学习成长周摘要】\n近 7 天新建笔记：{d['new_notes_7d']}\n"
            f"当前状态：{st}\n近 7 天反馈：{fb}\n技能状态：{sk}\n"
            f"近 7 天曝光：{inj}\n近 7 天技能结果：{skr}\n近 7 天矛盾复审：{rev}\n"
            f"好奇提示：{d.get('curiosity_prompts_7d', 0)}；"
            f"技能轨迹再提炼：{d.get('skills_refined_7d', 0)}；任务建议：{d.get('task_suggestions_7d', 0)}\n"
            f"近 7 天研究票据结果：{rr}；研究步骤错误：{d.get('research_run_errors_7d', 0)}；"
            f"关闭试用：{tc}\n"
            "默认不推送，主人可随时用工具或 host 只读接口查看。")


@tool(
    name="learning_merge_notes",
    description=(
        "仅主人私聊可用：把一条近似重复的候选笔记合并到另一条笔记（source 标为 rejected，"
        "保留链接/审计；不改写目标文本）。用于处理 dreaming 的 duplicate_of 候选。"
    ),
    parameters={
        "type": "object",
        "properties": {"note_id": {"type": "integer"}, "into_note_id": {"type": "integer"}},
        "required": ["note_id", "into_note_id"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_merge_notes(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        nid = int(args.get("note_id"))
        into = int(args.get("into_note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if nid == into or not store.learning_store.get_note(nid) or not store.learning_store.get_note(into):
        return "两条笔记不存在或是同一条。"
    store.learning_store.add_link(into, "learning_notes", nid, relation="merged_from")
    store.learning_store.set_status(nid, "rejected")
    return f"已把笔记 #{nid} 合并到 #{into}：source 已标记 rejected，审计链接保留。"


@tool(
    name="learning_resolve_conflict",
    description=(
        "仅主人私聊可用：解决同主题矛盾——保留 keep_note_id（设为 active），"
        "把 drop_note_id 标记 rejected；不会删除记录。"
    ),
    parameters={
        "type": "object",
        "properties": {"keep_note_id": {"type": "integer"}, "drop_note_id": {"type": "integer"}},
        "required": ["keep_note_id", "drop_note_id"],
    },
    timeout=5, max_chars=300, scope=("private",),
)
def learning_resolve_conflict(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        keep = int(args.get("keep_note_id"))
        drop = int(args.get("drop_note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    if keep == drop or not store.learning_store.get_note(keep) or not store.learning_store.get_note(drop):
        return "两条笔记不存在或是同一条。"
    store.learning_store.set_status(keep, "active")
    store.learning_store.set_status(drop, "rejected")
    return f"已保留笔记 #{keep}（active），否决 #{drop}。"


@tool(
    name="learning_conflict_reviews",
    description="仅主人私聊可用：查看第二道同主题 LLM 矛盾复审的结果（supports/contradicts/uncertain）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=1800, scope=("private",),
)
def learning_conflict_reviews(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    rows = store.learning_store.list_conflict_reviews(limit=20)
    if not rows:
        return "还没有矛盾复审记录。"
    lines = ["【同主题矛盾复审】"]
    for r in rows:
        lines.append(f"- #{r.get('new_note_id')} vs #{r.get('old_note_id')} "
                     f"[{r.get('relation')}] {str(r.get('reason') or '')[:160]}")
    return "\n".join(lines)[:1700]


@tool(
    name="learning_research_request",
    description=(
        "仅主人私聊可用：从一条 candidate interest 好奇笔记创建受控研究票据（issued）。"
        "需要主人再 learning_research_approve 才会执行；第一版逐张票据批准。"
        "同一笔记最近已有结束票据时先冷却，force=true 可重新开票。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "note_id": {"type": "integer"},
            "force": {"type": "boolean", "description": "跳过重复研究冷却（仅主人显式确认）"},
        },
        "required": ["note_id"],
    },
    timeout=5, max_chars=500, scope=("private",),
)
def learning_research_request(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    if not getattr(config, "LEARNING_RESEARCH_ENABLED", False):
        return "受控研究尚未启用（LEARNING_RESEARCH_ENABLED=0）。"
    try:
        nid = int(args.get("note_id"))
    except (TypeError, ValueError):
        return "笔记编号不对。"
    force = bool(args.get("force"))
    if not force:
        recent = store.learning_store.research_repeat_cooldown(nid)
        if recent is not None:
            cooldown = max(0, int(getattr(config, "LEARNING_RESEARCH_REPEAT_COOLDOWN_SEC", 604800)))
            return (f"同一好奇笔记最近已有结束票据 #{recent.get('id')}（{recent.get('status')}），"
                    f"当前 {cooldown} 秒冷却中；确需重新研究请带 force=true。")
    tid = store.learning_store.create_research_ticket(nid, force=force)
    if tid is None:
        return "只能从 candidate interest 好奇笔记开票，且该笔记不能已有未完成票据。"
    return f"已创建研究票据 #{tid}（issued）；确认后用 learning_research_approve({tid}) 批准。"


@tool(
    name="learning_research_approve",
    description="仅主人私聊可用：批准一张 issued 研究票据；学习 tick 在预算内只读搜索/抓取并写 candidate 笔记。",
    parameters={"type": "object", "properties": {"ticket_id": {"type": "integer"}},
                "required": ["ticket_id"]},
    timeout=5, max_chars=400, scope=("private",),
)
def learning_research_approve(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    if not getattr(config, "LEARNING_RESEARCH_ENABLED", False):
        return "受控研究尚未启用（LEARNING_RESEARCH_ENABLED=0）。"
    try:
        tid = int(args.get("ticket_id"))
    except (TypeError, ValueError):
        return "票据编号不对。"
    if not store.learning_store.approve_research_ticket(tid):
        return "只有 issued 状态的票据可以批准（或编号不存在）。"
    return f"已批准研究票据 #{tid}；下次学习 tick 会按预算执行并记录来源。"


@tool(
    name="learning_research_cancel",
    description="仅主人私聊可用：取消 issued/approved/running 的研究票据；当前运行会在下一步检查前停止。",
    parameters={"type": "object", "properties": {"ticket_id": {"type": "integer"}},
                "required": ["ticket_id"]},
    timeout=5, max_chars=300, scope=("private",),
)
def learning_research_cancel(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    try:
        tid = int(args.get("ticket_id"))
    except (TypeError, ValueError):
        return "票据编号不对。"
    if not store.learning_store.cancel_research_ticket(tid):
        return "没有可取消的票据（或状态已结束）。"
    return f"已取消研究票据 #{tid}。"


@tool(
    name="learning_research_tickets",
    description="仅主人私聊可用：查看最近受控研究票据（状态/问题/结果笔记 id/错误）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=1800, scope=("private",),
)
def learning_research_tickets(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    rows = store.learning_store.list_research_tickets(limit=20)
    if not rows:
        return "还没有受控研究票据。"
    lines = ["【受控研究票据（逐张批准）】"]
    for r in rows:
        lines.append(f"- #{r.get('id')} [{r.get('status')}] note#{r.get('note_id')} "
                     f"结果笔记={r.get('result_note_id') or '-'}：{str(r.get('question') or '')[:110]}"
                     + (f"（{str(r.get('error') or '')[:80]}）" if r.get("error") else ""))
    return "\n".join(lines)[:1700]


@tool(
    name="learning_dream_now",
    description=(
        "仅主人私聊可用：立即对最近活跃的一个群（或用 group_id 指定）做一次学习整理，"
        "提炼少量软经验并保存。不会修改自我档案或硬规则，也不需要立刻在群里做任何事。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "group_id": {"type": "integer", "description": "可选：要整理的群号；不填取最近最活跃的群"},
        },
    },
    timeout=120, max_chars=600, scope=("private",),
)
def learning_dream_now(args: dict[str, Any], ctx: ToolContext) -> str:
    if not _owner(ctx):
        return "这件事只有主人能决定。"
    gid = args.get("group_id")
    try:
        gid = int(gid) if gid not in (None, "") else None
    except (TypeError, ValueError):
        return "群号不对。"
    result = dream.manual_dream(gid)
    status = result.get("status")
    if status == "disabled":
        return "学习整理现在是关闭的。"
    if status == "empty":
        return "最近没有足够的群聊材料可以整理。"
    if status == "busy":
        return "学习整理正在进行中，稍后再看。"
    if status == "error":
        return "这次整理没成功；已记下运行记录，稍后再试。"
    return (f"整理完成：新增 {result.get('created', 0)} 条、"
            f"补充/去重 {result.get('updated', 0)} 条软学习笔记。"
            "这只是软经验，不会改自我或硬规则。")
