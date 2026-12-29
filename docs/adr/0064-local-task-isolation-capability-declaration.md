# ADR-0064：本机任务隔离能力的真实边界与模板安全元数据

- 状态：Accepted
- 日期：2026-12-29
- 相关：ADR-0048、ADR-0058、ADR-0060

## 背景

ADR-0060 已把本机任务分为 Tier 0/1/2：当前只落地了固定模板、环境白名单、路径检查
和 Windows Job Object；没有独立低权限用户、workspace ACL 或强制网络隔离。继续把
Tier 0 描述成“隔离”会误导主人把任意脚本放进 workspace；模板虽然已有固定 argv，
却没有把风险、所需沙箱级别和 scope 声明变成可拒绝的前置条件。

本机当前不能验证 Tier 1/2：没有可用的提权低权限账号配置，Windows Sandbox 未安装，
WSL 也不能创建网络命名空间且可见宿主盘。不能因为“能启动进程”就宣称已获得 OS 隔离。

## 决策

1. 本机任务仍如实声明为 **Tier 0**。`runner.sandbox_status()` 返回实际强制项
   （Windows：`job_object_kill_on_close`；其他平台：超时 time-group 清理）和明确
   的未强制项（`dedicated_low_privilege_user`、`workspace_acl`、`network_isolation`、
   `filesystem_sandbox`），`network_enforced=False`、`tier1_available=False`、
   `tier2_available=False`。这些字段进入任务目录，不把“声明”写成“强制”。
2. 模板增加并可校验 `risk`（默认 `read_only`）、`sandbox_tier`（默认 `0`）、
   `network`（默认 `none`）。`network=none` 只是主人意图声明，**不表示当前已断网**。
   `read_scope`/`write_scope` 字段暂不开放，非空会拒绝而不是假装限制生效。
3. 启动进程前 fail-closed：请求 Tier 1/2 → `sandbox_tier_unavailable`；
   `network=explicit_allowlist` → `network_allowlist_unavailable`；非空
   read/write scope → `task_scope_unavailable`；`risk=destructive` 仅当配置顶层
   `allow_destructive: true` 才允许；非法元数据 → `invalid_task_policy:*`。
   被拒绝的模板从任务目录隐藏并写审计，不启动进程。
4. Tier 1/2 保持“待条件”：必须先有主人明确配置的低权限账号与 workspace ACL，
   或可验证的 AppContainer/Windows Sandbox/WSL 真隔离能力，并有对应逃逸/网络测试；
   未满足前不默认开启、不以此 ADR 声称完成。

## 备选方案

- **继续接受 `sandbox_tier=1/2` 与 `network=none` 但静默按 Tier 0 运行**：会让主人
  以为限制已生效；否决。
- **现在硬实现 AppContainer/WSL**：当前主机缺少可验证条件，半成品隔离比明确边界更危险；
  先 fail-closed 并记录前置条件，等专用主机/提权窗口再做。
- **把任意任务都当 destructive 一律拒绝**：会破坏现有可信只读/写工作区模板；
  用默认只读 + 显式授权替代。

## 后果

- 现有 Tier 0 行为不变；合法模板多一层显式边界，未实现的隔离请求不会悄悄降级。
- 主人与模型都看到“Tier 0、不强制断网/文件 ACL”；任务目录只列出可通过策略校验的模板。
- 继续推进 Tier 1/2 时需要新的环境准备与验证，不改变本条对当前能力的真实声明。
