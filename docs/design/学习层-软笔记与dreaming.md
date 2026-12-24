# 学习层第一阶段：软笔记与后台 dreaming

> 已实施：ADR-0043。只做软经验，不改核心自我/硬规则。

## 数据流

```text
近期 group_log + 日记/里程碑/教训/纠错 + 已有软笔记
        ↓  tick（后台线程，低频；每群 12h 间隔）
LLM 整理（llm.chat_text，二级预算）→ 最多 3 条结构化候选
        ↓ evidence 非空 / 文本长度 / 去重 / confidence 门槛
learning_notes: active（≥0.55） / candidate（<0.55）；30 天过期
        ↓  当前消息词面命中 active 笔记（最多2条）
【我过去学到的软经验】注入块（非命令，相关才参考，可忽略）
```

## 表

- `learning_notes`：软学习笔记（kind: observation/hypothesis/procedure/interest；
  status: candidate/active/retired/rejected；scope: group/user/global；带 evidence、
  confidence、times_seen/times_used、expires_at）。
- `learning_runs`：每次整理运行的 window/trigger/status/notes_created/notes_updated/summary/error。

## 触发与限制

- auto：main 健康循环 `tick` → `maybe_dream_async()`；每 60 秒最多检查一次；每个群默认
  12 小时最多整理一次；每次最多 1 个群、最多 3 条笔记；24 小时窗口内至少 5 条消息。
- manual：主人私聊工具 `learning_dream_now`（可指定 group_id）。
- 输入材料：最近 80 条 group_log、2 篇日记、5 条教训、窗口内纠错、已有笔记 12 条。
- 只写 `learning_notes`/`learning_runs`；不改 `self_profile`、`learned_rules`、
  `style_samples`、`core_memory`、自我提案。
- 召回是词面匹配（中文 bigram / 英文词），不是 embedding；只注入 active 的
  observation/hypothesis/procedure，最多 2 条；不注入 candidate/interest。
- 过期/退化：`expires_at` 到点自动 retired；主人可 `learning_forget` 置 rejected。

## 主人工具（仅主人私聊）

| 工具 | 作用 |
|---|---|
| `learning_notes` | 按 status/kind 查看软笔记 |
| `learning_accept` | candidate → active |
| `learning_forget` | → rejected，之后不再召回，记录保留 |
| `learning_dream_now` | 立即整理最近活跃群（可传 group_id） |

## 验证

`tests/selftest_learning.py`；slot 顺序测试已把 `learning_notes` 放在 `recalled_history`
之后、`user_facts` 之前（order 33）。总自检 59 个。
