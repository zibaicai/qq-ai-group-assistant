"""功能模块扩展点：块/工具注册、事件钩子、记忆提供者、回复后处理。

设计约束：
- 核心只依赖本模块与 feature_flags，不 import 任何具体功能模块；
- 功能模块（features/）只能依赖下层（config、llm、store、media、caps 等）与本模块；
- 所有注册都带 feature 名，调用时按 feature_flags 实时开关（可按群覆盖）。
"""
from __future__ import annotations

import threading
from dataclasses import dataclass, field
from typing import Any, Callable

import slots

_LOAD_LOCK = threading.Lock()
_LOADED = False
_HOOKS: dict[str, list[tuple[int, str, Callable[..., Any]]]] = {}
_PROVIDERS: dict[str, list[tuple[int, str, Callable[..., Any]]]] = {}
_TOOLS: list[Any] = []
_BLOCKS: list[tuple[str, str, tuple[str, ...]]] = []


@dataclass
class ReplyContext:
    """一次回复处理的上下文。"""

    group_id: int = 0
    group_key: str = ""
    user_id: int = 0
    nick: str = ""
    mode: str = "task"
    text: str = ""
    reply_to: str | None = None


@dataclass
class ReplyAction:
    """回复之外的附加动作（目前主要是发图）。"""

    kind: str = "image"
    path: str = ""
    meta: dict[str, Any] = field(default_factory=dict)
    log_text: str = ""
    log_kind: str = "text"
    on_sent: Callable[[], None] | None = None


@dataclass
class ReplyOutcome:
    """功能模块处理后的回复方案。"""

    text: str = ""
    history_text: str = ""
    actions: list[ReplyAction] = field(default_factory=list)


def _feature_on(feature: str, group_id: int | None = None) -> bool:
    if not feature:
        return True
    try:
        import feature_flags
        return feature_flags.enabled(feature, group_id)
    except Exception:  # noqa: BLE001
        return True


def _log(msg: str) -> None:
    print(f"[features] {msg}", flush=True)


def ensure_loaded() -> None:
    """加载 features/ 下的功能模块（幂等）。"""
    global _LOADED
    if _LOADED:
        return
    with _LOAD_LOCK:
        if _LOADED:
            return
        try:
            import features
            features.load()
        except Exception as exc:  # noqa: BLE001
            _log(f"加载失败：{type(exc).__name__}: {exc}")
            return
        _LOADED = True


# ---------- 事件钩子 ----------

def register_hook(stage: str, fn: Callable[..., Any], *, feature: str = "",
                  priority: int = 50) -> None:
    _HOOKS.setdefault(stage, []).append((int(priority), feature, fn))


def _hooks_for(stage: str) -> list[tuple[int, str, Callable[..., Any]]]:
    return sorted(_HOOKS.get(stage, []), key=lambda x: x[0])


def emit(stage: str, **kwargs: Any) -> None:
    """按优先级调用钩子；单钩子失败不影响其它。"""
    group_id = kwargs.get("group_id")
    for _prio, feature, fn in _hooks_for(stage):
        if not _feature_on(feature, group_id):
            continue
        try:
            fn(**kwargs)
        except Exception as exc:  # noqa: BLE001
            _log(f"{stage}/{feature or getattr(fn, '__name__', 'hook')} 失败："
                 f"{type(exc).__name__}: {exc}")


# ---------- 回复处理 ----------

def register_reply_hook(fn: Callable[[ReplyContext, ReplyOutcome], Any], *,
                        feature: str = "", priority: int = 50) -> None:
    register_hook("reply", fn, feature=feature, priority=priority)


def process_reply(ctx: ReplyContext, text: str) -> ReplyOutcome:
    outcome = ReplyOutcome(text=text)
    for _prio, feature, fn in _hooks_for("reply"):
        if not _feature_on(feature, getattr(ctx, "group_id", None)):
            continue
        try:
            res = fn(ctx, outcome)
        except Exception as exc:  # noqa: BLE001
            _log(f"reply/{feature or getattr(fn, '__name__', 'hook')} 失败："
                 f"{type(exc).__name__}: {exc}")
            continue
        if isinstance(res, ReplyOutcome):
            outcome = res
    return outcome


# ---------- 记忆等提供者 ----------

def register_provider(stage: str, fn: Callable[..., Any], *, feature: str = "",
                      priority: int = 50) -> None:
    _PROVIDERS.setdefault(stage, []).append((int(priority), feature, fn))


def collect(stage: str, ctx: Any = None, *args: Any, **kwargs: Any) -> list[Any]:
    group_id = getattr(ctx, "group_id", None) if ctx is not None else kwargs.get("group_id")
    out: list[Any] = []
    for _prio, feature, fn in sorted(_PROVIDERS.get(stage, []), key=lambda x: x[0]):
        if not _feature_on(feature, group_id):
            continue
        try:
            res = fn(ctx, *args, **kwargs)
        except Exception as exc:  # noqa: BLE001
            _log(f"provider/{stage}/{feature or getattr(fn, '__name__', 'provider')} 失败："
                 f"{type(exc).__name__}: {exc}")
            continue
        if not res:
            continue
        if isinstance(res, str):
            out.append(res)
        elif isinstance(res, (list, tuple)):
            out.extend(res)
    return out


# ---------- 工具 / 注入块 ----------

def register_tool(spec: Any, *, feature: str = "") -> None:
    try:
        spec.feature = feature
    except Exception:  # noqa: BLE001
        pass
    _TOOLS.append(spec)


def web_research_search(query: str) -> str:
    """Lazy bridge for feature research: reuse the existing search service/quota."""
    import search
    return search.research(str(query or ""), freshness="any", group_id=0, user_id=0,
                           turn_id="", raw_message="")


def web_research_fetch(url: str) -> str:
    """Lazy bridge for feature research: reuse the guarded web fetch implementation."""
    from tooling.tools import web
    return web.fetch_url(str(url or ""))


def tools() -> list[Any]:
    return list(_TOOLS)


def audit_registrations() -> list[str]:
    """运行时契约检查：features/ 注册的钩子/提供者/工具/块都必须带 feature 名。"""
    problems: list[str] = []
    for stage, hooks in _HOOKS.items():
        for _prio, feature, fn in hooks:
            if not feature:
                problems.append(f"钩子 {stage}/{getattr(fn, '__name__', '?')} 缺少 feature")
    for stage, providers in _PROVIDERS.items():
        for _prio, feature, fn in providers:
            if not feature:
                problems.append(f"提供者 {stage}/{getattr(fn, '__name__', '?')} 缺少 feature")
    for spec in _TOOLS:
        if not getattr(spec, "feature", ""):
            problems.append(f"工具 {getattr(spec, 'name', '?')} 缺少 feature")
    for key, feature, scenes in _BLOCKS:
        if not feature:
            problems.append(f"注入块 {key} 缺少 feature")
        if not scenes:
            problems.append(f"注入块 {key} 没有声明 scene")
    return problems


def register_block(key: str, *, order: int, render: Callable[..., str | None],
                   budget: int = 0, required: bool = False, feature: str = "",
                   scenes: tuple[str, ...] = ("group", "c2c")) -> None:
    def guarded(ctx: Any) -> str | None:
        if feature and not _feature_on(feature, getattr(ctx, "group_id", None)):
            return None
        return render(ctx)

    slots.register(slots.Block(key=key, order=order, budget=budget, required=required,
                               render=guarded, scenes=scenes))
    _BLOCKS.append((key, feature, tuple(scenes)))
