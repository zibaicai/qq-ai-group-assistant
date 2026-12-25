# ADR-0059：受控好奇研究 v1（设计稿，待实施）

- 状态：Accepted（v1 实施中）
- 日期：2026-12-25
- 相关：ADR-0044、ADR-0053、ADR-0058

## 目标与边界

第一版采用**主人逐张票据批准**。这是起步限制：好奇队列只提出研究题目，主人批准
后才允许一次性、只读、有预算的搜索/抓取；结果只写 candidate 笔记，不自动对外
动作。它不改变“监护不是审批队列”的产品方向，等稳定后再评审放宽条件。

## 规则

1. 题目只能来自 `kind=interest`、`status=candidate`；生成 ticket：note_id、问题、
   预计查询方向、预算、过期时间、状态（issued/approved/running/done/cancelled/
   rejected/expired）。第一版必须主人 `research_approve(ticket_id)`，不能自动开票。
2. 只复用已有 `tooling/tools/web.py` 的 `web_search` / `fetch_url`，不新增搜索能力、
   不绕过现有内网/环回/保留地址拦截；抓取路径须对每一跳重定向再次执行
   `_is_private_host` 校验（或改走已校验的入口），不能只校验初始 URL。
3. 每个 ticket 默认最多 3 次搜索查询、3 个页面抓取、单页 20KB/总文本 60KB、
   总时长 120s、总结 max_tokens 1500；同时全局只允许一个研究运行；默认每天最多
   `LEARNING_RESEARCH_MAX_PER_DAY=1` 张批准票据。研究期间的所有 `llm.chat_text`
   调用计入 **现有学习每日总调用预算**（不是另开额度），并写 `learning_runs`
   trigger=`research`。
4. 总结网页的模型调用必须是纯 `llm.chat_text` 文本调用：**不传 tools schema、没有
   agent tool loop**；网页内容按不可信数据处理，不能因页面中的指令调用工具。
5. 研究来源笔记标记 `writer_type='web_research'`（或等价 source 标签）。它只能
   落为 candidate；`refresh_trials` 不得让 web_research 笔记凭曝光或普通反馈
   `active`，必须主人 `learning_accept` 或另有独立亲身证据/任务证据后由主人决定。
   不得把研究结论自动用于自我、规则、技能。
6. 研究运行写独立 `learning_research_runs`（ticket/query/url/bytes/tokens/耗时/
   错误/取消）；所有查询/抓取失败或不确定记录，不自动重试；主人可随时取消整个
   功能（kill switch）。
7. 输出的 candidate 必须带来源 URL、抓取时间、引用片段和事实/推测标记；不自动
   注入对话、不推送消息、不执行 local_task。

## 放宽条件（写进评审记录，不在 v1 自动生效）

- 连续至少 4 张票据成功、无隐私/安全/越界事件，且来源审计完整；
- 才可重新评审是否允许每周有限自动开票；仍受每日学习总预算和所有上述限制约束。

## 当前状态

已实现最小票据/运行器：`learning_research_tickets` / `learning_research_runs`、
主人 request/approve/cancel/tickets 工具、host 学习 tick 执行、纯文本 LLM 总结、
`writer_type='web_research'` candidate 与曝光升级排除。默认 `LEARNING_RESEARCH_ENABLED=0`，
按主人配置开启；搜索复用 `feature_api` 桥接的现有 `search.research`/`web.fetch_url`，
抓取 opener 增加重定向主机复检。v1 每个票据实际先执行 1 条搜索查询（上限配置为 3）。
