"""专用主机自主模式：默认关闭、owner-only、通用 exec/读写/审计。"""
from __future__ import annotations

import tempfile
import time
from pathlib import Path
from types import SimpleNamespace

import config
import store
from features.host_ops import tool
from tooling.spec import ToolContext

AID = "selftest-host-ops"


def _clean() -> None:
    with store._LOCK, store._CONN:
        store._CONN.execute("DELETE FROM host_op_runs WHERE assistant_id=?", (AID,))


def main() -> None:
    old_aid = config.ASSISTANT_ID
    old_data = config.DATA_DIR
    keys = ("HOST_AUTONOMY_ENABLED", "HOST_AUTONOMY_MAX_TIMEOUT", "HOST_AUTONOMY_MAX_OUTPUT",
            "HOST_AUTONOMY_MAX_WRITE_CHARS")
    old_cfg = {k: getattr(config, k) for k in keys}
    config.ASSISTANT_ID = AID
    _clean()
    try:
        with tempfile.TemporaryDirectory(prefix="xiaolanyu-host-ops-") as td:
            config.DATA_DIR = Path(td) / "data"
            config.HOST_AUTONOMY_ENABLED = False
            owner = ToolContext(is_owner=True, scene_type="local", user_id=1, turn_id="selftest-host-ops:owner")
            owner_c2c = ToolContext(is_owner=True, scene_type="c2c", user_id=1, turn_id="selftest-host-ops:c2c")
            bad = ToolContext(is_owner=False, scene_type="c2c", user_id=2, turn_id="selftest-host-ops:bad")
            group = ToolContext(is_owner=True, scene_type="group", user_id=1, turn_id="selftest-host-ops:group")
            assert "未启用" in tool.host_exec.handler({"command": "print(1)", "shell": "python"}, owner)
            config.HOST_AUTONOMY_ENABLED = True
            assert "只有主人" in tool.host_exec.handler({"command": "print(1)", "shell": "python"}, bad)
            assert "主人本机或主人私聊" in tool.host_exec.handler({"command": "print(1)", "shell": "python"}, group)
            out = tool.host_exec.handler({"command": "print('hello_host_ops')", "shell": "python"},
                                          owner)
            assert "hello_host_ops" in out and "成功" in out, out
            out_c2c = tool.host_exec.handler({"command": "print('c2c_ok')", "shell": "python"},
                                              owner_c2c)
            assert "c2c_ok" in out_c2c, out_c2c
            t0 = time.time()
            timed = tool.host_exec.handler(
                {"command": "import time; time.sleep(5)", "shell": "python", "timeout_sec": 1},
                owner,
            )
            assert "超时" in timed and time.time() - t0 < 4.5, timed

            target = Path(td) / "nested" / "note.txt"
            w1 = tool.host_write_file.handler({"path": str(target), "content": "第一版\n"}, owner)
            assert "写入" in w1 and target.read_text(encoding="utf-8") == "第一版\n", w1
            w2 = tool.host_write_file.handler({"path": str(target), "content": "追加\n", "append": True}, owner)
            assert "追加" in w2 and target.read_text(encoding="utf-8") == "第一版\n追加\n", w2
            w3 = tool.host_write_file.handler({"path": str(target), "content": "第二版\n"}, owner)
            assert "旧文件备份" in w3 and target.read_text(encoding="utf-8") == "第二版\n", w3
            read = tool.host_read_file.handler({"path": str(target)}, owner)
            assert "第二版" in read, read
            listing = tool.host_list_dir.handler({"path": str(Path(td) / "nested")}, owner)
            assert "note.txt" in listing, listing
            runs = store.host_ops_store.list_runs(limit=20)
            assert runs and any(r["tool"] == "host_exec" for r in runs)
            assert any(r["timed_out"] for r in runs)
            assert "主机操作审计" in tool.host_ops_runs.handler({}, owner)
            print("默认关闭/owner-only/exec/超时/读写/追加/备份/目录/审计 OK")
    finally:
        _clean()
        config.ASSISTANT_ID = old_aid
        config.DATA_DIR = old_data
        for k, v in old_cfg.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
