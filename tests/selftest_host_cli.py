"""本机终端场景适配器自检：注册 host-cli、/chat 调用与场景计数。不联网。"""
from __future__ import annotations

import json
import tempfile
import time
import urllib.request
from pathlib import Path

import agent
import config
import host_cli
import host_client
import host_service


def _get(port: int, path: str, token: str) -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", headers={"X-Host-Token": token}
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    old = {k: getattr(config, k) for k in (
        "HOST_API_HOST", "HOST_API_PORT", "HOST_API_TOKEN", "HOST_DELEGATE_TIMEOUT",
    )}
    old_run = agent.run_agent
    GID, UID = 888_250, 207_250
    server = None
    got: dict = {}
    try:
        print("== 1. 注册本机终端场景 ==")
        config.HOST_API_HOST = "127.0.0.1"
        config.HOST_API_TOKEN = f"cli-{time.time_ns()}"
        server = host_service.start_server(port=0)
        config.HOST_API_PORT = int(server.server_address[1])
        config.HOST_DELEGATE_TIMEOUT = 10.0
        assert host_cli.register() is True
        data = _get(config.HOST_API_PORT, "/host/v1/scenes", config.HOST_API_TOKEN)
        item = next(x for x in data["items"] if x["adapter_id"] == host_cli.ADAPTER_ID)
        assert item["name"] == "本机终端" and item["platform"] == "host-cli", item
        assert item["scenes"] == ["local"] and item["calls"] == 0, item
        assert item["capabilities"] == host_cli.PLATFORM_CAPABILITIES, item
        print("  host-cli 注册元数据 OK")

        print("== 2. host_cli.chat -> /host/v1/chat -> 本机主人场景 ==")

        def fake_run(group_id, user_id, nick, text, images=None, *,
                     is_private=False, is_owner=None):
            got.update({"group_id": group_id, "user_id": user_id, "nick": nick,
                        "text": text, "images": images,
                        "is_private": is_private, "is_owner": is_owner})
            return agent.AgentReply("终端测试回复", "casual")

        agent.run_agent = fake_run
        assert host_cli.chat("你好，主机") == "终端测试回复"
        assert got["group_id"] == config.HOST_SCENE_ID, got
        assert got["text"] == "你好，主机" and got["images"] is None, got
        assert got["is_private"] is True and got["is_owner"] is True, got
        assert got["user_id"] > 0, got
        data = _get(config.HOST_API_PORT, "/host/v1/scenes", config.HOST_API_TOKEN)
        item = next(x for x in data["items"] if x["adapter_id"] == host_cli.ADAPTER_ID)
        assert item["calls"] == 1, item
        print("  /chat 调用、本机主人身份、calls=1 OK")

        print("== 3. 显式会话名与跨进程继续 ==")
        old_data = config.DATA_DIR
        old_post = host_client._post_json
        try:
            with tempfile.TemporaryDirectory(prefix="xiaolanyu-cli-session-") as td:
                config.DATA_DIR = Path(td)
                named = host_cli.session_id_for_name("工作计划")
                assert named.startswith("cli-") and host_cli.session_id_for_name("工作计划") == named
                assert named != host_cli.session_id_for_name("另一个会话")
                assert host_cli.resolve_session("工作计划") == named
                fresh = host_cli.resolve_session()
                assert fresh != named and len(fresh) == 32
                first = host_cli.resolve_session(continue_last=True, remember=True)
                assert first == host_cli._read_remembered_session()
                assert host_cli.resolve_session(continue_last=True) == first
                assert host_cli.resolve_session("工作计划", remember=True) == named
                assert host_cli.resolve_session(continue_last=True) == named
                captured: dict = {}

                def fake_post(path, payload, timeout):
                    captured.update(payload)
                    return {"ok": True, "reply": "explicit-ok"}

                host_client._post_json = fake_post
                assert host_cli.chat("x", session_id="explicit-session") == "explicit-ok"
                assert captured.get("session_id") == "explicit-session", captured
        finally:
            host_client._post_json = old_post
            config.DATA_DIR = old_data
        print("  --session 稳定哈希、--continue 记住上次、显式 session 透传 OK")
    finally:
        agent.run_agent = old_run
        host_service.stop_server()
        if server is not None:
            try:
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        for k, v in old.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
