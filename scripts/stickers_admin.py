"""本地表情包管理脚本（主库机器使用）。

用法：
  python scripts/stickers_admin.py list [--pending]
  python scripts/stickers_admin.py verify <id>
  python scripts/stickers_admin.py disable|enable <id>
  python scripts/stickers_admin.py tag <id> [--category X] [--description X]
      [--scenes a,b] [--intents a,b] [--emotions a,b] [--tones a,b] [--avoids a,b]
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import config  # noqa: E402
from features.stickers import library as stickers  # noqa: E402


def _require_master() -> bool:
    if getattr(config, "STICKERS_MASTER", False):
        return True
    print("当前不是主库（STICKER_MASTER 未开启），只能查看，不能修改。")
    return False


def main() -> int:
    ap = argparse.ArgumentParser(description="表情包 manifest 管理")
    sub = ap.add_subparsers(dest="cmd", required=True)
    p_list = sub.add_parser("list")
    p_list.add_argument("--pending", action="store_true")
    for name in ("verify", "disable", "enable"):
        sub.add_parser(name).add_argument("sticker_id")
    p_tag = sub.add_parser("tag")
    p_tag.add_argument("sticker_id")
    for field in ("category", "description", "ocr", "scenes", "intents", "emotions", "tones", "avoids"):
        p_tag.add_argument("--" + field, default=None)
    args = ap.parse_args()

    if args.cmd == "list":
        rows = stickers.admin_pending(100) if args.pending else stickers.admin_list(100)
        print("\n".join(rows) if rows else "没有表情。")
        return 0
    if not _require_master():
        return 2
    if args.cmd in ("verify", "disable", "enable"):
        ok, msg = stickers.update_entry(
            args.sticker_id,
            **({"verified": True} if args.cmd == "verify" else
               {"enabled": args.cmd == "enable"}),
        )
    else:
        fields = {k: getattr(args, k) for k in
                  ("category", "description", "ocr", "scenes", "intents", "emotions", "tones", "avoids")
                  if getattr(args, k) is not None}
        if not fields:
            print("tag 需要至少一个字段。")
            return 2
        ok, msg = stickers.update_entry(args.sticker_id, **fields)
    print(("已处理：" if ok else "失败：") + msg)
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main())
