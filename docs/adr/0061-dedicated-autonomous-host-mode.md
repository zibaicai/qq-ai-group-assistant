# ADR-0061：专用主机自主模式 v1

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0048、ADR-0060、专用主机完全操作权限讨论

## 背景

在共享主机上，工具白名单、固定模板与 workspace 限制是有意义的纵深防御。但在专用
主机上，助手如果需要自己写脚本、自己执行、自己组合新能力，就不应继续被“预授权任务
模板”锁死。具备读写和子进程执行权限后，工具只是系统调用的包装，真正的边界是 OS
账号、主机隔离与主人授权。

## 决策

1. 新增默认关闭的 `host_ops` 功能（`HOST_AUTONOMY_ENABLED=1` 才启用），只在
   **主人私聊或主人本机 local** 场景提供工具；群聊、非主人、网页研究/dreaming/
   curiosity/自动 tick 均不可调用。与共享主机的 `local_task_run` 分离。
2. 主人工具：
   - `host_exec(command, shell=auto|bash|sh|powershell|cmd|python, cwd?, timeout_sec?)`
     执行通用 shell/脚本命令；不要求预授权任务模板。
   - `host_read_file(path, max_chars?)`、`host_write_file(path, content, append?)`
     （自动创建父目录；覆盖旧文件时备份到 `data/host_ops_backups/`）、
     `host_list_dir(path)`。
   - `host_ops_runs()` 查看最近操作审计。
   通用工具意味着模型可以写脚本到 `HOST_AUTONOMY_SCRIPT_DIR`（默认
   `data/agent_tools`）并自己执行、迭代、复用；不再需要每个能力单独注册工具。
3. **权限来自实际 OS 账号**：`host_exec` 以 host_service 的运行用户权限执行，
   不自动提权。Linux 需要 sudo/root 的操作由主人为主机配置权限；Windows 需要
   管理员/UAC 的操作需以相应账号运行服务。工具不会偷偷读取配置去提升权限。
4. 审计写到 `host_op_runs`：tool/action/cwd_or_path/detail/status/exit_code/
   timed_out/duration/stdout/stderr 摘要（均截断）。输出只在主人当前对话可见，
   不进入后台学习材料；`host_write_file` 写入内容也不进学习。
5. 配置：`HOST_AUTONOMY_ENABLED` 默认 0；`HOST_AUTONOMY_MAX_TIMEOUT=300`、
   `HOST_AUTONOMY_MAX_OUTPUT=20000`、`HOST_AUTONOMY_MAX_WRITE_CHARS=1000000`。
   `HOST_AUTONOMY_SCRIPT_DIR` 是约定脚本目录（不强制、不作为沙箱）。
6. 工具返回失败/超时/成功都写审计；超时用 `taskkill /T /F`（Windows）或
   `start_new_session` + `killpg`（POSIX）清理；不是 OS 沙箱。命令的
   stdout/stderr 可能被截断，主人在审计中可看摘要。
7. 共享主机/保守模式继续使用 ADR-0048/0058 的固定模板、workspace 拒绝、token、
   Job Object 等；专用主机如启用本 ADR，不再声称 workspace 限制/固定模板是安全
   边界，真正的边界是主机本身与账号权限。

## 使用前提

- 只在专用且可重装/可快照的主机启用；当前本地/云端共享部署不启用该开关。
- 主人明确授权后把主机 OS 账号配置到所需权限；模型不能自行提权或扩大 OS 权限。
- 群聊/网页内容不属于主人直接指令；不可把它们与 `host_exec` 同上下文自动组合。

## 未包含

- 自动自主循环（dreaming/curiosity/research）调用 host_exec 尚未开放；v1 只主人触发。
- 没有 OS 级沙箱/AppContainer/网络阻断；这些由 ADR-0060 共享主机 Tier 1/2 另做。
- Linux 专用部署的 sudo/cgroup 规则尚未实现；当前工具在目标主机按运行用户权限执行。
