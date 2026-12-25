# ADR-0048：受限本机任务执行器 v1（ADR-0047 的安全落地）

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0047（本机任务执行能力，已批准）、ADR-0040（host-cli）、ADR-0044（学习成长 v2）

## 背景

ADR-0047 批准了本机任务执行能力的方向，但没有选定执行/授权细节。技能层需要客观任务结果
（退出码、测试结果、工具回执），因此先落一个最小但边界明确的任务器；不把它放进学习
模块，不允许模型任意执行命令或任意读写文件。

## 决策

1. **仅主人 local 场景**：工具 `local_task_run` 只有 `ctx.is_owner=True` 且
   `ctx.scene_type='local'` 才可执行；QQ 群、QQ 私聊（即使 owner）、非 owner 全部拒绝。
   host_service 的 `/host/v1/chat` 才产生 local scene_type；QQ 适配器不会得到该权限。
2. **默认关闭、主人手工配置**：
   - `LOCAL_TASKS_ENABLED=0`（默认）；`LOCAL_TASK_CONFIG=data/local_tasks.json`
   - 配置文件必须 `enabled=true`、有 `workspace_root` 和 `tasks`；缺文件/缺开关均拒绝。
   - 任务模板由主人写，模型只能按 `task_name` 选择，不能传 `argv`、命令字符串或任意参数。
3. **固定任务模板（无 shell）**：
   - 每个任务 `argv` 必须是非空字符串数组，使用 `subprocess.Popen(..., shell=False)`；
     不支持管道、重定向、命令替换或任意 shell；
   - `cwd` 必须是 `workspace_root` 内相对路径（解析后 `relative_to` 检查，越界拒绝）；
   - `program` 必须能解析为可执行文件/在安全 PATH 中找到；默认无参数拼接。
4. **资源与输出限制**：`max_timeout_sec`（默认 30，最大 120）和任务 `timeout_sec`；
   超时会杀死进程树；`max_output_chars` 默认 8000（上限 50000）截断 stdout/stderr；
   单进程内任务串行执行，并发调用返回 busy。
5. **环境脱敏**：子进程只继承系统运行必需的白名单环境变量（SystemRoot/ComSpec/PATH/
   Profile/Temp 等），另外固定 `PYTHONIOENCODING=utf-8`；不继承 `DEEPSEEK_API_KEY`、
   `HOST_API_TOKEN`、搜索 key 等秘密。
6. **审计**：每次执行（含成功/失败/超时/被拒绝）写入 `local_task_runs`：
   task_name、argv、cwd、exit_code、timed_out、duration_ms、stdout/stderr 摘要、
   status、turn_id、actor_id、created；只读查看 `GET /host/v1/local-tasks/runs`。
7. **结果的使用**：本工具只提供客观任务结果，不自动改自我、不自动授予工具权限；
   学习/技能层以后只能把结果当反馈证据，不能绕过本 ADR 的授权边界。

## 限制 / 不做

- 不是 OS 级沙箱：模板程序以 host_service 同一 OS 用户运行，可访问该用户本来就能
  访问的文件/网络；主人应只配置可信的离线任务模板，不配置任意 shell/危险命令。
- v1 不开放模型自由传 argv，也不支持联网限制、容器隔离、命令白名单外临时授权；
  这些需要后续独立 ADR。
- 不把任务器的存在等同于 validated 技能；技能层还需实现成功/失败反馈与验证规则。
- 默认配置路径不存在时能力关闭；不会因为 ADR 批准而自动给 QQ 群/私聊开放执行。

## 后果

- 主人可以通过写 `local_tasks.json` 预授权固定任务（如测试/编译/只读检查），
  模型在 local 只选择任务名；得到的 exit code/stdout/stderr 可作为客观反馈。
- 安全由能力开关、local-only、模板固定、无 shell、工作区路径检查、环境脱敏、
  超时/输出限制、串行锁和审计共同保证；没有 OS 沙箱这一事实必须明确告知主人。
