"""受限本机任务执行器（ADR-0047/0048）。

- 仅执行主人在本地配置文件里预授权的固定任务模板（argv 列表，无 shell）
- 工作目录必须是 workspace_root 内的相对路径
- 子进程环境变量使用白名单，不继承 API keys/token
- 单任务串行、超时、输出截断、审计到 local_task_runs
"""
from __future__ import annotations

import json
import os
import shutil
import signal
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Any

import config
import store

_lock = threading.Lock()
_SAFE_ENV_KEYS = ("SYSTEMROOT", "WINDIR", "COMSPEC", "PATHEXT", "PATH", "HOME",
                  "USERPROFILE", "TEMP", "TMP", "LANG", "LC_ALL", "PYTHONIOENCODING")
_TASK_RISKS = ("read_only", "workspace_write", "destructive")
_NETWORK_MODES = ("none", "explicit_allowlist")
_SUPPORTED_SANDBOX_TIERS = (0,)


def _base_dir() -> Path:
    return Path(getattr(config, "BASE_DIR", Path(config.DATA_DIR).parent)).resolve()


def _config_path() -> Path:
    raw = str(getattr(config, "LOCAL_TASK_CONFIG", "") or "").strip()
    p = Path(raw) if raw else Path(config.DATA_DIR) / "local_tasks.json"
    if not p.is_absolute():
        p = _base_dir() / p
    return p


def _is_within(path: Path, root: Path) -> bool:
    try:
        path.resolve().relative_to(root.resolve())
        return True
    except (OSError, ValueError):
        return False


def _workspace_guard(ws: Path) -> str:
    """Reject workspaces overlapping the assistant's secret/data trees."""
    base = _base_dir()
    data = Path(getattr(config, "DATA_DIR", base / "data")).resolve()
    home = Path.home().resolve()
    if _is_within(ws, base) or _is_within(base, ws):
        return "workspace_sensitive_path"
    if _is_within(ws, data) or _is_within(data, ws):
        return "workspace_sensitive_path"
    if ws == home or _is_within(home, ws):
        return "workspace_sensitive_path"
    if ws.parent == ws:
        return "workspace_too_broad"
    return ""


def _safe_env() -> dict[str, str]:
    env = {k: os.environ[k] for k in _SAFE_ENV_KEYS if k in os.environ}
    env["PYTHONIOENCODING"] = "utf-8"
    return env


def sandbox_status() -> dict[str, Any]:
    """Truthful capabilities of this host; never claim isolation we cannot enforce."""
    windows = sys.platform.startswith("win")
    return {
        "tier": 0,
        "tier_label": "host_user_job_object" if windows else "host_user_process_group",
        "enforced": (["job_object_kill_on_close"] if windows
                     else ["process_group_on_timeout"]),
        "not_enforced": [
            "dedicated_low_privilege_user", "workspace_acl",
            "network_isolation", "filesystem_sandbox",
        ],
        "network_enforced": False,
        "tier1_available": False,
        "tier2_available": False,
    }


def _task_policy(task: dict[str, Any], cfg: dict[str, Any]) -> tuple[dict[str, Any] | None, str]:
    """Validate declared risk/isolation before any process is spawned (fail closed)."""
    risk = str(task.get("risk") or "read_only").strip().lower()
    if risk not in _TASK_RISKS:
        return None, "invalid_task_policy:risk"
    try:
        tier = int(task.get("sandbox_tier", 0))
    except (TypeError, ValueError):
        return None, "invalid_task_policy:sandbox_tier"
    if tier not in (0, 1, 2):
        return None, "invalid_task_policy:sandbox_tier"
    network = str(task.get("network") or "none").strip().lower()
    if network not in _NETWORK_MODES:
        return None, "invalid_task_policy:network"
    if tier not in _SUPPORTED_SANDBOX_TIERS:
        return None, "sandbox_tier_unavailable"
    if network == "explicit_allowlist":
        return None, "network_allowlist_unavailable"
    if risk == "destructive" and cfg.get("raw", {}).get("allow_destructive") is not True:
        return None, "destructive_not_authorized"
    for scope_key in ("read_scope", "write_scope"):
        scopes = task.get(scope_key)
        if scopes in (None, []):
            continue
        if not isinstance(scopes, list) or not all(
            isinstance(item, str) and item.strip() for item in scopes
        ):
            return None, f"invalid_task_policy:{scope_key}"
        return None, "task_scope_unavailable"
    return {
        "risk": risk, "sandbox_tier": tier, "network": network,
        "network_enforced": False,
    }, ""


