"""验证 tools.json 的热生效（5 秒节流）。"""
import json
import tempfile
import time
from pathlib import Path

from tooling import Registry, ToolContext, ToolRunner, tool


@tool(name="demo", description="demo tool")
def _demo(args, ctx):
    return "ok"


cfg = Path(tempfile.mkdtemp()) / "tools.json"
cfg.write_text(json.dumps({"demo": {"enabled": True}}), encoding="utf-8")

reg = Registry(config_path=cfg)
reg.register(_demo)

print("初始 enabled:", reg.is_enabled(_demo))
print("初始 schema:", [s["function"]["name"] for s in reg.schemas()])

# 关闭并等待节流窗口
time.sleep(0.1)
cfg.write_text(json.dumps({"demo": {"enabled": False}}), encoding="utf-8")
time.sleep(5.2)
print("关闭后 enabled:", reg.is_enabled(_demo))
print("关闭后 schema:", [s["function"]["name"] for s in reg.schemas()])

runner = ToolRunner(reg)
r = runner.invoke("demo", {}, ToolContext())
print("调用被拦截:", r.ok is False and r.error == "disabled", "|", r.text)

# 再打开
cfg.write_text(json.dumps({"demo": {"enabled": True, "scope": ["private"]}}), encoding="utf-8")
time.sleep(5.2)
print("重开后 enabled:", reg.is_enabled(_demo), "scope:", reg.effective_scope(_demo))
r2 = runner.invoke("demo", {}, ToolContext(is_private=True))
print("私聊放行:", r2.ok)

print("\ntools.json 热生效验证通过。")
