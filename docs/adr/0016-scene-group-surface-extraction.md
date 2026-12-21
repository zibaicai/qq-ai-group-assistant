# ADR-0016：群场景专属工具与注入块外置

- 状态：Accepted
- 日期：2026-12-21
- 相关：[ADR-0006](0006-assistant-capability-scene-boundary.md)、[ADR-0015](0015-extract-group-scene-adapter.md)

## 背景

群事件流程已经抽到 `scene_group.py`，但 `group_info / member_info / set_address /
set_bot_alias` 仍在通用 `tooling/tools`，群背景/群情/成员卡/群梗/群社交/主人档案/
核心记忆等群专属块仍在 `blocks.py`。它们读取的场景信息不属于通用能力。

## 决策

1. 新增 `scene_group_tools.py`，接收四个群专用工具，导出 `GROUP_SPECS`；
   由 `tooling.app.build()` 在通用 `SPECS` 之后单独注册。
   删除 `tooling/tools/group.py`；`tooling/tools/memory.py` 只留跨场景工具。
2. 新增 `scene_group_blocks.py`，接收群专属核心块：
   `group_profile / core / group_meta / owner / group_facts / member_card / lexicon / social`
   及它们与原 feature 开关有关的成员卡/梗/社交开关；`blocks.py` 只保留通用块，
   `register_defaults()` 调用 `scene_group_blocks.register()`。
3. 原有块顺序与场景声明保持不变；通用块/场景块按 order 排序仍会得到同一列表。
   相关测试 import 路径同步更新。

## 不包含

- 记忆表所有权的存储迁移（B3）仍未做；
- `blocks.py` 的 `_address_rules` 里仍包含群场景称呼规则文本（它同时用于私聊，
  暂不拆）；
- feature 模块里的群功能（stickers/episodic）本来就在 `features/`，按 feature
  开关组织，本次不搬到 scene 目录。
