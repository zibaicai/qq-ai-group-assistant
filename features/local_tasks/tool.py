"""主人本机任务工具：只按预授权任务模板执行，不接收任意命令/参数。"""
from __future__ import annotations

from typing import Any

from tooling.spec import ToolContext, tool

from . import runner


def _fail_text(res: dict[str, Any]) -> str:
    status = str(res.get("status") or "")
    err = str(res.get("error") or "")
    if status == "disabled":
        if err == "host_token_required":
            return "本机任务未启用：必须先配置非空 HOST_API_TOKEN，否则本机接口可被任意本机程序调用。"
        if err == "workspace_sensitive_path":
            return "本机任务未启用：工作区不能是助手仓库/数据目录的子树或父目录，也不能包含密钥文件。"
        if err == "workspace_too_broad":
            return "本机任务未启用：工作区不能是磁盘根目录。"
        return "本机任务能力未启用或未配置（需要主人配置 local_tasks.json 并开启 LOCAL_TASKS_ENABLED）。"
    if status == "busy":
        return "已有一个本机任务在运行，任务按串行执行，请稍后再试。"
    if status in ("denied", "invalid"):
        return f"本机任务未执行：{err or status}。只能调用主人预授权的任务名，工作目录必须在工作区内。"
    return f"本机任务执行失败（{err or status}）。"


@tool(
    name="local_task_run",
    description=(
        "仅主人本机终端 local 场景可用：运行一个主人在 local_tasks.json 中预授权的固定任务模板。"
        "参数只有 task_name，不接受任意命令/参数/shell；工作目录必须在主人指定 workspace 内。"
        "会返回退出码、stdout/stderr 摘要、耗时并写入审计，不继承 API keys/token。"
        "当前是 Tier 0：不是 OS 沙箱，不强制断网，文件访问仍随宿主用户权限。"
        "只有任务成功/失败结果是客观信号，可交给学习反馈；不可用它执行未经主人授权的操作。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "task_name": {"type": "string", "description": "预授权任务模板名；先看系统提供的任务列表/主人配置"},
        },
        "required": ["task_name"],
    },
    timeout=130, max_chars=6000, scope=("private",),
)
def local_task_run(args: dict[str, Any], ctx: ToolContext) -> str:
    if not bool(getattr(ctx, "is_owner", False)) or str(getattr(ctx, "scene_type", "") or "") != "local":
        return "本机任务只能在主人本机终端 local 场景运行。"
    name = str(args.get("task_name") or "").strip()
    res = runner.run_task(name, turn_id=str(getattr(ctx, "turn_id", "") or ""),
                          actor_id=int(getattr(ctx, "user_id", 0) or 0))
    status = str(res.get("status") or "")
    if status == "ok":
        pass
    elif status in ("failed", "timeout"):
        parts = [
            f"【本机任务】{res.get('task_name')} {'超时' if status == 'timeout' else '失败'}"
            f"（exit={res.get('exit_code')}，耗时 {res.get('duration_ms', 0)}ms，审计 #{res.get('run_id')}）",
        ]
        if res.get("stdout"):
            parts.append("stdout:\n" + str(res["stdout"]))
        if res.get("stderr"):
            parts.append("stderr:\n" + str(res["stderr"]))
        if res.get("truncated"):
            parts.append("（输出已截断）")
        return "\n".join(parts)[:5800]
    else:
        return _fail_text(res)
    parts = [
        f"【本机任务】{res.get('task_name')} 成功（exit=0，耗时 {res.get('duration_ms', 0)}ms，审计 #{res.get('run_id')}）",
    ]
    if res.get("stdout"):
        parts.append("stdout:\n" + str(res["stdout"]))
    if res.get("stderr"):
        parts.append("stderr:\n" + str(res["stderr"]))
    if res.get("truncated"):
        parts.append("（输出已截断）")
    return "\n".join(parts)[:5800]
