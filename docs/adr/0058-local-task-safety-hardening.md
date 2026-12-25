# ADR-0058：本机任务安全前置修补

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0048、ADR-0054、评审：本机任务与好奇研究

## 背景

评审指出三项现有缺口：workspace 可指向助手仓库/数据目录；任务 stdout/stderr 会被
后台技能轨迹提炼读取；通用 host 鉴权在 `HOST_API_TOKEN` 为空时默认放行，而
`LOCAL_TASKS_ENABLED` 没有强制依赖 token。先修这三项，再推进研究/沙箱 ADR。

## 决策

1. **工作区拒绝规则**（`runner._load`）：workdir 解析后必须真实存在且是目录；拒绝
   `workspace` 落在助手 BASE_DIR 内、BASE_DIR 落在 workspace 内、`DATA_DIR` 与
   workspace 互相包含、workspace 是用户主目录或其父目录、或磁盘根目录。错误码：
   `workspace_sensitive_path` / `workspace_too_broad`。路径拒绝是纵深防御，不是
   OS 沙箱。
2. 演示工作区从 `data/local_workspace` 迁到仓库外的独立目录
   `D:\Program\Agent\qq-assistant-local-workspace`，config 的 `workspace_root`
   改为该绝对路径；原有两个固定任务（list/test）继续可用。`data` 下的旧目录不再
   作为 workspace。
3. **task 输出不进入后台学习**：技能轨迹再提炼只读取任务名、outcome、status、
   exit_code、duration_ms；不再读取 `stdout_excerpt/stderr_excerpt` 放入 LLM
   提示词。任务输出仍在 `local_task_runs` 审计中，供主人当前对话查看；不在自动
   后台整理材料中。ADR-0054 中“stdout/stderr 摘要参与轨迹提炼”的部分由本 ADR
   覆盖。
4. **启用本机任务必须已有 host token**：`runner._load` 在
   `LOCAL_TASKS_ENABLED=True` 但 `HOST_API_TOKEN` 为空时返回
   `host_token_required`，任务拒绝；工具文案明确提示。已有 host 鉴权本身不改。
5. 测试：`selftest_local_tasks` 增加 token 为空、repo/data/repo 子目录 workspace
   拒绝；`selftest_learning` 在轨迹提炼的 mock LLM payload 中断言敏感 stdout/stderr
   不出现，且仅出现元数据字段。

## 未包含 / 下一步

- 不是 OS 级隔离；任务仍以 host_service 的用户运行。Job Object、低权限用户、
  网络强制限制在 ADR-0060 另行设计。
- 好奇研究首版与 `web_research` 笔记不得凭曝光升级，在 ADR-0059 记录，尚未实现。
- host token 只保护本机 HTTP 入口，不解决同一 OS 用户直接读数据库文件的问题。
