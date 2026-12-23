"""主机服务 API v1 自检：不依赖 QQ/DSH，覆盖状态/自我/共享记忆/表情/对话与鉴权。不联网。"""
from __future__ import annotations

import json
import os
import socket
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from types import SimpleNamespace

import caps
import config
import host_service
import store
from features.stickers import library
from store import shared_memory


def _request(port: int, method: str, path: str, *, body=None, token: str = ""):
    headers = {}
    if token:
        headers["X-Host-Token"] = token
    data = None
    if body is not None:
        data = json.dumps(body, ensure_ascii=False).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}", data=data, headers=headers, method=method
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    try:
        with opener.open(req, timeout=5) as resp:
            return resp.status, json.loads(resp.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            payload = json.loads(exc.read().decode("utf-8"))
        except Exception:  # noqa: BLE001
            payload = {}
        return exc.code, payload


def main() -> None:
    old_token = config.HOST_API_TOKEN
    old_aid = config.ASSISTANT_ID
    old_dir = config.STICKER_DIR
    old_scene = config.HOST_SCENE_ID
    old_run = host_service.agent.run_agent
    aid = f"host-selftest-{time.time_ns()}"
    token = f"host-token-{time.time_ns()}"
    mid = None
    server = None
    tmp = tempfile.TemporaryDirectory(prefix="host-service-")
    child = None
    child_out = None
    got: dict = {}

    try:
        config.ASSISTANT_ID = aid
        config.HOST_API_TOKEN = token
        config.HOST_SCENE_ID = -990_123_456
        mid = shared_memory.add_shared(
            "主机服务测试共享记忆-" + aid, tags="host-api", assistant_id=aid
        )
        assert mid

        sticker_dir = Path(tmp.name)
        (sticker_dir / "test-cat.png").write_bytes(b"not-a-real-png")
        (sticker_dir / "manifest.json").write_text(json.dumps({
            "version": 1,
            "stickers": [{
                "id": "host-test-cat", "file": "test-cat.png", "format": "png",
                "verified": True, "enabled": True, "description": "测试猫",
                "category": "测试", "emotions": ["开心"],
            }],
        }, ensure_ascii=False), encoding="utf-8")
        config.STICKER_DIR = sticker_dir
        library.load(force=True)

        server = host_service.start_server(port=0)
        port = int(server.server_address[1])
        auth = {"token": token}

        print("== 1. 鉴权与状态 ==")
        code, _ = _request(port, "GET", "/host/v1/status")
        assert code == 401, code
        code, data = _request(port, "GET", "/host/v1/status", **auth)
        assert code == 200 and data["ok"] and data["assistant_id"] == aid, (code, data)
        assert data["capabilities"] and "chat" in data["capabilities"], data
        print("  未带 token 拒绝、带 token 可读本体状态 OK")

        print("== 2. 自我与共享记忆 ==")
        code, data = _request(port, "GET", "/host/v1/self", **auth)
        assert code == 200 and data["profile"].get("name"), (code, data)
        code, data = _request(
            port, "GET", "/host/v1/memories?q=" + urllib.parse.quote("主机服务测试共享记忆"), **auth
        )
        assert code == 200 and any(aid in x.get("text", "") for x in data["items"]), (code, data)
        print("  self / memories 可读 OK")

        print("== 3. 表情能力经功能扩展点读取 ==")
        code, data = _request(port, "GET", "/host/v1/stickers?q=" + urllib.parse.quote("猫"), **auth)
        assert code == 200 and data["items"], (code, data)
        assert data["items"][0]["id"] == "host-test-cat", data
        assert "file" not in data["items"][0], data
        print("  stickers 检索 OK（不暴露本地路径）")

        print("== 4. 本机对话调用本体 agent ==")

        seen_caps: dict = {}

        def fake_run(group_id, user_id, nick, text, images=None, **kwargs):
            got.clear()
            got.update({"group_id": group_id, "user_id": user_id, "nick": nick,
                        "text": text, "images": images, **kwargs})
            seen_caps.update(platform=caps.platform(), capabilities=caps.capabilities())
            return SimpleNamespace(text="本机测试回复", mode="chat", store_history=True)

        host_service.agent.run_agent = fake_run
        code, data = _request(
            port, "POST", "/host/v1/chat", body={"text": "你好，小蓝鱼"}, **auth
        )
        assert code == 200 and data["reply"] == "本机测试回复", (code, data)
        assert got["group_id"] == config.HOST_SCENE_ID and got["text"] == "你好，小蓝鱼", got
        assert got["is_private"] is True and got["is_owner"] is True, got
        assert isinstance(got["user_id"], int), got
        print("  chat 通过固定本机场景走 run_agent OK")

        print("== 4b. 场景回复委托透传场景与 caps ==")
        old_outer_platform = caps.platform()
        old_outer_caps = caps.capabilities()
        caps.set_platform("outer", {"outer_marker": True})
        try:
            code, data = _request(
                port, "POST", "/host/v1/scene/reply",
                body={
                    "scene": "group", "group_id": 12345, "user_id": 67890,
                    "nick": "测试群友", "text": "对比一下", "images": ["https://example.com/a.png"],
                    "is_private": False, "is_owner": None,
                    "platform": "onebot", "capabilities": {"send_image": True, "gif_images": False},
                }, **auth,
            )
            assert code == 200 and data["ok"] and data["reply"]["text"] == "本机测试回复", (code, data)
            assert got["group_id"] == 12345 and got["user_id"] == 67890, got
            assert got["is_private"] is False and got["is_owner"] is None, got
            assert got["images"] == ["https://example.com/a.png"], got
            assert seen_caps == {"platform": "onebot",
                                 "capabilities": {"send_image": True, "gif_images": False}}, seen_caps
            assert caps.platform() == "outer" and caps.capabilities() == {"outer_marker": True}
        finally:
            caps.set_platform(old_outer_platform, old_outer_caps)
        print("  场景回复委托与 caps 装载/恢复 OK")

        print("== 5. 无 token 时不锁死本机服务，错误请求有保护 ==")
        config.HOST_API_TOKEN = ""
        code, data = _request(port, "GET", "/host/v1/status")
        assert code == 200 and data["ok"], (code, data)
        code, data = _request(port, "POST", "/host/v1/chat", body={}, **auth)
        assert code == 400 and data.get("error") == "text_required", (code, data)
        print("  token 可热关、缺少 text 返回 400 OK")

        print("== 6. 独立常驻入口：host_service.py 自身可启动并写 PID/端口 ==")
        assert store._CONN.execute("PRAGMA journal_mode").fetchone()[0].lower() == "wal"
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            child_port = int(sock.getsockname()[1])
        pid_path = Path(tmp.name) / "host_service.pid"
        env = os.environ.copy()
        env.update({
            "HOST_API_ENABLED": "1", "HOST_API_HOST": "127.0.0.1",
            "HOST_API_PORT": str(child_port), "HOST_API_TOKEN": token,
            "HOST_PID_FILE": str(pid_path),
        })
        root = Path(__file__).resolve().parents[1]
        child = subprocess.Popen(
            [sys.executable, "host_service.py"], cwd=str(root), env=env,
            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True,
        )
        ready = None
        for _ in range(60):
            if child.poll() is not None:
                break
            try:
                code, data = _request(child_port, "GET", "/host/v1/status", token=token)
            except OSError:
                code, data = 0, {}
            if code == 200 and data.get("ok"):
                ready = data
                break
            time.sleep(0.2)
        assert ready is not None, f"host_service.py 未启动，exit={child.poll()}"
        assert ready.get("pid") == child.pid, ready
        assert pid_path.exists() and pid_path.read_text(encoding="utf-8").strip() == str(child.pid)
        print("  独立进程可启动、状态/PID 文件正确 OK")
        child.terminate()
        try:
            child.wait(timeout=8)
        except subprocess.TimeoutExpired:
            child.kill()
            child.wait(timeout=5)
        child_out = child.stdout
        child = None
    finally:
        if child is not None:
            try:
                child.kill()
                child.wait(timeout=5)
            except Exception:  # noqa: BLE001
                pass
            child_out = child.stdout
        if child_out is not None:
            try:
                child_out.close()
            except Exception:  # noqa: BLE001
                pass
        host_service.agent.run_agent = old_run
        host_service.stop_server()
        if server is not None:
            try:
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        config.HOST_API_TOKEN = old_token
        config.ASSISTANT_ID = old_aid
        config.HOST_SCENE_ID = old_scene
        config.STICKER_DIR = old_dir
        library.load(force=True)
        if mid is not None:
            try:
                shared_memory.retire_shared(int(mid), assistant_id=aid)
            except Exception:  # noqa: BLE001
                pass
        tmp.cleanup()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
