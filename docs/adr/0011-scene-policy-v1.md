# ADR-0011：ScenePolicy v1 与工具场景策略

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0006](0006-assistant-capability-scene-boundary.md)、[ADR-0007](0007-self-core-v1.md)

## 背景

块已经用 `scenes` 声明适用场景，但工具和编排器里仍直接判断 `is_private`：
`remember/recall_memory`、工具 runner 的 scope、agent 的消息装配和工具 schema 选择。
这违反 B1/B2 的方向：场景差异应集中在场景策略，而不是散布在能力实现里。

## 决策

1. 新增 `scenes.py`，定义 `ScenePolicy`（不可变 dataclass）与两个策略：
   - `group`：tool_scopes=("group",)，有群上下文，可写 user/group/core 记忆，
     可查其他成员记忆；
   - `c2c`：tool_scopes=("private",)，无群上下文，只能写 user 记忆，
     不允许查其他成员记忆，并携带私聊场景说明。
   字段包括 key、label、tool_scopes、group_context、memory_scopes、
   allow_other_member_recall、system_note、拒绝提示等。
2. `ToolContext` 增加 `scene: str = ""`；`scenes.for_context(ctx)` 优先用 scene，
   为空时兼容旧调用从 `is_private` 推导。`agent.run_agent` 明确写入 scene。
3. 迁移消费点：
   - `tooling/runner.py` 用 `policy.tool_scopes` 做工具场景权限；
   - `remember` 用 `policy.memory_scopes` 限制范围，拒绝文案来自策略；
   - `recall_memory` 用 `policy.allow_other_member_recall`；
   - `agent.build_messages` 用 `group_context` 决定是否取群级数据、
     用 `scene.key` 填 TurnContext、用 `system_note` 追加私聊说明；
   - `agent.run_agent` 用 `scene.tool_scopes` 选择工具 schema。
4. 保留旧 `is_private` 字段和函数参数作为入口兼容，**新能力不得新增 is_private
   业务分支**；新场景应增加 ScenePolicy 与相应入口，而不是在工具里写场景判断。

## 本决策不包含

- 没有把 main 的事件路由、C2C 准入/owner 检查、群日志写入等抽成独立场景适配器类；
- 群专用工具仍在 `tooling/tools`，群专用核心块仍在 `blocks.py`；
- `group_log` 等存储仍是 group_id 索引；B3 存储所有权迁移仍未做；
- B1–B4 仍是评审级红线，没有新增 lint 自动化。

## 后果

- 能力代码只读声明式策略；场景差异的修改集中在一个模块。
- 工具测试保持兼容（ToolContext 只传 is_private 仍可推导）；新增测试
  `tests/selftest_scenes.py` 验证策略、scene 优先解析、runner scope、记忆范围和
  私聊场景说明。
- 后续可把更多场景专属工具/块和 main 的入口逻辑迁到场景适配器。
