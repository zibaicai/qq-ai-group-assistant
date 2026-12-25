# ADR-0057：统一群消息与通用附件模型

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0044（学习成长）、ADR-0053（好奇调度）、图片记忆

## 背景

群聊主记录 `group_log` 只存文本占位（如 `[图片×9]`），图片元数据放在
`image_index`；两者分开且写入非原子，图片写入还曾硬截 `images[:6]`。一次 9 图消息
实际只写入 6 条图片记录，模型只看到最近 5 条图片，最终显示"看不到"。此外视频、
文件、语音、转发等非文本段没有通用存储。

## 决策

1. `group_log` 继续作为**群消息主记录**，增加：
   - `platform`, `platform_message_id`；
   - `parts_expected`（原始事件附件段数量）、`parts_stored`（实际写入的附件行数）；
   - `ingest_status`：complete / partial / pending。
   文本、发送者、时间、`reply_to` 仍在消息主记录；占位文本仅是显示文本。
2. 新增 `message_assets` 作为**通用附件表**：
   - `message_id` 指向 group_log.id，`ordinal` 表示同一消息内的顺序，
     `UNIQUE(message_id, ordinal)`；
   - `asset_type`：image / video / file / record / face / forward 等；
   - `source_url`、可选 `local_path`、`mime`、`bytes`、`sha256`；
   - `status`：available / metadata_only / partial 等；caption/caption_at/viewed_at；
   - `raw_json` 只保留有限安全字段，不存二进制、不把网页/文件内容塞入上下文。
3. `group_log_store.add(..., attachments=...)` 在同一 SQLite 事务内写消息主行和全部
   附件行，按写入数更新 `parts_stored/ingest_status`；不再按图片数量切片丢数据。
   调用方也可显式 `parts_expected` 构造 partial 记录，缺失可见。
4. `image_index_store` 保留所有既有 API（get/recent/search_meta/search_captions/
   set_caption/cleanup/stats 等），但改为 `message_assets` 中 `asset_type='image'`
   的兼容查询层；原 `image_index` 表只作为一次性迁移来源保留，不再运行时写入。
5. 迁移 `message_assets_v1`：
   - 把旧 `image_index` 行按原 `id` 导入 `message_assets`（保留历史图片编号，
     如 #4052 不会重新编号），ordinal 按原消息内 id 顺序；
   - 从旧 `[图片×N]` 占位计算 expected，回填 group_log 的 expected/stored/status；
     历史 16:03 九图消息因此显示 expected=9/stored=6/partial，而不是静默缺失；
   - 迁移只执行一次（schema_migrations 标记），不回写/不复活已清理资源。
6. 传输层 `Event` 新增通用 `attachments` 和 `message_id`（保留 `images` 兼容）。
   OneBot 解析所有非 text/at/reply 段为附件元数据（image/video/file/record/face/
   forward 等），QQ 官方通道按 attachments 的 content_type 构造对应类型；
   `scene_group` 将附件传给 group_log 事务，非图片资源仅保存元数据、不自动下载/转写。
   `group_log_store.cleanup` 删除过期消息时同步删除其 message_assets，避免孤儿。

## 后果 / 限制

- 以后新增非文本类型只需在附件表/解析层扩展，不必再建一套 image_index 风格表；
- 旧 `image_index` 表保留作历史核对；读取统一走兼容层。视频/文件目前只留元数据，
  尚无下载、转码、内容检索工具；
- `group_log` 的 attachments 只保存元数据，不存二进制；`local_path` 是可选引用，
  不代表资源永久存在；
- 未引入新工具权限或外部动作；群聊检索与图片查看仍按群隔离。
