"""二级 LLM 预算自检：chat_text 重试/关闭 thinking，主动发言不再用 160 token。"""
from __future__ import annotations

import config
import llm
import agent


def _resp(content="", finish=None):
    return {"choices": [{"message": {"content": content}, "finish_reason": finish}]}


def main() -> None:
    old = llm.chat
    calls: list[dict] = []
    try:
        print("== 1. 正常完成只调用一次 ==")
        llm.chat = lambda payload: (calls.append(payload), _resp("好", "stop"))[1]
        text, _ = llm.chat_text({"messages": [], "max_tokens": 300}, fallback_max_tokens=1000)
        assert text == "好" and len(calls) == 1 and "thinking" not in calls[0]
        print("  ok")

        print("== 2. length -> 提升预算 ==")
        calls.clear()
        seq = iter([_resp("半句", "length"), _resp("完整", "stop")])
        llm.chat = lambda payload: (calls.append(payload), next(seq))[1]
        text, _ = llm.chat_text({"messages": [], "max_tokens": 300}, fallback_max_tokens=1000)
        assert text == "完整" and len(calls) == 2 and calls[1]["max_tokens"] >= 1000, calls
        print("  ok")

        print("== 3. 仍空/截断 -> 第三次关闭 thinking ==")
        calls.clear()
        seq = iter([_resp("", "length"), _resp("", "length"), _resp("终于", "stop")])
        llm.chat = lambda payload: (calls.append(payload), next(seq))[1]
        text, _ = llm.chat_text({"messages": [], "max_tokens": 300}, fallback_max_tokens=1200)
        assert text == "终于" and len(calls) == 3 and calls[2].get("thinking") == {"type": "disabled"}
        assert calls[1]["max_tokens"] == calls[2]["max_tokens"] >= 1200
        print("  ok")

        print("== 4. 主动发言使用新预算并走 chat_text ==")
        calls.clear()
        old_agent_chat = agent.llm.chat
        try:
            agent.llm.chat = lambda payload: (calls.append(payload), _resp("我在", "stop"))[1]
            out = agent.run_proactive(888_191, "help", [("群友", "这个怎么弄")])
            assert out == "我在" and calls[0]["max_tokens"] == config.LLM_PROACTIVE_MAX_TOKENS
            assert calls[0]["max_tokens"] >= 1024
        finally:
            agent.llm.chat = old_agent_chat
        assert config.LLM_DIARY_MAX_TOKENS >= 1024 and config.LLM_VISION_MAX_TOKENS >= 512
        print("  ok")
    finally:
        llm.chat = old
    print("\n自检通过。")


if __name__ == "__main__":
    main()
