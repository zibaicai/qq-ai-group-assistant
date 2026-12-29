"""本机任务执行能力（ADR-0047/0048）：主人本机场景、预授权任务模板。"""
from __future__ import annotations

import feature_api

from . import runner, tool


def _render_block(ctx):
    if str(getattr(ctx, "scene_type", "") or "") != "local":
        return None
    info = runner.describe_tasks()
    if not info.get("enabled"):
        return None
    names = "、".join(info.get("tasks") or [])
    if not names:
        names = "（尚未配置任务模板）"
    iso = info.get("isolation") or {}
    isolation_note = (
        f"\n当前隔离级别：Tier {int(iso.get('tier', 0))}；"
        "只强制执行固定模板/环境变量白名单/工作区路径检查与进程清理，"
        "没有独立低权限账号、workspace ACL 或强制断网。不要把它当作 OS 沙箱。"
    )
    return ("【本机已授权任务】\n可用任务模板：" + names +
            "\n只能用 local_task_run 的 task_name 调用这些模板；不接受任意命令/参数。失败/成功结果可作为学习反馈。"
            + isolation_note)


def register() -> None:
    feature_api.register_tool(tool.local_task_run, feature="local_tasks")
    feature_api.register_provider("local_task_catalog", _task_catalog_provider,
                                  feature="local_tasks", priority=20)
    feature_api.register_block("local_tasks", order=34, budget=0, required=False,
                               render=_render_block, feature="local_tasks", scenes=("c2c",))


def _task_catalog_provider(_ctx, **_kw):
    info = runner.describe_tasks()
    if not info.get("enabled"):
        return []
    desc = info.get("descriptions") or {}
    return [{"task_name": name, "description": str(desc.get(name) or "")[:200]}
            for name in (info.get("tasks") or [])]
