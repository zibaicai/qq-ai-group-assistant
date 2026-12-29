"""本机任务执行能力自检：仅主人 local、固定模板、无 shell、cwd 越界/超时/输出截断/审计。"""
from __future__ import annotations

import json
import pathlib
import re
import subprocess
import sys
import tempfile
import time

import config
import store
from features.local_tasks import runner, tool
from tooling.spec import ToolContext


def main() -> None:
    old = {k: getattr(config, k) for k in (
        "LOCAL_TASKS_ENABLED", "LOCAL_TASK_CONFIG", "HOST_API_TOKEN",
    )}
    store._CONN.execute("DELETE FROM local_task_runs WHERE turn_id LIKE 'selftest-local-tasks:%'")
    store._CONN.commit()
    active = {"turn": 0}
    try:
        with tempfile.TemporaryDirectory(prefix="xiaolanyu-local-task-") as td:
            root = pathlib.Path(td)
            ws = root / "workspace"
            ws.mkdir()
            (ws / "hello.txt").write_text("workspace", encoding="utf-8")
            cfg_path = root / "local_tasks.json"
            code = lambda s: [sys.executable, "-c", s]
            cfg_path.write_text(json.dumps({
                "enabled": True,
                "workspace_root": str(ws),
                "max_timeout_sec": 5,
                "max_output_chars": 1000,
                "tasks": {
                    "echo_ok": {"argv": code("print('hello_task')"), "cwd": ".", "timeout_sec": 3},
                    "fail": {"argv": code("import sys; print('bad detail', file=sys.stderr); sys.exit(3)"), "timeout_sec": 3},
                    "sleep": {"argv": code("import time; time.sleep(5)"), "timeout_sec": 1},
                    "escape": {"argv": code("print(1)"), "cwd": "../"},
                    "huge": {"argv": code("print('x' * 5000)"), "timeout_sec": 3},
                    "spawn": {"argv": code(
                        "import subprocess,sys; c=subprocess.Popen([sys.executable,'-c',"
                        "'import time; time.sleep(30)'], creationflags=subprocess.DETACHED_PROCESS|"
                        "subprocess.CREATE_NEW_PROCESS_GROUP, stdin=subprocess.DEVNULL, "
                        "stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL); print(c.pid)"
                    ), "timeout_sec": 3},
                },
            }, ensure_ascii=False), encoding="utf-8")
            config.LOCAL_TASKS_ENABLED = True
            config.LOCAL_TASK_CONFIG = str(cfg_path)
            config.HOST_API_TOKEN = "selftest-local-task-token"
            okctx = ToolContext(is_owner=True, scene_type="local", user_id=101, turn_id="selftest-local-tasks:1")
            qqctx = ToolContext(is_owner=True, scene_type="c2c", user_id=101, turn_id="selftest-local-tasks:qq")
            badctx = ToolContext(is_owner=False, scene_type="local", user_id=102, turn_id="selftest-local-tasks:2")

            print("== 1. 仅主人 local 可调用；QQ owner 与非 owner 拒绝 ==")
            assert "只能在主人本机" in tool.local_task_run.handler({"task_name": "echo_ok"}, qqctx)
            assert "只能在主人本机" in tool.local_task_run.handler({"task_name": "echo_ok"}, badctx)
            print("  owner/local 边界 OK")

            print("== 2. 固定模板成功、失败、超时、截断、cwd 隔离 ==")
            out = tool.local_task_run.handler({"task_name": "echo_ok"}, okctx)
            assert "成功" in out and "hello_task" in out and "exit=0" in out, out
            out = tool.local_task_run.handler({"task_name": "fail"}, okctx)
            assert "失败" in out and "exit=3" in out and "bad detail" in out, out
            t0 = time.time()
            out = tool.local_task_run.handler({"task_name": "sleep"}, okctx)
            assert "超时" in out and time.time() - t0 < 4.5, out
            out = tool.local_task_run.handler({"task_name": "escape"}, okctx)
            assert "未执行" in out or "cwd_outside_workspace" in out, out
            out = tool.local_task_run.handler({"task_name": "huge"}, okctx)
            assert "输出已截断" in out, out
            out = tool.local_task_run.handler({"task_name": "does_not_exist"}, okctx)
            assert "未执行" in out, out
            print("  成功/失败/超时/截断/cwd/未知任务 OK")

            print("== 3. 关闭开关直接拒绝；审计记录 ==")
            config.LOCAL_TASKS_ENABLED = False
            off = tool.local_task_run.handler({"task_name": "echo_ok"}, okctx)
            assert "未启用" in off, off
            config.LOCAL_TASKS_ENABLED = True
            runs = store.local_tasks_store.list_runs(limit=30)
            ours = [r for r in runs if str(r.get("turn_id") or "").startswith("selftest-local-tasks:")]
            assert len(ours) >= 5, [r["task_name"] for r in ours]
            assert any(r["status"] == "ok" for r in ours)
            assert any(r["status"] == "failed" and r["exit_code"] == 3 for r in ours)
            assert any(r["status"] == "timeout" and r["timed_out"] for r in ours)
            assert any(r["status"] == "denied" and r["task_name"] == "escape" for r in ours)
            assert any(r["status"] == "denied" and r["task_name"] == "does_not_exist" for r in ours)
            names = runner.describe_tasks()["tasks"]
            assert "echo_ok" in names and not any("SELFTEST" in n for n in names)
            print("  disabled/审计/模板摘要 OK")

            print("== 4. token 前提与工作区敏感路径拒绝 ==")
            config.HOST_API_TOKEN = ""
            cfg_bad, err_bad = runner._load()
            assert cfg_bad is None and err_bad == "host_token_required", err_bad
            assert "HOST_API_TOKEN" in tool.local_task_run.handler({"task_name": "echo_ok"}, okctx)
            config.HOST_API_TOKEN = "selftest-local-task-token"
            original_cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
            for label, bad in (
                ("repo", pathlib.Path(config.BASE_DIR)),
                ("data", pathlib.Path(config.DATA_DIR)),
                ("repo_subdir", pathlib.Path(config.BASE_DIR) / "tests"),
            ):
                bad_path = root / f"bad-workspace-{label}.json"
                bad_cfg = dict(original_cfg, workspace_root=str(bad))
                bad_path.write_text(json.dumps(bad_cfg, ensure_ascii=False), encoding="utf-8")
                config.LOCAL_TASK_CONFIG = str(bad_path)
                loaded, err = runner._load()
                assert loaded is None and err == "workspace_sensitive_path", (label, err)
                assert "工作区不能是" in tool.local_task_run.handler({"task_name": "echo_ok"}, okctx)
            config.LOCAL_TASK_CONFIG = str(cfg_path)
            loaded, err = runner._load()
            assert loaded is not None and not err, err
            print("  HOST_API_TOKEN 为空禁用；repo/data/子目录工作区拒绝 OK")
            if sys.platform.startswith("win"):
                spawned = tool.local_task_run.handler({"task_name": "spawn"}, okctx)
                assert "成功" in spawned, spawned
                m = re.search(r"stdout:\n(\d+)", spawned)
                assert m, spawned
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
                assert not alive, "Job Object should kill child left after normal exit"
                print("  Job Object: 正常退出后残留 DETACHED 子进程被清理 OK")

            print("== 5. 沙箱能力真实声明；未实现隔离声明 fail-closed ==")
            iso = runner.sandbox_status()
            assert iso["tier"] == 0 and iso["network_enforced"] is False, iso
            assert iso["tier1_available"] is False and iso["tier2_available"] is False, iso
            assert "workspace_acl" in iso["not_enforced"] and "network_isolation" in iso["not_enforced"]
            if sys.platform.startswith("win"):
                assert "job_object_kill_on_close" in iso["enforced"], iso
            info = runner.describe_tasks()
            assert info["isolation"] == iso and info["policies"]["echo_ok"]["risk"] == "read_only"

            policy_cfg = dict(original_cfg)
            policy_tasks = dict(original_cfg["tasks"])
            policy_tasks.update({
                "tier1_echo": {"argv": code("print('must-not-run')"), "sandbox_tier": 1},
                "tier2_echo": {"argv": code("print('must-not-run')"), "sandbox_tier": 2},
                "allow_net_echo": {
                    "argv": code("print('must-not-run')"), "network": "explicit_allowlist",
                },
                "scoped_echo": {
                    "argv": code("print('must-not-run')"), "write_scope": ["src"],
                },
                "bad_risk_echo": {
                    "argv": code("print('must-not-run')"), "risk": "unspecified",
                },
                "destructive_echo": {
                    "argv": code("print('destructive-ok')"), "risk": "destructive",
                },
                "declared_none_echo": {
                    "argv": code("print('declared-ok')"), "risk": "read_only",
                    "sandbox_tier": 0, "network": "none",
                },
            })
            policy_cfg["tasks"] = policy_tasks
            policy_path = root / "local_tasks_policy.json"
            policy_path.write_text(json.dumps(policy_cfg, ensure_ascii=False), encoding="utf-8")
            config.LOCAL_TASK_CONFIG = str(policy_path)
            for name, expected in (
                ("tier1_echo", "sandbox_tier_unavailable"),
                ("tier2_echo", "sandbox_tier_unavailable"),
                ("allow_net_echo", "network_allowlist_unavailable"),
                ("scoped_echo", "task_scope_unavailable"),
                ("bad_risk_echo", "invalid_task_policy:risk"),
                ("destructive_echo", "destructive_not_authorized"),
            ):
                out = tool.local_task_run.handler({"task_name": name}, okctx)
                assert expected in out and "must-not-run" not in out, (name, out)
            filtered = runner.describe_tasks()
            assert "tier1_echo" not in filtered["tasks"], filtered["tasks"]
            assert "destructive_echo" not in filtered["tasks"], filtered["tasks"]
            assert "declared_none_echo" in filtered["tasks"], filtered["tasks"]
            out = tool.local_task_run.handler({"task_name": "declared_none_echo"}, okctx)
            assert "成功" in out and "declared-ok" in out, out
            assert filtered["isolation"]["network_enforced"] is False
            policy_cfg["allow_destructive"] = True
            policy_path.write_text(json.dumps(policy_cfg, ensure_ascii=False), encoding="utf-8")
            assert "destructive_echo" in runner.describe_tasks()["tasks"]
            out = tool.local_task_run.handler({"task_name": "destructive_echo"}, okctx)
            assert "成功" in out and "destructive-ok" in out, out
            prints = [str(r.get("stdout") or "") for r in store.local_tasks_store.list_runs(limit=100)]
            assert not any("must-not-run" in text for text in prints), "未实现隔离声明的任务不应被启动"
            print("  Tier 1/2、网络白名单、scope、未授权 destructive 均先拒绝；Tier 0 状态如实报告 OK")
    finally:
        config.LOCAL_TASKS_ENABLED = old["LOCAL_TASKS_ENABLED"]
        config.LOCAL_TASK_CONFIG = old["LOCAL_TASK_CONFIG"]
        config.HOST_API_TOKEN = old["HOST_API_TOKEN"]
        with store._LOCK, store._CONN:
            store._CONN.execute("DELETE FROM local_task_runs WHERE turn_id LIKE 'selftest-local-tasks:%'")
    print("\n自检通过。")


if __name__ == "__main__":
    main()
