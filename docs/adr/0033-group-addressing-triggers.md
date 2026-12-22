# ADR-0033：群聊唤醒分层（@ / 直呼 / 灰区 / 随机主动）

- 状态：Accepted
- 日期：2026-12-22
- 相关：[ADR-0011](0011-scene-policy.md)、[ADR-0016](0016-scene-group-surface-extraction.md)

## 背景

群聊原先只有 `at_me` / `!ai` 走正常对话，名字提及只能进入 `proactive.consider`。
`proactive` 先检查 30 分钟随机主动冷却、再由模型 `[PASS]`，因此“小蓝鱼怎么不见你冒泡了”
这类没有 @ 的直接喊话会被随机主动冷却静默吞掉。用户需要：

- 明确喊名字时正常回应；
- @ 不一定代表认真（也可能只是引用回复、闲聊）；
- 随机主动仍然克制，不能变成刷屏。

## 决策

1. 新增根模块 `addressing.py`（纯规则、无 IO）：
   - `classify(text, at_me, prefixed, names, other_at)` 返回
     `explicit` / `named_direct` / `named_ambiguous` / `none`；
   - `named_direct` 的确定性线索：名字开头后跟标点/称呼语/第二人称、
     句尾称呼 + 疑问/称呼线索、句子带“你/您”等；
   - 同时 `@` 别人（`has_other_at`）或第三人称提到名字 → `named_ambiguous`；
   - `names_for()` 合并 `DIRECT_NAMES`、`BOT_NICKS`、运行时 bot 昵称/QQ；
   - `DIRECT_NAMES` 默认 `小蓝鱼,蓝鱼`，不包含泛化的“助手”。
2. `scene_group.handle_event`：
   - alias 识别之后、`on_message` 之前计算 addressing；
   - OneBot 的 reply 段通过 `get_msg` 核对被引用发送者是否本助手；是则 `reply_to_bot=True`，
     等同明确叫到走正常对话（QQ 官方通道暂未填此字段）；
   - `named_direct` 走**正常对话分支**（进入 pending → `flush` → `agent.run_agent`），
     不再经过 `_maybe_proactive` 的 30 分钟随机主动冷却与 `[PASS]`；
   - 直呼有独立的 `NAME_COOLDOWN_SEC` 单用户短冷却（默认 60 秒），再叠加原有 15 秒
     `USER_COOLDOWN_SEC`；@ / `!ai` 不消耗、不检查直呼冷却；
   - 灰区 `named_ambiguous` / 没有名字的消息仍交给 `_maybe_proactive`，保留原有
     30 分钟/每日/每小时冷却与模型可 PASS；
   - `@` / `!ai` 仍走正常分支，对话 mode 仍由 `persona.classify` 按内容判断：
     **@ 是“叫到了”的置信信号，不是“要认真”的模式开关**。
3. 配置新增（.env 可覆盖）：
   - `DIRECT_NAMES`（默认 小蓝鱼,蓝鱼）；
   - `NAME_COOLDOWN_SEC`（默认 60）。
4. 新增 `tests/selftest_addressing.py`，覆盖规则分类、其他 @ 识别、直呼绕过随机冷却、
   直呼短冷却、灰区进主动候选、显式 @、引用 Bot 消息正常入队。

## 不包含 / 限制

- 仍用规则判定点名，不引入额外 LLM 地址判定；
- 没有一个按群开关“直呼是否启用”的开关（可后续加）；
- 灰区仍复用 `proactive.consider` 的 `named` 路径（如果名字在 `PROACTIVE_NAMES` 中）；
- 引用 Bot 消息识别依赖 OneBot `get_msg`，QQ 官方 transport 尚未补 `reply_to_bot`；
- 不改动私聊、记忆、工具权限或其他场景。