def _load():
    if not bool(getattr(config, "LOCAL_TASKS_ENABLED", False)):
        return None, "disabled"
    if not str(getattr(config, "HOST_API_TOKEN", "") or "").strip():
        return None, "host_token_required"
    path = _config_path()
    if not path.is_file():
        return None, "config_missing"
    try:
        raw = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None, "config_invalid"
    if not isinstance(raw, dict) or not bool(raw.get("enabled")):
        return None, "config_disabled"
    ws_raw = str(raw.get("workspace_root") or "").strip()
    if not ws_raw:
        return None, "workspace_missing"
    ws = Path(ws_raw).expanduser()
    if not ws.is_absolute():
        ws = _base_dir() / ws
    try:
        ws = ws.resolve(strict=True)
    except OSError:
        return None, "workspace_missing"
    if not ws.is_dir():
        return None, "workspace_missing"
    guard_err = _workspace_guard(ws)
    if guard_err:
        return None, guard_err
    tasks = raw.get("tasks")
    if not isinstance(tasks, dict) or not tasks:
        return None, "no_tasks"
    try:
        max_timeout = max(1.0, min(float(raw.get("max_timeout_sec", 30)), 120.0))
        max_output = max(256, min(int(raw.get("max_output_chars", 8000)), 50000))
    except (TypeError, ValueError):
        return None, "config_invalid"
    return {"workspace": ws, "tasks": tasks, "max_timeout": max_timeout,
            "max_output": max_output, "raw": raw}, ""


def _drain(stream, limit: int, out: list) -> None:
    buf = bytearray()
    total = 0
    try:
        while True:
            chunk = stream.read(4096)
            if not chunk:
                break
            total += len(chunk)
            if len(buf) < limit:
                buf.extend(chunk[:max(0, limit - len(buf))])
    except Exception:  # noqa: BLE001
        pass
    out.append((bytes(buf), total))


def _kill_tree(proc: subprocess.Popen) -> None:
    try:
        if sys.platform.startswith("win"):
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(proc.pid)],
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=5, shell=False)
        else:
            try:
                os.killpg(os.getpgid(proc.pid), signal.SIGKILL)
            except Exception:  # noqa: BLE001
                proc.kill()
    except Exception:  # noqa: BLE001
        try:
            proc.kill()
        except Exception:  # noqa: BLE001
            pass


