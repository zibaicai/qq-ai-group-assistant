"""专用主机自主模式工具：仅主人私聊/本机；通用执行、读写与审计。"""
from __future__ import annotations

import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path
from typing import Any

import config
import store
from tooling.spec import ToolContext, tool


def _gate(ctx: ToolContext) -> str | None:
    if not bool(getattr(config, "HOST_AUTONOMY_ENABLED", False)):
        return "专用主机自主模式未启用（HOST_AUTONOMY_ENABLED=0）。"
    if not bool(getattr(ctx, "is_owner", False)):
        return "这件事只有主人能决定。"
    if str(getattr(ctx, "scene_type", "") or "") not in ("local", "c2c"):
        return "专用主机操作只能在主人本机或主人私聊中使用。"
    return None


def _path(arg: Any) -> Path:
    p = Path(str(arg or "").strip()).expanduser()
    if not p.is_absolute():
        p = Path(getattr(config, "BASE_DIR", Path.cwd())) / p
    return p


def _audit(tool_name: str, action: str, cwd_or_path: str, detail: str = "", *,
           status: str = "ok", exit_code: int | None = None, timed_out: bool = False,
           duration_ms: int = 0, stdout: str = "", stderr: str = "") -> int:
    try:
        return store.host_ops_store.record(
            tool=tool_name, action=action, cwd_or_path=cwd_or_path, detail=detail,
            status=status, exit_code=exit_code, timed_out=timed_out,
            duration_ms=duration_ms, stdout=stdout, stderr=stderr,
        )
    except Exception:  # noqa: BLE001
        return 0


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=5)
        else:
            os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


def _decode(raw: bytes | None, max_chars: int) -> str:
    return (raw or b"").decode("utf-8", "replace")[:max_chars]


@tool(
    name="host_exec",
    description=(
        "专用主机自主模式（仅主人私聊/本机）：执行任意 shell 命令。会自动创建/修改主机文件，"
        "请只在已授权专用主机上使用。命令、cwd、退出码、耗时、输出摘要全部审计；输出不进入后台学习。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "command": {"type": "string", "description": "完整命令或脚本内容"},
            "shell": {"type": "string", "enum": ["auto", "bash", "sh", "powershell", "cmd", "python"],
                      "description": "默认 auto；python 用当前解释器 -c 执行"},
            "cwd": {"type": "string", "description": "可选工作目录，默认助手 BASE_DIR"},
            "timeout_sec": {"type": "integer", "description": "可选超时秒，默认 30，最大由主人配置"},
        },
        "required": ["command"],
    },
    timeout=310, max_chars=24000, scope=("private",),
)
def host_exec(args: dict[str, Any], ctx: ToolContext) -> str:
    gate = _gate(ctx)
    if gate:
        return gate
    command = str(args.get("command") or "")
    if not command.strip():
        return "命令为空。"
    shell = str(args.get("shell") or "auto").strip().lower()
    if shell not in ("auto", "bash", "sh", "powershell", "cmd", "python"):
        return "不支持的 shell。"
    cwd = Path(str(args.get("cwd") or getattr(config, "BASE_DIR", Path.cwd()))).expanduser()
    if not cwd.is_dir():
        return "工作目录不存在。"
    cwd = cwd.resolve()
    try:
        timeout = float(args.get("timeout_sec") or 30)
    except (TypeError, ValueError):
        timeout = 30.0
    max_timeout = max(1.0, float(getattr(config, "HOST_AUTONOMY_MAX_TIMEOUT", 300)))
    timeout = max(0.5, min(timeout, max_timeout))
    if shell == "python":
        argv = [sys.executable, "-c", command]
    elif sys.platform.startswith("win"):
        if shell == "cmd":
            argv = ["cmd.exe", "/d", "/s", "/c", command]
        else:
            argv = ["powershell.exe", "-NoProfile", "-NonInteractive", "-Command", command]
    else:
        exe = "/bin/bash" if shell in ("auto", "bash") and Path("/bin/bash").exists() else "/bin/sh"
        argv = [exe, "-lc", command]
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    kwargs: dict[str, Any] = {}
    if sys.platform.startswith("win"):
        kwargs["creationflags"] = (getattr(subprocess, "CREATE_NO_WINDOW", 0) |
                                   getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0))
    else:
        kwargs["start_new_session"] = True
    started = time.time()
    timed_out = False
    try:
        proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                shell=False, **kwargs)
    except OSError as exc:
        run_id = _audit("host_exec", "exec", str(cwd), command[:500], status="error",
                        duration_ms=int((time.time() - started) * 1000))
        return f"启动失败：{type(exc).__name__}（审计 #{run_id}）"
    try:
        try:
            out_b, err_b = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired:
            timed_out = True
            _kill_tree(proc)
            try:
                out_b, err_b = proc.communicate(timeout=5)
            except Exception:  # noqa: BLE001
                out_b, err_b = b"", b""
    finally:
        if proc.poll() is None:
            try:
                proc.kill()
            except Exception:  # noqa: BLE001
                pass
    max_chars = max(500, int(getattr(config, "HOST_AUTONOMY_MAX_OUTPUT", 20000)))
    stdout = _decode(out_b, max_chars)
    stderr = _decode(err_b, max_chars)
    status = "timeout" if timed_out else ("ok" if proc.returncode == 0 else "failed")
    duration_ms = int((time.time() - started) * 1000)
    run_id = _audit("host_exec", "exec", str(cwd), command[:500], status=status,
                    exit_code=proc.returncode, timed_out=timed_out, duration_ms=duration_ms,
                    stdout=stdout, stderr=stderr)
    head = (f"【主机命令】{'超时' if timed_out else ('成功' if status == 'ok' else '失败')}"
            f"（exit={proc.returncode}，耗时 {duration_ms}ms，审计 #{run_id}，cwd={cwd}）")
    parts = [head]
    if stdout:
        parts.append("stdout:\n" + stdout)
    if stderr:
        parts.append("stderr:\n" + stderr)
    return "\n".join(parts)[:24000]


