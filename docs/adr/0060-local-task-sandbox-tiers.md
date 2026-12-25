# ADR-0060：本机任务沙箱分级（设计稿，待实施）

- 状态：Accepted（Windows Job Object 已实施；其余 Tier 1/2 待实施）
- 日期：2026-12-25
- 相关：ADR-0048、ADR-0058

## 目标

在固定模板/无 shell/环境白名单/超时/审计的基础上，逐步增加进程与文件系统隔离。
第一版仅覆盖 Windows 本机；云端 `LOCAL_TASKS_ENABLED=False`，Linux 另行设计。

## 分级

- **Tier 0**（当前）：主人本地场景、固定模板、`cwd` 在 workspace、受限 env、
  串行/超时/输出截断/审计。不是 OS 沙箱。
- **Tier 1**（下一步重点）：Windows Job Object（KILL_ON_JOB_CLOSE，正常退出与超时
  都绑定）；任务使用专用低权限 Windows 用户；workspace 仅授予该用户必要 ACL；
  不授予主目录/仓库/系统目录权限。`network=none` 在 Tier 1 只是**声明**，由普通
  Windows 作业对象/低权限用户无法强制网络阻断；除非另行配置防火墙/WFP/更高级沙箱，
  不得声称已强制不联网。
- **Tier 2**：AppContainer / Windows Sandbox / WSL 容器等真正 OS 隔离，需要独立
  部署约束、逃逸测试和资源/网络限制；仅在需要运行非完全可信代码时启用。

## 任务模板规则

模板增加元数据：`description`、`risk`（read_only/workspace_write/destructive）、
`sandbox_tier`、`network`（none/explicit_allowlist）、`read_scope`/`write_scope`。
默认只读、无网络声明；destructive/网络审批需主人显式配置，模型只能建议不得改
模板；任务脚本由主人维护。路径拒绝规则（ADR-0058）先于后续分级。

## 当前立即项

- **已实施 Windows Job Object（KILL_ON_JOB_CLOSE）**：每次本机任务启动后立即 attach，任务结束
  （正常退出或超时）关闭最后一个 job handle，覆盖**父进程正常退出后残留的后台子进程**；
  `selftest_local_tasks` 用 DETACHED 子进程验证正常退出后已被清理。
- 低权限用户/ACL 和网络强制限制在后续实现；Windows Job Object 与 Linux 方案不得
  混写为同一已强制能力；
- 云端保持关闭，如需云端必须单独 ADR 定义 Linux 用户/cgroup/namespace/网络策略。
