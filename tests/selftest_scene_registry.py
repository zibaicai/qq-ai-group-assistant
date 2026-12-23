"""场景注册表自检：适配器登记元数据、/scenes 查询、/scene/reply 调用计数。不联网。"""
from __future__ import annotations

import json
import time
import urllib.request

import agent
import caps
import config
import host_client
import host_service


def _get(port: int, path: str, token: str = "") -> dict:
    req = urllib.request.Request(
        f"http://127.0.0.1:{port}{path}",
        headers={"X-Host-Token": token} if token else {},
    )
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    with opener.open(req, timeout=5) as resp:
        return json.loads(resp.read().decode("utf-8"))


def main() -> None:
    old = {k: getattr(config, k) for k in (
        "HOST_API_HOST", "HOST_API_PORT", "HOST_API_TOKEN",
        "HOST_DELEGATE", "HOST_DELEGATE_FALLBACK", "HOST_DELEGATE_TIMEOUT",
        "TRANSPORT",
    )}
    old_run = agent.run_agent
    old_platform = caps.platform()
    old_caps = caps.capabilities()
    server = None
    GID, UID = 888_241, 207_241
    try:
        print("== 1. 适配器注册并出现在 /host/v1/scenes ==")
        config.HOST_API_HOST = "127.0.0.1"
        config.HOST_API_TOKEN = f"registry-{time.time_ns()}"
        server = host_service.start_server(port=0)
        config.HOST_API_PORT = int(server.server_address[1])
        config.HOST_DELEGATE = True
        config.HOST_DELEGATE_FALLBACK = False
        config.HOST_DELEGATE_TIMEOUT = 10.0
        config.TRANSPORT = "onebot"
        caps.set_platform("onebot", {"send_image": True, "gif_images": True})
        assert host_client.register_scene(
            name="QQ/OneBot 测试", platform="onebot",
            capabilities={"send_image": True, "gif_images": True},
            scenes=["group", "c2c"],
        ) is True
        data = _get(config.HOST_API_PORT, "/host/v1/scenes", config.HOST_API_TOKEN)
        assert data["ok"] and len(data["items"]) == 1, data
        item = data["items"][0]
        assert item["adapter_id"] == host_client.adapter_id(), item
        assert item["name"] == "QQ/OneBot 测试" and item["platform"] == "onebot", item
        assert set(item["scenes"]) == {"group", "c2c"}, item
        assert item["capabilities"] == {"send_image": True, "gif_images": True}, item
        assert item["calls"] == 0, item
        print("  register / scenes OK")

        print("== 2. /scene/reply 自动刷新 last_seen 与调用计数 ==")

        def fake_run(group_id, user_id, nick, text, images=None, *,
                     is_private=False, is_owner=None):
            return agent.AgentReply("注册计数回复", "casual")

        agent.run_agent = fake_run
        first = host_client.run_agent(
            GID, UID, "群友", "测试注册计数", [], is_private=False, is_owner=True,
            group_key="G:registry", reply_to=None,
        )
        assert first.text == "注册计数回复" and getattr(first, "delegated", False), first
        data = _get(config.HOST_API_PORT, "/host/v1/scenes", config.HOST_API_TOKEN)
        item = data["items"][0]
        assert item["calls"] == 1, item
        assert item["last_seen"] >= item["registered"], item
        assert item["name"] == "QQ/OneBot 测试", "reply 不应覆盖已注册的友好名称"
        print("  last_seen / calls 自动更新 OK")

        print("== 3. 未注册 adapter_id 首次回复也能自动出现 ==")
        config.TRANSPORT = "qqofficial"
        caps.set_platform("qqofficial", {"send_image": True, "gif_images": False})
        agent.run_agent = lambda *a, **k: agent.AgentReply("官方测试", "casual")
        host_client.run_agent(
            GID, UID, "群友", "官方测试", [], is_private=False, is_owner=None,
        )
        data = _get(config.HOST_API_PORT, "/host/v1/scenes", config.HOST_API_TOKEN)
        items = {x["adapter_id"]: x for x in data["items"]}
        auto_id = "qq-qqofficial"
        assert auto_id in items and items[auto_id]["calls"] == 1, items
        assert items[auto_id]["name"].startswith("QQ/"), items[auto_id]
        print("  自动登记 QQ/qqofficial OK")
    finally:
        agent.run_agent = old_run
        host_service.stop_server()
        if server is not None:
            try:
                server.server_close()
            except Exception:  # noqa: BLE001
                pass
        caps.set_platform(old_platform, old_caps)
        for k, v in old.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
