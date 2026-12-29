"""专用主机自主模式：默认关闭、owner-only、通用 exec/读写/审计。"""
from __future__ import annotations

import re
import subprocess
import sys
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
            "HOST_AUTONOMY_MAX_WRITE_CHARS", "HOST_API_TOKEN")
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
            config.HOST_API_TOKEN = ""
            missing_token = tool.host_exec.handler(
                {"command": "print(1)", "shell": "python"}, owner,
            )
            assert "HOST_API_TOKEN" in missing_token, missing_token
            config.HOST_API_TOKEN = "selftest-host-ops-token"
            config.HOST_AUTONOMY_MAX_OUTPUT = 500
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
            huge = tool.host_exec.handler(
                {"command": "print('x' * 5000)", "shell": "python"}, owner,
            )
            assert "输出已截断" in huge and huge.count("x") <= 700, len(huge)
            if sys.platform.startswith("win"):
                spawn_out = tool.host_exec.handler({"command": (
                    "import subprocess,sys; c=subprocess.Popen([sys.executable,'-c',"
                    "'import time; time.sleep(30)'], creationflags=subprocess.DETACHED_PROCESS|"
                    "subprocess.CREATE_NEW_PROCESS_GROUP, stdin=subprocess.DEVNULL, "
                    "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(c.pid)"
                ), "shell": "python"}, owner)
                m = re.search(r"stdout:\n(\d+)", spawn_out)
                assert m, spawn_out
                child_pid = int(m.group(1))
                time.sleep(0.4)
                listing = subprocess.run(
                    ["tasklist", "/FI", f"PID eq {child_pid}", "/NH"],
                    capture_output=True, text=True,
                ).stdout
                alive = str(child_pid) in listing
                if alive:
                    subprocess.run(["taskkill", "/PID", str(child_pid), "/F"],
                                   stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
                assert not alive, "host_exec Job Object should clean orphans after normal exit"

            target = Path(td) / "nested" / "note.txt"
            w1 = tool.host_write_file.handler({"path": str(target), "content": "第一版\n"}, owner)
            assert "写入" in w1 and target.read_text(encoding="utf-8") == "第一版\n", w1
            w2 = tool.host_write_file.handler({"path": str(target), "content": "追加\n", "append": True}, owner)
            assert "追加" in w2 and target.read_text(encoding="utf-8") == "第一版\n追加\n", w2
            w3 = tool.host_write_file.handler({"path": str(target), "content": "第二版\n"}, owner)
            assert "旧文件备份" in w3 and target.read_text(encoding="utf-8") == "第二版\n", w3
            w4 = tool.host_write_file.handler({"path": str(target), "content": "第三版\n"}, owner)
            assert "旧文件备份" in w4 and target.read_text(encoding="utf-8") == "第三版\n", w4
            backups = list((Path(td) / "data" / "host_ops_backups").glob("*.bak"))
            assert len(backups) >= 2, backups
            read = tool.host_read_file.handler({"path": str(target)}, owner)
            assert "第三版" in read, read
            listing = tool.host_list_dir.handler({"path": str(Path(td) / "nested")}, owner)
            assert "note.txt" in listing, listing
            runs = store.host_ops_store.list_runs(limit=20)
            assert runs and any(r["tool"] == "host_exec" for r in runs)
            assert any(r["timed_out"] for r in runs)
            assert "主机操作审计" in tool.host_ops_runs.handler({}, owner)
            print("默认关闭/owner-only/token 前提/exec/超时/截断/进程清理/读写/唯一备份/目录/审计 OK")
    finally:
        _clean()
        config.ASSISTANT_ID = old_aid
        config.DATA_DIR = old_data
        for k, v in old_cfg.items():
            setattr(config, k, v)
    print("\n自检通过。")


if __name__ == "__main__":
    main()