class _WinJob:
    """Windows Job Object: KILL_ON_JOB_CLOSE covers orphan descendants on success too."""

    def __init__(self) -> None:
        self._handle = None
        self._kernel32 = None

    @property
    def attached(self) -> bool:
        return self._handle is not None

    def attach(self, proc: subprocess.Popen) -> bool:
        if not sys.platform.startswith("win"):
            return False
        try:
            import ctypes
            from ctypes import wintypes

            class _Basic(ctypes.Structure):
                _fields_ = [
                    ("PerProcessUserTimeLimit", ctypes.c_int64),
                    ("PerJobUserTimeLimit", ctypes.c_int64),
                    ("LimitFlags", wintypes.DWORD),
                    ("MinimumWorkingSetSize", ctypes.c_size_t),
                    ("MaximumWorkingSetSize", ctypes.c_size_t),
                    ("ActiveProcessLimit", wintypes.DWORD),
                    ("Affinity", ctypes.c_void_p),
                    ("PriorityClass", wintypes.DWORD),
                    ("SchedulingClass", wintypes.DWORD),
                ]

            class _Io(ctypes.Structure):
                _fields_ = [("Ops", ctypes.c_uint64 * 6)]

            class _Extended(ctypes.Structure):
                _fields_ = [
                    ("BasicLimitInformation", _Basic),
                    ("IoInfo", _Io),
                    ("ProcessMemoryLimit", ctypes.c_size_t),
                    ("JobMemoryLimit", ctypes.c_size_t),
                    ("PeakProcessMemoryUsed", ctypes.c_size_t),
                    ("PeakJobMemoryUsed", ctypes.c_size_t),
                ]

            k = ctypes.WinDLL("kernel32", use_last_error=True)
            k.CreateJobObjectW.argtypes = [ctypes.c_void_p, wintypes.LPCWSTR]
            k.CreateJobObjectW.restype = wintypes.HANDLE
            k.SetInformationJobObject.argtypes = [
                wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD,
            ]
            k.SetInformationJobObject.restype = wintypes.BOOL
            k.AssignProcessToJobObject.argtypes = [wintypes.HANDLE, wintypes.HANDLE]
            k.AssignProcessToJobObject.restype = wintypes.BOOL
            k.CloseHandle.argtypes = [wintypes.HANDLE]
            h = k.CreateJobObjectW(None, None)
            if not h:
                return False
            info = _Extended()
            info.BasicLimitInformation.LimitFlags = 0x2000  # KILL_ON_JOB_CLOSE
            if not k.SetInformationJobObject(h, 9, ctypes.byref(info), ctypes.sizeof(info)):
                k.CloseHandle(h)
                return False
            if not k.AssignProcessToJobObject(h, wintypes.HANDLE(int(proc._handle))):
                k.CloseHandle(h)
                return False
            self._handle = h
            self._kernel32 = k
            return True
        except Exception:  # noqa: BLE001
            return False

    def close(self) -> None:
        h, k = self._handle, self._kernel32
        self._handle = None
        self._kernel32 = None
        if h and k is not None:
            try:
                k.CloseHandle(h)
            except Exception:  # noqa: BLE001
                pass


def _result(status: str, *, task_name: str = "", error: str = "", **extra: Any) -> dict[str, Any]:
    return {"status": status, "task_name": task_name, "error": error, **extra}


def _deny(task_name: str, error: str, turn_id: str = "", actor_id: int = 0) -> dict[str, Any]:
    try:
        store.local_tasks_store.record_run(
            task_name=task_name or "(empty)", argv=[], cwd="", exit_code=None,
            timed_out=False, duration_ms=0, stderr=error, status="denied",
            turn_id=turn_id, actor_id=actor_id,
        )
    except Exception:  # noqa: BLE001
        pass
    return _result("denied", task_name=task_name, error=error)


