"""主机委托自检：host_client → host_service 场景回复、caps 透传、故障回退、跨进程表情队列。不联网。"""
from __future__ import annotations

import socket
import time

import agent
import caps
import config
import host_client
import host_service
import store


def main() -> None:
    old = {k: getattr(config, k) for k in (
        "HOST_DELEGATE", "HOST_DELEGATE_FALLBACK", "HOST_API_HOST",
        "HOST_API_PORT", "HOST_API_TOKEN", "HOST_DELEGATE_TIMEOUT",
    )}
    old_run = agent.run_agent
    old_platform = caps.platform()
    old_caps = caps.capabilities()
    server = None
    GID, UID = 888_231, 207_231
    try:
        print("== 1. host_client 委托到独立 host_service /scene/reply ==")
        config.HOST_API_HOST = "127.0.0.1"
        config.HOST_API_TOKEN = f"delegate-{time.time_ns()}"
        server = host_service.start_server(port=0)
        config.HOST_API_PORT = int(server.server_address[1])
        config.HOST_DELEGATE = True
        config.HOST_DELEGATE_FALLBACK = False
        config.HOST_DELEGATE_TIMEOUT = 10.0
        caps.set_platform("qqofficial", {"send_image": True, "gif_images": False})
        calls: dict = {}

        def fake_remote(group_id, user_id, nick, text, images=None, *, is_private=False, is_owner=None):
            calls.update({"group_id": group_id, "user_id": user_id, "nick": nick,
                          "text": text, "images": images, "is_private": is_private,
                          "is_owner": is_owner, "platform": caps.platform(),
                          "caps": caps.capabilities()})
            return agent.AgentReply("来自主机服务的回复", "casual", store_history=True)

        agent.run_agent = fake_remote
        reply = host_client.run_agent(
            12345, 67890, "测试群友", "对比一下这两款", ["https://example.com/a.png"],
            is_private=False, is_owner=None,
        )
        assert reply.text == "来自主机服务的回复" and reply.mode == "casual", reply
        assert reply.store_history is True
        assert calls["group_id"] == 12345 and calls["user_id"] == 67890, calls
        assert calls["is_private"] is False and calls["is_owner"] is None, calls
        assert calls["images"] == ["https://example.com/a.png"], calls
        assert calls["platform"] == "qqofficial", calls
        assert calls["caps"] == {"send_image": True, "gif_images": False}, calls
        assert caps.platform() == "qqofficial", "主机调用后客户端 caps 应保持不变"
        print("  委托/鉴权/caps 透传/返回结构 OK")

        print("== 2. 主机不可达时回退本进程 agent（可配置）==")
        host_service.stop_server()
        server = None
        with socket.socket() as sock:
            sock.bind(("127.0.0.1", 0))
            dead_port = int(sock.getsockname()[1])
        config.HOST_API_PORT = dead_port
        config.HOST_DELEGATE_FALLBACK = True
        local_calls: list = []

        def fake_local(*args, **kwargs):
            local_calls.append((args, kwargs))
            return agent.AgentReply("本地兜底", "task", store_history=True)

        agent.run_agent = fake_local
        reply2 = host_client.run_agent(GID, UID, "群友", "测试回退", [], is_private=False)
        assert reply2.text == "本地兜底" and local_calls, (reply2, local_calls)
        print("  连接失败 -> 本地 agent 兜底 OK")

        print("== 3. 表情发送队列写入 SQLite，可由另一进程/连接原子取出 ==")
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM sticker_send_queue WHERE group_id=? AND user_id=?", (GID, UID))
        store.sticker_queue_store.queue_send(GID, UID, "stk-cross-process", now=1234.0)
        with store._LOCK:
            row = store._CONN.execute(
                "SELECT assistant_id, sticker_id, queued FROM sticker_send_queue"
                " WHERE group_id=? AND user_id=?", (GID, UID),
            ).fetchone()
        assert row and row["sticker_id"] == "stk-cross-process" and row["queued"] == 1234.0, row
        assert row["assistant_id"] == config.ASSISTANT_ID, row
        assert store.sticker_queue_store.take_queued_send(GID, UID, now=1235.0) == (
            "stk-cross-process", 1234.0
        )
        assert store.sticker_queue_store.take_queued_send(GID, UID, now=1236.0) is None
        store.sticker_queue_store.queue_send(GID, UID, "stk-ttl", now=2000.0)
        assert store.sticker_queue_store.take_queued_send(GID, UID, now=2300.0) is None
        print("  入队/取出/过期 OK")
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
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM sticker_send_queue WHERE group_id=? AND user_id=?", (GID, UID))
    print("\n自检通过。")


if __name__ == "__main__":
    main()
