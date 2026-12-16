"""注册表：收集 ToolSpec，处理开关、依赖与去重。

开关来源：data/tools.json
    {"web_search": {"enabled": false}, "write_note": {"scope": ["private"]}}

文件缺失时全部按默认值；文件变更后 5 秒内自动生效（无需重启）。
"""
from __future__ import annotations

import json
import threading
import time
from pathlib import Path
from typing import Any, Iterable

import feature_flags

from .spec import ToolSpec


class Registry:
    def __init__(self, config_path: Path | None = None, deps: set[str] | None = None):
        self._specs: dict[str, ToolSpec] = {}
        self._lock = threading.Lock()
        self._config_path = config_path
        self._deps: set[str] = set(deps or ())
        self._switches: dict[str, dict[str, Any]] = {}
        self._switches_mtime: float = 0.0
        self._switches_loaded_at: float = 0.0

    # ---------- 注册 ----------

    def register(self, spec: ToolSpec) -> None:
        with self._lock:
            if spec.name in self._specs:
                raise ValueError(f"工具名重复：{spec.name}")
            self._specs[spec.name] = spec

    def register_all(self, specs: Iterable[ToolSpec]) -> None:
        for s in specs:
            self.register(s)

    def get(self, name: str) -> ToolSpec | None:
        with self._lock:
            return self._specs.get(name)

    def names(self) -> list[str]:
        with self._lock:
            return list(self._specs)

    # ---------- 开关 ----------

    def refresh(self) -> None:
        """按需重读 tools.json（5 秒节流）。"""
        if not self._config_path:
            return
        now = time.time()
        if now - self._switches_loaded_at < 5:
            return
        self._switches_loaded_at = now
        try:
            st = self._config_path.stat()
        except OSError:
            return
        if st.st_mtime == self._switches_mtime:
            return
        try:
            data = json.loads(self._config_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if isinstance(data, dict):
            self._switches = {k: v for k, v in data.items() if isinstance(v, dict)}
            self._switches_mtime = st.st_mtime

    def is_enabled(self, spec: ToolSpec) -> bool:
        if getattr(spec, "feature", ""):
            try:
                if not feature_flags.enabled(spec.feature):
                    return False
            except Exception:  # noqa: BLE001
                pass
        self.refresh()
        sw = self._switches.get(spec.name) or {}
        if "enabled" in sw:
            return bool(sw["enabled"])
        return spec.enabled

    def effective_scope(self, spec: ToolSpec) -> tuple[str, ...]:
        self.refresh()
        sw = self._switches.get(spec.name) or {}
        scopes = sw.get("scope")
        if isinstance(scopes, list) and scopes:
            return tuple(str(x) for x in scopes)
        return spec.scope

    # ---------- 依赖 ----------

    def set_deps(self, deps: set[str]) -> None:
        self._deps = set(deps)

    def missing_deps(self, spec: ToolSpec) -> tuple[str, ...]:
        return tuple(d for d in spec.requires if d not in self._deps)

    # ---------- 给模型 ----------

    def schemas(self, ctx_scopes: tuple[str, ...] = ("group", "private")) -> list[dict[str, Any]]:
        """只输出当前可用工具的 schema——不可用的不占 token。"""
        out: list[dict[str, Any]] = []
        with self._lock:
            specs = list(self._specs.values())
        for spec in specs:
            if not self.is_enabled(spec):
                continue
            if self.missing_deps(spec):
                continue
            effective = set(self.effective_scope(spec))
            if not effective & set(ctx_scopes):
                continue
            out.append(spec.openai_schema())
        return out

    def summary(self) -> list[dict[str, Any]]:
        """诊断用：每个工具的可用状态。"""
        with self._lock:
            specs = list(self._specs.values())
        rows = []
        for spec in specs:
            rows.append({
                "name": spec.name,
                "version": spec.version,
                "enabled": self.is_enabled(spec),
                "missing_deps": list(self.missing_deps(spec)),
                "scope": list(self.effective_scope(spec)),
            })
        return rows