def run_task(task_name: str, *, turn_id: str = "", actor_id: int = 0) -> dict[str, Any]:
    name = str(task_name or "").strip()
    if not name:
        return _result("invalid", error="task_name_required")
    if not _lock.acquire(blocking=False):
        return _result("busy", task_name=name, error="task_already_running")
    try:
        cfg, err = _load()
        if cfg is None:
            return _result("disabled", task_name=name, error=err)
        task = cfg["tasks"].get(name)
        if not isinstance(task, dict):
            return _deny(name, "task_not_approved", turn_id, actor_id)
        _policy, policy_err = _task_policy(task, cfg)
        if policy_err:
            return _deny(name, policy_err, turn_id, actor_id)
        argv = task.get("argv")
        if not isinstance(argv, list) or not argv or not all(isinstance(x, str) and x for x in argv):
            return _deny(name, "invalid_argv", turn_id, actor_id)
        if any("\x00" in x for x in argv):
            return _deny(name, "invalid_argv", turn_id, actor_id)
        cwd_raw = str(task.get("cwd") or ".").strip() or "."
        cwd = Path(cwd_raw)
        if not cwd.is_absolute():
            cwd = cfg["workspace"] / cwd
        try:
            cwd = cwd.resolve(strict=True)
            cwd.relative_to(cfg["workspace"])
        except (OSError, ValueError):
            return _deny(name, "cwd_outside_workspace", turn_id, actor_id)
        if not cwd.is_dir():
            return _deny(name, "cwd_not_directory", turn_id, actor_id)
        try:
            timeout = max(0.1, min(float(task.get("timeout_sec") or cfg["max_timeout"]),
                                   float(cfg["max_timeout"])))
        except (TypeError, ValueError):
            return _deny(name, "invalid_timeout", turn_id, actor_id)
        env = _safe_env()
        program = argv[0]
        if not (Path(program).is_file() or shutil.which(program, path=env.get("PATH"))):
            return _deny(name, "program_not_found", turn_id, actor_id)
        started = time.time()
        kwargs: dict[str, Any] = {}
        if sys.platform.startswith("win"):
            kwargs["creationflags"] = getattr(subprocess, "CREATE_NO_WINDOW", 0)
        else:
            kwargs["start_new_session"] = True
        try:
            proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                                    stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                    shell=False, **kwargs)
        except OSError as exc:
            return _result("invalid", task_name=name, error=f"spawn_failed:{type(exc).__name__}")
        job = _WinJob()
        if sys.platform.startswith("win"):
            job.attach(proc)
        out_cap = cfg["max_output"] * 4  # bytes cap (roughly chars; UTF-8 may be multi-byte)
        out_box: list = []
        err_box: list = []
        t_out = threading.Thread(target=_drain, args=(proc.stdout, out_cap, out_box), daemon=True)
        t_err = threading.Thread(target=_drain, args=(proc.stderr, out_cap, err_box), daemon=True)
        t_out.start()
        t_err.start()
        timed_out = False
        try:
            try:
                proc.wait(timeout=timeout)
            except subprocess.TimeoutExpired:
                timed_out = True
                if job.attached:
                    job.close()
                else:
                    _kill_tree(proc)
                try:
                    proc.wait(timeout=5)
                except Exception:  # noqa: BLE001
                    pass
        finally:
            # Closing the last job handle also kills children left behind after a normal exit.
            if job.attached:
                job.close()
        t_out.join(timeout=3)
        t_err.join(timeout=3)
        for s in (proc.stdout, proc.stderr):
            try:
                s.close()
            except Exception:  # noqa: BLE001
                pass
        out_b, out_total = out_box[0] if out_box else (b"", 0)
        err_b, err_total = err_box[0] if err_box else (b"", 0)
        stdout = out_b.decode("utf-8", "replace")[:cfg["max_output"]]
        stderr = err_b.decode("utf-8", "replace")[:cfg["max_output"]]
        if out_total > out_cap:
            stdout += "\n…（输出已截断）"
        if err_total > out_cap:
            stderr += "\n…（输出已截断）"
        exit_code = proc.returncode
        if timed_out:
            status = "timeout"
        elif exit_code == 0:
            status = "ok"
        else:
            status = "failed"
        duration_ms = int((time.time() - started) * 1000)
        run_id = store.local_tasks_store.record_run(
            task_name=name, argv=argv, cwd=str(cwd), exit_code=exit_code,
            timed_out=timed_out, duration_ms=duration_ms, stdout=stdout, stderr=stderr,
            status=status, turn_id=turn_id, actor_id=actor_id,
        )
        try:
            store.learning_store.record_task_outcome(
                name, run_id, status == "ok",
                evidence=f"local_task_runs:{run_id} status={status} exit={exit_code} timed_out={int(timed_out)}",
            )
        except Exception as exc:  # noqa: BLE001
            print(f"[local_tasks] 学习反馈记录失败：{type(exc).__name__}", flush=True)
        return _result(status, task_name=name, run_id=run_id, exit_code=exit_code,
                       timed_out=timed_out, duration_ms=duration_ms,
                       stdout=stdout, stderr=stderr, truncated=out_total > out_cap or err_total > out_cap)
    finally:
        _lock.release()


def describe_tasks() -> dict[str, Any]:
    """Read-only summary for guardian endpoints (no argv/env/path leakage)."""
    cfg, err = _load()
    if cfg is None:
        return {"enabled": False, "reason": err, "tasks": []}
    descriptions = {}
    policies: dict[str, dict[str, Any]] = {}
    for k, v in cfg["tasks"].items():
        if isinstance(v, dict):
            policy, policy_err = _task_policy(v, cfg)
            if policy_err:
                continue
            policies[str(k)] = policy
            d = str(v.get("description") or "").strip()[:200]
            if d:
                descriptions[str(k)] = d
    return {"enabled": True, "tasks": sorted(policies),
            "descriptions": descriptions, "policies": policies,
            "isolation": sandbox_status()}
