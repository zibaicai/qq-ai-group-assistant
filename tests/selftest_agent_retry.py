"""思考预算与截断重试自检。不联网。"""
from __future__ import annotations

import agent
import persona
import store

GID = 888_097
UID = 20097


def clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM messages WHERE group_id=?", (GID,))


def _resp(content: str, *, finish: str = "stop", reasoning: str = "") -> dict:
    return {
        "choices": [{
            "finish_reason": finish,
            "message": {"content": content, "reasoning_content": reasoning},
        }],
        "usage": {"completion_tokens": 2300, "prompt_tokens": 10},
    }


def main() -> None:
    clean()
    print("== 1. 采样预算给推理模型留空间 ==")
    casual = persona.sampling(persona.MODE_CASUAL)["max_tokens"]
    banter = persona.sampling(persona.MODE_BANTER)["max_tokens"]
    task = persona.sampling(persona.MODE_TASK)["max_tokens"]
    assert casual >= 1024 and banter >= 1024, (casual, banter)
    assert casual < task, (casual, task)
    print(f"  casual={casual} banter={banter} task={task}")

    orig_chat = agent.llm.chat
    orig_build = agent.build_messages
    try:
        print("== 2. 普通调用：先提升预算重试 ==")
        calls: list[dict] = []

        def fake_once(payload: dict) -> dict:
            calls.append(payload)
            return _resp("完整回答")

        agent.llm.chat = fake_once
        out = agent._retry_reply(
            [{"role": "user", "content": "hi"}], mode="casual",
            base_max_tokens=1024, temperature=0.9, reason="length",
        )
        assert out is not None and out.text == "完整回答"
        assert calls[0]["max_tokens"] == 2048 and "tools" not in calls[0]
        assert "thinking" not in calls[0]
        print("  ", calls[0]["max_tokens"])

        print("== 3. 提升预算仍截断：关闭思考再试 ==")
        calls.clear()
        replies = [
            _resp("半截", finish="length", reasoning="想很久"),
            _resp("完整回答"),
        ]

        def fake_twice(payload: dict) -> dict:
            calls.append(payload)
            return replies.pop(0)

        agent.llm.chat = fake_twice
        out = agent._retry_reply(
            [{"role": "user", "content": "hi"}], mode="casual",
            base_max_tokens=1024, temperature=0.9, reason="length",
        )
        assert out is not None and out.text == "完整回答"
        assert len(calls) == 2
        assert calls[1]["thinking"] == {"type": "disabled"}
        print("  ", calls[1]["max_tokens"], calls[1]["thinking"])

        print("== 4. run_agent：length 截断不直接发半句，自动重试 ==")
        calls.clear()
        replies = [
            _resp("肩线", finish="length", reasoning="想很久"),
            _resp("完整回答"),
        ]

        def fake_run(payload: dict) -> dict:
            calls.append(payload)
            return replies.pop(0)

        agent.llm.chat = fake_run
        agent.build_messages = lambda *a, **k: [{"role": "user", "content": "hi"}]
        result = agent.run_agent(GID, UID, "月巴龙", "从人体比例，画风等角度呢")
        assert result.text == "完整回答", result
        assert len(calls) == 2
        assert calls[0]["tools"] and calls[1].get("tools") is None
        assert calls[1]["max_tokens"] > calls[0]["max_tokens"]
        print("  ", result.text)

        print("== 5. 重试全失败：返回明确提示而不是空占位 ==")
        calls.clear()
        agent.llm.chat = lambda payload: (
            calls.append(payload) or _resp("", finish="length", reasoning="想很久")
        )
        result = agent.run_agent(GID, UID, "月巴龙", "从人体比例，画风等角度呢")
        assert result.text == agent.FAILED_REPLY, result
        assert result.store_history is False
        assert len(calls) == 3
        assert calls[-1]["thinking"] == {"type": "disabled"}
        print("  ", result.text)
    finally:
        agent.llm.chat = orig_chat
        agent.build_messages = orig_build
        clean()
    print("\n自检通过。")


if __name__ == "__main__":
    main()
