# ADR-0002：集中式 store 与 features.json 开关

- 状态：Accepted
- 日期：2026-12-16
- 相关规则：[ARCHITECTURE.md A6, A12, A13](../../ARCHITECTURE.md)

## 背景

功能增加后，消息、事实、成员、日记、里程碑、图片索引、表情发送记录等都需要
持久化。如果每个功能各开一个数据库或自行建表，备份、迁移、清理和群聊状态
一致性都会变成多套。

## 决策

1. `store/` 保持为唯一的持久化层，功能相关的表也集中在 `store/db.py` 建表/迁移。
2. 功能模块通过 `store` 暴露的函数读写，不自己 `sqlite3.connect`、不写 DDL；
   只有 `store/db.py` 可以连接主库并建表/改表；`backup_cloud.py` 作为备份脚本例外。
3. 功能开关统一放在 `data/features.json`（`feature_flags.py`），支持 `groups` 按群
   覆盖。`STICKER_ENABLED`、`HANDOFF_ENABLED` 等旧 env 值只在 features.json
   缺少对应键时作为默认值，不再是热开关。
4. 新功能默认在 `feature_flags.DEFAULTS` 增加同名键，并在本地/云端
   `data/features.json` 中补齐。

## 后果

- 备份只需打包 `data/agent.db` 和 `data/`；群聊上下文、功能表可保持一致。
- `store/` 会持续变大，但只有一个连接与一套 schema；若未来必须拆库，需要新的 ADR。
- 功能模块不得持有独立 SQLite 连接；A12/A13 会在 lint 中检查。
- 旧开关（`persona / social / member_card / lexicon / proactive`）仍属于遗留区，
  不应作为新功能的范例。
