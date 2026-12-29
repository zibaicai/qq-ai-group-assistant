# ADR-0065：专用主机自主模式的安全前置与进程清理硬化

- 状态：Accepted
- 日期：2026-12-29
- 相关：ADR-0061、ADR-0058

## 背景

ADR-0061 已落地 owner-only 的 `host_exec`/文件工具，但 v1 有三个实际缺口：
`HOST_API_TOKEN` 为空时 host_ops 仍可经 `/host/v1/chat` 的无鉴权本机入口触发；
`host_exec` 的 `communicate()` 会先把全部输出读进内存再截断，且 Windows 仅在超时
时 `taskkill`，正常退出留下的 DETACHED 子进程会存活；`host_write_file` 的备份
文件名只到秒，连续覆盖可能不备份。专用主机部署与快照策略仍未具备，不应把代码
硬化说成已完成独立主机上线。

## 决策

1. `host_ops` 的所有工具在原有 enabled/owner/scene 门槛之后，再要求
   `HOST_API_TOKEN` 非空；否则明确拒绝且不启动进程。host_service 启动时同样打印
   缺失 token 的警告。`HOST_AUTONOMY_ENABLED` 默认仍为 0，不因代码硬化而自动开启。
2. `host_exec` 的 stdout/stderr 改为有界 drain 线程（字节上限约为
   `HOST_AUTONOMY_MAX_OUTPUT*4`，显示字符仍截断）并记录“输出已截断”；Windows
   子进程启动后立即绑定 Job Object（KILL_ON_JOB_CLOSE），正常退出与超时都关闭
   job 清理后代；非 Windows 保留 start_new_session + 超时 killpg。保留
   `HOST_AUTONOMY_MAX_TIMEOUT` 上限与既有审计。
3. `host_write_file` 的备份文件名加入纳秒时间戳，每次覆盖独立备份，不互相覆盖。
4. 新增[专用主机自主模式设计](../design/专用主机自主模式-v1.md)作为工具、开关、
   使用前置、快照/恢复流程和验收的单一说明入口；本文不重复 API/测试细节。
5. 真实独立主机上线、SSH/sudo/OS 账号配置、可重装/快照恢复演练仍为独立条件项，须
   主人提供主机与备份策略后另行验证；代码硬化不代替部署验证。

## 备选方案

- **保持 v1 仅靠约定、不强制 token**：无鉴权本机入口与自主执行叠加是实际风险；
  否决。
- **让 host_exec 继承 local_tasks 的 workspace/固定模板限制**：与 ADR-0061 的
  专用主机自主目标冲突；共享主机保守模式仍用 local_task_run。
- **用无界 communicate 后截断**：大输出会先消耗宿主内存，超时也可能被阻塞；否决。

## 后果

- 未实现隔离/未配 token 的自主模式拒绝执行，不会因启用开关而扩大攻击面。
- 正常退出后的残留子进程被清理，单次执行输出有界；多出的审计/内存开销可接受。
- 专用主机部署仍需前置条件与见证；当前本地/云端 `.env` 不开启该开关。
