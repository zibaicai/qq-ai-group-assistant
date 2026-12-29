"""本机终端场景适配器：通过主机服务与助手对话，不依赖 QQ / DSH。

用法：
    python host_cli.py
    python host_cli.py --text "今天怎么样？"
"""
from __future__ import annotations

import argparse
import hashlib
import re
import sys
import uuid
from pathlib import Path

import config
import host_client

ADAPTER_ID = "host-cli"
ADAPTER_NAME = "本机终端"
PLATFORM = "host-cli"
PLATFORM_CAPABILITIES = {"send_image": False, "images": False, "passive_reply": False}
SCENES = ["local"]
SESSION_ID = uuid.uuid4().hex
_SESSION_STATE_FILE = "host_cli_session.txt"
_SESSION_ID_RE = re.compile(r"^[A-Za-z0-9_-]{8,120}$")


def session_id_for_name(name: str) -> str:
    """Stable, bounded session id for a human-readable explicit session name."""
    raw = str(name or "").strip()
    if not raw:
        return ""
    return "cli-" + hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _session_state_path() -> Path:
    return Path(getattr(config, "DATA_DIR", Path.cwd() / "data")) / _SESSION_STATE_FILE


def _read_remembered_session() -> str:
    try:
        value = _session_state_path().read_text(encoding="utf-8").strip()
    except OSError:
        return ""
    return value if _SESSION_ID_RE.fullmatch(value) else ""


def _remember_session(session_id: str) -> None:
    if not _SESSION_ID_RE.fullmatch(str(session_id or "")):
        return
    try:
        path = _session_state_path()
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(session_id) + "\n", encoding="utf-8")
    except OSError:
        pass


def resolve_session(session_name: str = "", *, continue_last: bool = False,
                    remember: bool = False) -> str:
    """Resolve one invocation's session id; persistence is explicit via flags."""
    if str(session_name or "").strip():
        sid = session_id_for_name(session_name)
    elif continue_last:
        sid = _read_remembered_session() or uuid.uuid4().hex
    else:
        sid = uuid.uuid4().hex
    if remember:
        _remember_session(sid)
    return sid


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


def chat(text: str, *, session_id: str | None = None) -> str:
    """发送一条文本给 /host/v1/chat（固定 HOST_SCENE_ID / 主人身份由主机处理）。"""
    sid = str(session_id or SESSION_ID)
    data = host_client._post_json("/host/v1/chat", {
        "text": str(text), "adapter_id": ADAPTER_ID, "adapter_name": ADAPTER_NAME,
        "platform": PLATFORM, "capabilities": PLATFORM_CAPABILITIES,
        "session_id": sid,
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
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--session", metavar="NAME",
                       help="按名称使用稳定会话；可在不同进程间继续同一会话")
    group.add_argument("--continue", dest="continue_last", action="store_true",
                       help="继续上次本机终端保存的会话")
    args = parser.parse_args(argv)
    # Explicit session flags and interactive runs are remembered for --continue.
    # A bare one-shot --text keeps the previous remembered session untouched.
    remember = bool(args.session or args.continue_last or args.text is None)
    session_id = resolve_session(
        args.session or "", continue_last=bool(args.continue_last), remember=remember,
    )
    if not register():
        return 1
    if args.text is not None:
        try:
            print(chat(args.text, session_id=session_id))
            return 0
        except Exception as exc:  # noqa: BLE001
            print(f"对话失败：{type(exc).__name__}: {exc}", file=sys.stderr)
            return 1
    print(f"已连接主机服务（场景 host-cli，会话 {session_id[:10]}）。输入 exit 退出。")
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
            reply = chat(text, session_id=session_id)
            print(f"小蓝鱼> {reply}" if reply else "小蓝鱼> ……")
        except Exception as exc:  # noqa: BLE001
            print(f"对话失败：{type(exc).__name__}: {exc}", file=sys.stderr)


if __name__ == "__main__":
    raise SystemExit(main())
