"""中间层：工具调用的统一策略执行器。

骨架只调用 runner.invoke()；所有横切关注点都收敛在这里：
    解析 → 开关 → 依赖 → 权限 → 超时 → 异常归一 → 截断 → 指标

保证：工具坏了，对话照常继续。
"""
from __future__ import annotations

import threading
import time
from collections import deque
from typing import Any, Callable

import scenes
from .registry import Registry
from .spec import ToolContext, ToolResult, ToolSpec

MSG_UNKNOWN = "没有这个工具。"
MSG_DISABLED = "该工具当前不可用，请基于已有信息回答。"
MSG_DEP_MISSING = "该工具依赖的能力未配置，暂时无法使用。"
MSG_FORBIDDEN = "该工具在当前场景不可用。"
MSG_TIMEOUT = "工具执行超时，请基于已有信息回答，或如实说明暂时查不到。"
MSG_ERROR = "工具执行出错，请基于已有信息回答。"


def _call_with_timeout(
    fn: Callable[[dict[str, Any], ToolContext], str],
    args: dict[str, Any],
    ctx: ToolContext,
    timeout: float,
) -> tuple[str | None, BaseException | None, bool]:
    """守护线程 + join 超时：超时即放弃，不让它拖住对话。"""
    box: dict[str, Any] = {}

    def _target() -> None:
        try:
            box["out"] = fn(args, ctx)
        except BaseException as exc:  # noqa: BLE001 - 任何异常都不能冒泡
            box["err"] = exc

    t = threading.Thread(target=_target, daemon=True)
    t.start()
    t.join(timeout)
    if t.is_alive():
        return None, None, True
    return box.get("out"), box.get("err"), False


class ToolRunner:
    def __init__(self, registry: Registry, on_event: Callable[[str], None] | None = None):
        self.registry = registry
        self._on_event = on_event
        self._metrics: dict[str, dict[str, Any]] = {}
        self._recent: deque[dict[str, Any]] = deque(maxlen=50)
        self._lock = threading.Lock()

    # ---------- 指标 ----------

    def _record(self, spec_name: str, result: ToolResult, funnel: str) -> None:
        with self._lock:
            m = self._metrics.setdefault(spec_name, {
                "calls": 0, "errors": 0, "timeouts": 0,
                "total_ms": 0, "max_ms": 0, "last_error": "",
            })
            m["calls"] += 1
            m["total_ms"] += result.latency_ms
            m["max_ms"] = max(m["max_ms"], result.latency_ms)
            if result.timed_out:
                m["timeouts"] += 1
                m["errors"] += 1
            elif not result.ok:
                m["errors"] += 1
            if result.error:
                m["last_error"] = result.error
            self._recent.append({
                "tool": spec_name,
                "ok": result.ok,
                "funnel": funnel,
                "ms": result.latency_ms,
            })
        if self._on_event and funnel != "ok":
            self._on_event(f"[tool] {spec_name} {funnel} {result.latency_ms}ms {result.error}")

    def metrics(self) -> dict[str, Any]:
        with self._lock:
            out = {}
            for name, m in self._metrics.items():
                calls = m["calls"] or 1
                out[name] = {
                    "calls": m["calls"],
                    "errors": m["errors"],
                    "timeouts": m["timeouts"],
                    "avg_ms": round(m["total_ms"] / calls),
                    "max_ms": m["max_ms"],
                    "last_error": m["last_error"],
                }
            return out

    def recent(self, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            return list(self._recent)[-limit:]

    # ---------- 主入口 ----------

    def invoke(self, name: str, args: dict[str, Any], ctx: ToolContext) -> ToolResult:
        started = time.perf_counter()

        spec = self.registry.get(name)
        if spec is None:
            r = ToolResult(tool=name, ok=False, text=MSG_UNKNOWN, error="unknown_tool")
            self._record(name, r, "unknown")
            return r

        if not self.registry.is_enabled(spec):
            r = ToolResult(tool=name, ok=False, text=MSG_DISABLED, error="disabled")
            self._record(name, r, "disabled")
            return r

        missing = self.registry.missing_deps(spec)
        if missing:
            r = ToolResult(tool=name, ok=False, text=MSG_DEP_MISSING, error="dep_missing:" + ",".join(missing))
            self._record(name, r, "dep")
            return r

        scopes = set(self.registry.effective_scope(spec))
        current = set(scenes.for_context(ctx).tool_scopes)
        if ctx.is_admin:
            current.add("admin")
        if not scopes & current:
            r = ToolResult(tool=name, ok=False, text=MSG_FORBIDDEN, error="forbidden")
            self._record(name, r, "forbidden")
            return r

        if not isinstance(args, dict):
            args = {}

        out, err, timed_out = _call_with_timeout(spec.handler, args, ctx, spec.timeout)
        latency = int((time.perf_counter() - started) * 1000)

        if timed_out:
            r = ToolResult(tool=name, ok=False, text=MSG_TIMEOUT,
                           error="timeout", latency_ms=latency, timed_out=True)
            self._record(name, r, "timeout")
            return r

        if err is not None:
            r = ToolResult(tool=name, ok=False, text=MSG_ERROR,
                           error=f"{type(err).__name__}: {err}"[:200], latency_ms=latency)
            self._record(name, r, "error")
            return r

        text = out if isinstance(out, str) else ("" if out is None else str(out))
        truncated = False
        if len(text) > spec.max_chars:
            text = text[: spec.max_chars] + "\n…（已截断）"
            truncated = True
        if not text.strip():
            text = "（工具没有返回内容）"

        r = ToolResult(tool=name, ok=True, text=text, latency_ms=latency, truncated=truncated)
        self._record(name, r, "ok")
        return r
