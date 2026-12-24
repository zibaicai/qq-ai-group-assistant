"""本机终端场景适配器：通过主机服务与助手对话，不依赖 QQ / DSH。

用法：
    python host_cli.py
    python host_cli.py --text "今天怎么样？"
"""
from __future__ import annotations

import argparse
import sys
import uuid

import config
import host_client

ADAPTER_ID = "host-cli"
ADAPTER_NAME = "本机终端"
PLATFORM = "host-cli"
PLATFORM_CAPABILITIES = {"send_image": False, "images": False, "passive_reply": False}
SCENES = ["local"]
SESSION_ID = uuid.uuid4().hex


def register() -> bool:
    try:
        data = host_client._post_json("/host/v1/scene/register", {
            "adapter_id": ADAPTER_ID, "name": ADAPTER_NAME, "platform": PLATFORM,
            "capabilities": PLATFORM_CAPABILITIES, "scenes": SCENES,
        }, 8.0)
        return bool(data.get("ok"))
    except Exception as exc:  # noqa: BLE001
        print(f"主机服务不可用：{type(exc).__name__}: {exc}", file=sys.stderr)
        return False


def chat(text: str) -> str:
    """发送一条文本给 /host/v1/chat（固定 HOST_SCENE_ID / 主人身份由主机处理）。"""
    data = host_client._post_json("/host/v1/chat", {
        "text": str(text), "adapter_id": ADAPTER_ID, "adapter_name": ADAPTER_NAME,
        "platform": PLATFORM, "capabilities": PLATFORM_CAPABILITIES,
        "session_id": SESSION_ID,
    }, float(config.HOST_DELEGATE_TIMEOUT))
    if not data.get("ok"):
        raise RuntimeError(str(data.get("error") or "chat_failed"))
    return str(data.get("reply") or "")


def main(argv: list[str] | None = None) -> int:
    for stream in (sys.stdout, sys.stderr):
        try:
            stream.reconfigure(encoding="utf-8", errors="replace")
        except Exception:  # noqa: BLE001
            pass
    parser = argparse.ArgumentParser(description="小蓝鱼主机 · 本机终端场景")
    parser.add_argument("--text", help="发送一条消息并退出")
    args = parser.parse_args(argv)
    if not register():
        return 1
    if args.text is not None:
        try:
            print(chat(args.text))
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"对话失败：{type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    print("已连接主机服务（场景 host-cli）。输入 exit 退出。")
    while True:
        try:
            text = input("你> ").strip()
        except (EOFError, KeyboardInterrupt):
            print()
            return 0
        if not text:
            continue
        if text.lower() in ("exit", "quit", "/exit", "/quit"):
            return 0
        try:
            reply = chat(text)
            print(f"小蓝鱼> {reply}" if reply else "小蓝鱼> ……")
        except Exception as exc:  # noqa: BLE001
            print(f"对话失败：{type(exc).__name__}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
