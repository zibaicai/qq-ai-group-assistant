"""人格层自检：模式判定 + 采样参数 + 提示词组装，不联网。"""
from __future__ import annotations

import agent
import config
import persona

CASES = [
    # (文本, 期望模式, 说明)
    ("@小蓝鱼 在？", persona.MODE_CASUAL, "极短、无技术词"),
    ("哈哈哈笑死", persona.MODE_CASUAL, "纯语气"),
    ("确实", persona.MODE_CASUAL, "两字接话"),
    ("今天好热啊", persona.MODE_CASUAL, "日常感叹"),
    ("离谱", persona.MODE_CASUAL, "吐槽"),
    ("666", persona.MODE_CASUAL, "梗"),
    ("刚吃完饭", persona.MODE_CASUAL, "陈述日常"),
    ("Python 的 GIL 是什么", persona.MODE_TASK, "含技术词与问号"),
    ("帮我看看这段代码为什么报错", persona.MODE_TASK, "请求 + 技术词"),
    ("这个服务部署到 Linux 上起不来", persona.MODE_TASK, "技术陈述"),
    ("```python\nprint(1)\n```", persona.MODE_TASK, "代码块"),
    ("为什么我的 docker 容器连不上数据库？", persona.MODE_TASK, "技术 + 疑问"),
    ("写个脚本把日志按天切开", persona.MODE_TASK, "明确的活"),
    ("我在想，是不是应该把那个接口改成异步的，现在并发一高就超时", persona.MODE_TASK, "长技术描述"),
    # —— 玩笑档（banter）——
    ("我是谁", persona.MODE_BANTER, "自指玩笑"),
    ("你吃的是谁的大米饭", persona.MODE_BANTER, "自指调侃"),
    ("你是不是 AI", persona.MODE_BANTER, "身份试探"),
    ("你住哪", persona.MODE_BANTER, "自指追问"),
    ("你个笨蛋", persona.MODE_BANTER, "骂人玩笑"),
    ("你挺聪明的", persona.MODE_BANTER, "夸奖"),
    ("叫你小蓝鱼你介意吗", persona.MODE_BANTER, "外号试探"),
]


def main() -> None:
    print("== 1. 模式判定 ==")
    bad = 0
    for text, want, why in CASES:
        got = persona.classify(text)
        flag = "OK " if got == want else "FAIL"
        if got != want:
            bad += 1
        print(f"  {flag} {want:<7} → {got:<7} {text[:28]!r}   ({why})")
    assert bad == 0, f"{bad} 条判定不符预期"

    print("== 2. 图片一律走认真模式 ==")
    assert persona.classify("", has_image=True) == persona.MODE_TASK
    print("  OK")

    print("== 3. 采样参数 ==")
    c = persona.sampling(persona.MODE_CASUAL)
    t = persona.sampling(persona.MODE_TASK)
    print(f"  casual: {c}")
    print(f"  task  : {t}")
    assert c["max_tokens"] < t["max_tokens"]
    assert c["temperature"] > t["temperature"]

    print("== 4. 提示词组装 ==")
    msgs = agent.build_messages(999_999, 1001, "张三", persona.MODE_CASUAL)
    system = msgs[0]["content"]
    assert not hasattr(persona, "CANON"), "人格种子应来自 self_profile，不再写死在 persona"
    assert "本群的助手" not in config.SYSTEM_RULES, "规则层不能把身份绑在群里"
    assert "不冒充人类" in config.SYSTEM_RULES
    assert "【身份】" in system and "称呼：小蓝鱼" in system, "身份种子未注入"
    for word in ("蓝鲸", "鲸鱼", "被养在", "吃白饭"):
        assert word not in system, f"旧身份词残留：{word}"
    assert "当前模式：闲聊" in system, "闲聊模式块未注入"
    assert "当前模式：认真" not in system
    assert "不寒暄不卖萌" not in system, "旧规则仍在压人格"
    msgs2 = agent.build_messages(999_999, 1001, "张三", persona.MODE_TASK)
    assert "当前模式：认真" in msgs2[0]["content"]
    print(f"  闲聊 system 长度={len(system)}  认真 system 长度={len(msgs2[0]['content'])}")

    print("== 5. 模式块在最后 ==")
    assert system.rstrip().endswith(persona.STYLE_CASUAL.strip()), "模式块应最后注入"
    print("  OK")

    print("\n自检通过。")


if __name__ == "__main__":
    main()
