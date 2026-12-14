"""文件类工具：write_note（按用户分目录 + 配额 + 30 天过期）。"""
from __future__ import annotations

import os
import re
import time
from pathlib import Path
from typing import Any

import config
import store
from tooling.spec import ToolContext, tool

ALLOWED_EXT = {".md", ".txt", ".csv", ".json"}
_FALLBACK_ROOT = config.DATA_DIR / "out"
_root_lock_state: dict[str, bool] = {}


def _safe_name(filename: str) -> tuple[str, str]:
    """返回 (主干, 扩展名)。过滤路径穿越、保留中文。"""
    raw = (filename or "note").strip().replace("\\", "_").replace("/", "_")
    raw = raw.replace("..", "_")
    stem = Path(raw).stem
    ext = Path(raw).suffix.lower()
    if ext not in ALLOWED_EXT:
        ext = ".md"
    stem = re.sub(r"[^\w\u4e00-\u9fff.\-]", "_", stem)[:60] or "note"
    return stem, ext


def _pick_root() -> Path:
    """优先用配置的 FILE_ROOT；不可写时回落到 data/out。"""
    root = Path(config.FILE_ROOT)
    key = str(root)
    cached = _root_lock_state.get(key)
    if cached is not None:
        return root if cached else _FALLBACK_ROOT
    ok = False
    try:
        root.mkdir(parents=True, exist_ok=True)
        probe = root / f".probe-{os.getpid()}"
        probe.write_text("ok", encoding="utf-8")
        probe.unlink()
        ok = True
    except Exception:  # noqa: BLE001
        ok = False
    _root_lock_state[key] = ok
    return root if ok else _FALLBACK_ROOT


def _user_dir(root: Path, user_id: int) -> Path:
    d = root / "notes" / str(int(user_id))
    d.mkdir(parents=True, exist_ok=True)
    return d


def cleanup(now: float | None = None, root: Path | None = None) -> dict[str, int]:
    """删除过期文件、空目录，并回收超出全局配额的最旧文件。"""
    stamp = time.time() if now is None else now
    base = root or _pick_root()
    removed = 0
    freed = 0
    if not base.exists():
        return {"removed": 0, "freed_mb": 0}

    cutoff = stamp - config.FILE_TTL_DAYS * 86400
    entries: list[tuple[float, int, Path]] = []
    for path in base.rglob("*"):
        if not path.is_file():
            continue
        try:
            st = path.stat()
        except OSError:
            continue
        if st.st_mtime < cutoff:
            try:
                path.unlink()
                store.remove_file_record(str(path))
                removed += 1
                freed += st.st_size
            except OSError:
                pass
            continue
        entries.append((st.st_mtime, st.st_size, path))

    # 全局配额：按最旧优先删
    total = sum(sz for _, sz, _ in entries)
    limit = config.FILE_MAX_TOTAL_MB * 1048576
    if total > limit:
        for _, sz, path in sorted(entries):
            if total <= limit:
                break
            try:
                path.unlink()
                store.remove_file_record(str(path))
                removed += 1
                freed += sz
                total -= sz
            except OSError:
                pass

    # 清理空目录
    for d in sorted((p for p in base.rglob("*") if p.is_dir()), reverse=True):
        try:
            if not any(d.iterdir()):
                d.rmdir()
        except OSError:
            pass

    return {"removed": removed, "freed_mb": round(freed / 1048576, 2)}


def _check_quota(user_id: int, extra: int) -> str:
    if extra > config.FILE_MAX_BYTES:
        return f"文件太大（上限 {config.FILE_MAX_BYTES // 1024} KB），请精简后再写。"
    used = store.user_file_bytes(user_id)
    if used + extra > config.FILE_MAX_PER_USER_MB * 1048576:
        return (
            f"你的文件空间已满（上限 {config.FILE_MAX_PER_USER_MB} MB）。"
            f"旧文件会在 {config.FILE_TTL_DAYS} 天后自动清理，也可以先自己保存到本地再让我删。"
        )
    if store.total_file_bytes() + extra > config.FILE_MAX_TOTAL_MB * 1048576:
        return "服务器文件空间已满，请联系管理员清理。"
    return ""


@tool(
    name="write_note",
    description=(
        "把整理好的内容写成文件保存。用于产出较长的文档草稿、清单或代码片段。"
        "文件按你的 QQ 号分目录存放，30 天后自动清理。"
    ),
    parameters={
        "type": "object",
        "properties": {
            "filename": {"type": "string", "description": "文件名，如 会议纪要.md"},
            "content": {"type": "string", "description": "要写入的完整内容"},
        },
        "required": ["filename", "content"],
    },
    timeout=10,
    max_chars=500,
)
def write_note(args: dict[str, Any], ctx: ToolContext) -> str:
    content = str(args.get("content", ""))
    if not content.strip():
        return "内容为空，没有写入。"

    stem, ext = _safe_name(str(args.get("filename", "note")))
    payload = content.encode("utf-8")
    err = _check_quota(ctx.user_id, len(payload))
    if err:
        return err

    # 惰性清理：写入前顺手回收过期文件（一天最多一次）
    cleanup()

    root = _pick_root()
    target_dir = _user_dir(root, ctx.user_id)
    name = f"{time.strftime('%Y%m%d-%H%M%S')}-{stem}{ext}"
    path = target_dir / name

    # 路径安全：解析后必须仍在根目录内
    try:
        resolved = path.resolve()
        if root.resolve() not in resolved.parents:
            return "文件名不合法，请换一个。"
    except OSError:
        return "文件名不合法，请换一个。"

    try:
        tmp = path.with_suffix(path.suffix + ".part")
        tmp.write_bytes(payload)
        tmp.replace(path)
    except OSError as exc:
        return f"写入失败：{type(exc).__name__}"

    store.add_file(ctx.group_id, ctx.user_id, name, str(path), len(payload))
    where = "服务器文件目录" if str(root) == str(config.FILE_ROOT) else "本地备份目录"
    return (
        f"已写入{where}：{name}（{len(payload)} 字节）\n"
        f"保留 {config.FILE_TTL_DAYS} 天后自动清理；重要内容请自行保存到本地。"
    )
