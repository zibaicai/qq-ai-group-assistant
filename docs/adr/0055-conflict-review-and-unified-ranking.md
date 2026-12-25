# ADR-0055：同主题矛盾复审与统一跨来源排序

- 状态：Accepted
- 日期：2026-12-25
- 相关：ADR-0044（学习成长）、ADR-0051（统一召回块）

## 背景

前一轮已把 memory 与 learning 放进同一个 `recalled_history` 块和预算，但两个来源
内部仍各自排序；同一主题的 active/trial 笔记也可能因 dreaming 没输出 `contradicts`
而同时存在。P1 补第二道矛盾审查与可比较的统一分数。

## 决策

### 同主题第二道矛盾复审

1. `learning_conflict_reviews(new_note_id, old_note_id, relation, reason, created)`
   持久化每个同场景、同非空 `topic_key` 的 active/trial 笔记对（只审 observation/
   hypothesis/procedure；已有 review 或 contradicts 链接的对不重复审）。
2. host 学习 tick 调 `conflict_review.maybe_review_conflicts`：
   - 每次最多一个笔记对，24 小时最多 `LEARNING_CONFLICT_REVIEW_MAX_PER_DAY=4`
     次 `llm.chat_text` 调用；记录 `learning_runs(trigger='conflict_review')`；
   - 严格 JSON `relation in supports|contradicts|uncertain`；解析失败/调用失败记
     `uncertain` 且不暂停任何笔记；
   - 只有 `contradicts` 才调用现有 `link_contradictions`（写链接、旧 active/trial
     → dormant 30 天）；`supports`/`uncertain` 仅记录、不改状态，避免误伤；
   - 主人工具 `learning_conflict_reviews` 可查看结果；`learning_resolve_conflict`
     仍可裁决 keep/drop（不删除）。
3. 复审只审同场景、同主题的已经在 active/trial 的笔记；不审 candidate、不跨场景，
   不把相关性/文本相似度当矛盾，不引入新存储/外部工具。

### 统一跨来源排序

4. 在 `memory_activation.recall_block` 只有回忆线索（`has_recall_cue`）且
   `allow_memory=True` 时，memory 命中与 `learning_recall_items` provider 返回的
   学习候选合并为同一列表：
   - memory：`relevance = matched_term_chars / total_term_chars`（无 term 的日期范围
     回退 0.5）× 原有来源权重（chat 1.0、diary 1.2、fact 1.15、lesson 1.25…）；
   - learning：`match_count / term_count` × active 1.0 / trial 0.75 ×
     `(0.95 + 0.05 × confidence)` × 1.05；学习候选仍必须通过可见性、证据可用性、
     时效和 trial/active 约束；
   - 合并后按 `(score, when)` 降序取前 4 条，同一个 `recalled_history` 预算；
     学习行渲染器与独立 block 的稳定文字一致，但混合时顺序由统一分数决定；
   - 只对最终选中的学习笔记写 `learning_injections` pending，发送成功后照旧
     confirm；未选中不记曝光；memory 原文/可分享记忆格式不改。
5. 没有回忆线索或 `allow_memory=False` 时保留原学习 provider 路径（学习块仍可出现，
   不强制要求“上次/记得”）；因此非主人 C2C 不扩大既有记忆来源可见性。
6. 不引入向量/第三套数据库或外部调用；冲突复审的 LLM 调用与排序分数分离，
   排序计算零新增模型调用。

## 后果 / 限制

- 同一 block/预算下有可比较的统一分数，memory 来源权重和 learning 状态/置信度都参与；
- 统一分数仍是启发式线性公式，未用检索点击/反馈学习权重；固定评估与单测覆盖
  “同分时 learning 高于普通 chat、仅选中记录注入”等回归；
- 第二道矛盾审查仍依赖 LLM 判定，只有明确 contradicts 才暂停；成本受限，不会将
  uncertain 当作矛盾；
- 不存在自动对外动作、新工具权限或本机任务沙箱改变。
