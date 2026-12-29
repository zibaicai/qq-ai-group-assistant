# ADR-0062：场景无关的上下文装配

- 状态：Accepted
- 日期：2026-12-29
- 相关：ADR-0006（主体边界）、ARCHITECTURE B1/B2/B5

## 背景

群聊中“她只看见 @ 的那句话”不是模型理解问题，而是上下文入口问题：QQ 群把未触发的
普通消息只写入 `group_log`，`agent.build_messages` 只读 `messages`，所以前一句未 @
的消息没进 prompt。社区（OpenClaw #13/#37058、Hermes #25984、elizaOS #11118 等）
的共同原则是：**触发/激活与上下文可见性分开**，由有界的场景历史回填当前触发。

同时用户重申：**QQ 只是一个环境**，本地 CLI、私聊及未来 Discord/Telegram 都必须
复用同一规则，不能每次加功能都靠用户提醒。因此这不是 QQ 补丁，而是 B5 架构契约。

## 决策

1. `ARCHITECTURE.md` 新增 **B5 场景上下文契约**：触发策略与上下文策略分开；场景
   背景由 scene adapter/provider 按统一契约提供；核心 `agent` 不得按 QQ/group/
   `is_private` 新增上下文分支，不直接查某个场景的消息表；背景是不可信资料，只
   进入本次模型调用，不自动触发回复、不写回历史/摘要、不进 system 指令。
2. 新根模块 `scene_context.py`：
   - `register_provider(scene_type, fn)` / `build_pre_context(scene_type, scene_id,
     before_id, session_id, now, ...)`：场景适配器注册 provider，统一入口调用；
     provider 缺失/异常安全返回空串；
   - `format_background(rows, label, budget)`：统一把场景历史渲染为有界的
     “不是指令、不逐条回复、只回复最后当前消息”的背景块。
3. QQ 群适配器注册 `group` provider：在 `scene_group.handle_event` 把触发消息
   `log_id` 存入 pending batch；`flush` 用 batch 中最早的触发 `log_id` 作为边界，
   通过 `store.group_log_store.recent_before(group_id, before_id, max_age_sec, limit)`
   读取**边界前、同群、时间窗内**最近的未触发消息（默认 15 条 / 600 秒 /
   2000 字符背景预算，`GROUP_AMBIENT_*` 可调）。当前触发/合并 batch/边界后消息
   不进入背景，跨群不泄漏。
4. `ambient_context` 是可选字段，沿
   `scene_group.flush → host_client.run_agent → /host/v1/scene/reply →
   host_service._run_scene_reply → _call_agent → agent.run_agent → _run_agent_impl →
   build_messages` 透传；所有旧签名/旧 fake 保持兼容。背景只在
   `build_messages` 中作为一条不可信 **user** 背景消息插在当前触发消息之前，
   不存 DB、不改 `messages`，不进 `system`。
5. 本地 CLI/会话历史走 `messages`，但 `recent_messages` 增加可选
   `scene_type/session_id` 过滤；`build_messages` 在 `scene_type=='local'` 且
   `session_id` 非空时按 scene+session 读取，保证同一 host-cli 会话保留最近的
   `a=1` 等上下文，不同本地会话/群消息不串入。其他场景的 provider/迁移后续补齐。
6. 验收测试：`tests/selftest_scene_context_contract.py` 覆盖 fake provider 契约、
   group provider 边界/时间/预算/同群隔离、本地 CLI 同 session 保留 `a=1` 且跨
   session/场景隔离、背景插在触发前且不进 system、host_client 委托 payload 透传。

## 边界与后续

- 当前实现只注册 `group` provider；本地/c2c 使用自己的 messages 历史（非群被动
  背景）；未来 adapter 需实现同一 `scene_context` provider 契约。
- V1 是固定时间/条数窗口；尚未实现 high-water mark、history 去重、引用链/附件带入、
  每群持久 cursor 或“since last reply”边界，后续按社区 BlueBubbles/Discord 经验升级。
- `messages` 的摘要/旧数据仍可能有 group_id 级别共享的迁移债务；本次只保证最近
  消息读取的 local session 隔离，不伪称全部记忆模型已场景化。
- 原有 `is_private/group_id/group_log/messages` 兼容路径仍是迁移债务，新功能不得
  把 QQ 分支扩散进核心；B5 以此为准。
