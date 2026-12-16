"""工具层骨架自检：不依赖网络，验证五道闸门与故障隔离。"""
from __future__ import annotations

import json
import tempfile
import time
from pathlib import Path

from tooling import Registry, ToolContext, ToolRunner, tool


@tool(name="ok_tool", description="正常返回", parameters={"type": "object", "properties": {}})
def _ok(args, ctx):
    return "hello " + str(ctx.nick)


@tool(name="slow_tool", description="卡住 5 秒", timeout=0.3)
def _slow(args, ctx):
    time.sleep(5)
    return "never"


@tool(name="boom_tool", description="抛异常")
def _boom(args, ctx):
    raise RuntimeError("kaboom")


@tool(name="big_tool", description="超长输出", max_chars=100)
def _big(args, ctx):
    return "x" * 5000


@tool(name="off_tool", description="被开关关闭")
def _off(args, ctx):
    return "should not run"


@tool(name="dep_tool", description="依赖未满足", requires=("search_key",))
def _dep(args, ctx):
    return "needs key"


@tool(name="private_tool", description="仅私聊可用", scope=("private",))
def _priv(args, ctx):
    return "private only"


def main() -> None:
    tmp = Path(tempfile.mkdtemp()) / "tools.json"
    tmp.write_text(json.dumps({"off_tool": {"enabled": False}}), encoding="utf-8")

    reg = Registry(config_path=tmp, deps=set())
    reg.register_all([_ok, _slow, _boom, _big, _off, _dep, _priv])

    events: list[str] = []
    runner = ToolRunner(reg, on_event=events.append)
    ctx = ToolContext(group_id=1, user_id=2, nick="张三", turn_id="t1")

    print("== 1. 正常调用 ==")
    r = runner.invoke("ok_tool", {}, ctx)
    assert r.ok and r.text == "hello 张三", r
    print("ok:", r.text, f"{r.latency_ms}ms")

    print("== 2. 超时隔离 ==")
    t0 = time.perf_counter()
    r = runner.invoke("slow_tool", {}, ctx)
    elapsed = time.perf_counter() - t0
    assert not r.ok and r.timed_out, r
    assert elapsed < 1.5, f"超时没生效，耗时 {elapsed:.2f}s"
    print(f"timeout 生效，耗时 {elapsed:.2f}s（工具本身要 5s）")

    print("== 3. 异常不冒泡 ==")
    r = runner.invoke("boom_tool", {}, ctx)
    assert not r.ok and "RuntimeError" in r.error, r
    print("error 归一:", r.error)

    print("== 4. 输出截断 ==")
    r = runner.invoke("big_tool", {}, ctx)
    assert r.ok and r.truncated and len(r.text) <= 110, (r.ok, r.truncated, len(r.text))
    print("truncated:", r.truncated, "长度:", len(r.text))

    print("== 5. 开关关闭 ==")
    r = runner.invoke("off_tool", {}, ctx)
    assert not r.ok and r.error == "disabled", r
    print("disabled 拦截:", r.text)

    print("== 6. 依赖未满足 ==")
    r = runner.invoke("dep_tool", {}, ctx)
    assert not r.ok and r.error.startswith("dep_missing"), r
    print("dep 拦截:", r.text)

    print("== 7. 场景权限 ==")
    r = runner.invoke("private_tool", {}, ctx)          # 群聊上下文
    assert not r.ok and r.error == "forbidden", r
    r2 = runner.invoke("private_tool", {}, ToolContext(is_private=True))
    assert r2.ok, r2
    print("群聊拒绝 / 私聊放行 OK")

    print("== 8. 未知工具 ==")
    r = runner.invoke("nope", {}, ctx)
    assert not r.ok and r.error == "unknown_tool", r
    print("unknown 拦截:", r.text)

    print("== 9. schemas 只给可用工具 ==")
    names = [s["function"]["name"] for s in reg.schemas()]
    assert "off_tool" not in names and "dep_tool" not in names, names
    assert "ok_tool" in names, names
    print("暴露给模型:", names)

    print("== 10. 指标 ==")
    m = runner.metrics()
    assert m["slow_tool"]["timeouts"] == 1, m
    assert m["boom_tool"]["errors"] == 1, m
    print(json.dumps({k: v for k, v in m.items() if k in ("ok_tool", "slow_tool", "boom_tool")},
                     ensure_ascii=False, indent=2))

    print("== 11. 重复注册要报错 ==")
    try:
        reg.register(_ok)
        raise AssertionError("应当报重复")
    except ValueError as exc:
        print("拒绝重复:", exc)

    print("\n工具层骨架自检通过。")


if __name__ == "__main__":
    main()
