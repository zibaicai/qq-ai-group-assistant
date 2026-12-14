"""落盘工具自检：分目录、配额、过期清理、路径安全。"""
from __future__ import annotations

import os
import time
from pathlib import Path

import config
import store
from tooling import app
from tooling.spec import ToolContext
from tooling.tools import files as ftool

UID = 424242


def run(name: str, args: dict, ctx: ToolContext) -> str:
    return app.runner.invoke(name, args, ctx).for_text if False else app.runner.invoke(name, args, ctx).text


def main() -> None:
    ctx = ToolContext(group_id=100000, user_id=UID, nick="测试号")
    root = Path(config.FILE_ROOT)
    print("FILE_ROOT =", root, "存在:", root.exists())

    print("== 1. 正常写入 ==")
    out = run("write_note", {"filename": "会议纪要.md", "content": "# 测试内容\n" * 20}, ctx)
    print(" ", out.replace("\n", " ")[:120])
    files = sorted((root / "notes" / str(UID)).glob("*.md"))
    assert files, "文件没写出来"
    print("  落盘:", files[-1].name, files[-1].stat().st_size, "字节")

    print("== 2. 超大文件被拒 ==")
    big = "x" * (config.FILE_MAX_BYTES + 10)
    out = run("write_note", {"filename": "big.md", "content": big}, ctx)
    assert "太大" in out, out
    print(" ", out[:60])

    print("== 3. 扩展名白名单 ==")
    out = run("write_note", {"filename": "evil.exe", "content": "hello"}, ctx)
    exts = {p.suffix for p in (root / "notes" / str(UID)).iterdir() if p.is_file()}
    assert ".exe" not in exts, exts
    print("  实际扩展名集合:", exts)

    print("== 4. 路径穿越被消毒 ==")
    out = run("write_note", {"filename": "../../evil.md", "content": "x"}, ctx)
    outside = list(root.parent.glob("evil*.md"))
    assert not outside, f"逃出根目录: {outside}"
    print("  根目录外无文件 OK")

    print("== 5. 过期清理 ==")
    old = root / "notes" / str(UID) / "20200101-000000-old.md"
    old.write_text("old", encoding="utf-8")
    past = time.time() - (config.FILE_TTL_DAYS + 5) * 86400
    os.utime(old, (past, past))
    stats = ftool.cleanup()
    assert not old.exists(), "过期文件没被删"
    print("  清理结果:", stats)

    print("== 6. 元数据表 ==")
    print("  files 表:", store.file_stats())

    print("\n落盘自检通过。")


if __name__ == "__main__":
    main()