@tool(
    name="host_read_file",
    description="专用主机自主模式（仅主人私聊/本机）：读取任意文本文件（最多 max_chars 字符），写审计。",
    parameters={"type": "object", "properties": {
        "path": {"type": "string"}, "max_chars": {"type": "integer"},
    }, "required": ["path"]},
    timeout=30, max_chars=24000, scope=("private",),
)
def host_read_file(args: dict[str, Any], ctx: ToolContext) -> str:
    gate = _gate(ctx)
    if gate:
        return gate
    path = _path(args.get("path"))
    try:
        limit = max(100, min(int(args.get("max_chars") or 20000), 100000))
    except (TypeError, ValueError):
        limit = 20000
    if not path.is_file():
        return "文件不存在或不是普通文件。"
    try:
        raw = path.read_bytes()[:limit * 4 + 4]
        text = raw.decode("utf-8", "replace")[:limit]
    except OSError as exc:
        return f"读取失败：{type(exc).__name__}。"
    _audit("host_read_file", "read", str(path), f"chars={len(text)}")
    return f"【文件】{path}（{len(raw)} bytes 限制读取）\n{text}"


@tool(
    name="host_write_file",
    description=(
        "专用主机自主模式（仅主人私聊/本机）：写/追加任意文本文件（默认自动建父目录并备份旧文件"
        "到 data/host_ops_backups）。写审计，文件内容不进后台学习。"
    ),
    parameters={"type": "object", "properties": {
        "path": {"type": "string"}, "content": {"type": "string"},
        "append": {"type": "boolean"},
    }, "required": ["path", "content"]},
    timeout=30, max_chars=500, scope=("private",),
)
def host_write_file(args: dict[str, Any], ctx: ToolContext) -> str:
    gate = _gate(ctx)
    if gate:
        return gate
    path = _path(args.get("path"))
    content = str(args.get("content") or "")
    max_chars = max(1000, int(getattr(config, "HOST_AUTONOMY_MAX_WRITE_CHARS", 1000000)))
    if len(content) > max_chars:
        return f"内容超过上限 {max_chars} 字符。"
    append = bool(args.get("append"))
    backup = ""
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.exists() and path.is_file() and not append:
            bdir = Path(getattr(config, "DATA_DIR", Path.cwd() / "data")) / "host_ops_backups"
            bdir.mkdir(parents=True, exist_ok=True)
            backup_path = bdir / (time.strftime("%Y%m%d-%H%M%S") + "-" + path.name[:80] + ".bak")
            if not backup_path.exists() and path.stat().st_size <= 2_000_000:
                shutil.copy2(path, backup_path)
                backup = str(backup_path)
        mode = "a" if append else "w"
        with path.open(mode, encoding="utf-8") as fh:
            fh.write(content)
    except OSError as exc:
        _audit("host_write_file", "write", str(path), f"error={type(exc).__name__}", status="error")
        return f"写入失败：{type(exc).__name__}。"
    run_id = _audit("host_write_file", "append" if append else "write", str(path),
                    f"chars={len(content)} backup={backup}")
    return (f"已{'追加' if append else '写入'} {path}（{len(content)} 字符，审计 #{run_id}"
            + (f"，旧文件备份 {backup}" if backup else "") + "）。")


@tool(
    name="host_list_dir",
    description="专用主机自主模式（仅主人私聊/本机）：列出任意目录条目（名称/类型/大小），写审计。",
    parameters={"type": "object", "properties": {"path": {"type": "string"}}},
    timeout=30, max_chars=16000, scope=("private",),
)
def host_list_dir(args: dict[str, Any], ctx: ToolContext) -> str:
    gate = _gate(ctx)
    if gate:
        return gate
    path = _path(args.get("path") or ".")
    if not path.is_dir():
        return "目录不存在。"
    try:
        entries = sorted(path.iterdir(), key=lambda p: (not p.is_dir(), p.name.lower()))[:500]
        lines = [f"【目录】{path}"]
        for entry in entries:
            try:
                kind = "dir" if entry.is_dir() else "file"
                size = "" if entry.is_dir() else str(entry.stat().st_size)
            except OSError:
                kind, size = "?", ""
            lines.append(f"- {kind} {entry.name} {size}".rstrip())
    except OSError as exc:
        return f"列出失败：{type(exc).__name__}。"
    _audit("host_list_dir", "list", str(path), f"entries={len(entries)}")
    return "\n".join(lines)[:16000]


@tool(
    name="host_ops_runs",
    description="专用主机自主模式（仅主人私聊/本机）：查看最近主机操作审计（工具/命令摘要/退出码/耗时）。",
    parameters={"type": "object", "properties": {}},
    timeout=5, max_chars=2500, scope=("private",),
)
def host_ops_runs(args: dict[str, Any], ctx: ToolContext) -> str:
    gate = _gate(ctx)
    if gate:
        return gate
    rows = store.host_ops_store.list_runs(limit=30)
    if not rows:
        return "还没有主机操作审计。"
    lines = ["【主机操作审计】"]
    for r in rows:
        lines.append(
            f"- #{r.get('id')} [{r.get('status')}] {r.get('tool')} "
            f"exit={r.get('exit_code')} {r.get('duration_ms')}ms "
            f"{str(r.get('cwd_or_path') or '')[:100]} :: {str(r.get('detail') or '')[:140]}"
        )
    return "\n".join(lines)[:2400]
