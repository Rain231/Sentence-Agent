# Sentence Agent 选句引擎现状审计报告

> 阶段：V2.0 第一阶段「现状审计」
> 日期：2026-12-26
> 执行方式：只读检查代码、题库 JSON、真实数据库 schema 与测试脚本；**未修改任何业务代码、未修改数据库**
> 数据隐私：本报告只写字段、数量和统计结论，不粘贴真实用户答案

## 1. 当前架构与调用链

### 1.1 环境与启动

- 项目根目录：`/Users/admin/Documents/_rain/1-Projects/英语口语学习`
- Python：`3.9.6`
- 启动：`cd Sentence_Agent && ./start.sh`，最终执行 `python3 server.py 8000`
- 无第三方运行时依赖；数据库为 SQLite，语音用 macOS `say`/`afconvert`
- Git：当前分支 `main`，最近提交 `eb35079`

### 1.2 选句调用链

```text
前端「今日训练」标签
  -> GET /api/question?mode=sentence
  -> server.py handle_question(mode)
  -> selector.select("sentence")
  -> TopicSelector._select_sentence()
  -> 返回 {mode, question, reference, chapter, tag}
  -> 前端 renderQuestion() 显示 tag/question/hint
```

关键入口：

- `Sentence_Agent/server.py:249` `handle_question()`
- `Sentence_Agent/server.py:535` `/api/question` 路由
- `Sentence_Agent/server.py:131` `selector = TopicSelector(kb, db)`，进程级单例
- `Sentence_Agent/selector.py:23` `select()`
- `Sentence_Agent/selector.py:60` `_select_sentence()`

前端展示：

- `Sentence_Agent/static/app.js:98` `renderQuestion()`
- `tag` 字段直接渲染为训练类型，`question` 渲染为题目，`hint` 渲染为章节或提示

## 2. 题库与数据库字段说明

### 2.1 题库 JSON

| 文件 | 数量 | 核心字段 | 当前质量情况 |
|---|---|---|---|
| `English_Agent/data/sentences.json` | 168 | `id / english / chinese / chapter / grammar_note / source / mastery` | 英文 167 个唯一值、中文 167 个唯一值；1 组英文重复（S090 与 S114，中文相同） |
| `English_Agent/data/difficult.json` | 7 | `id / title / chinese / chapter / issue / suggestion / reason / original / source / mastery` | 没有 `english` 字段；`chinese` 与 `suggestion` 多为语法/辨析说明，不是可翻译的句子任务 |
| `English_Agent/data/grammar.json` | 15 | `id / title / chinese / chapter / detail / example / note / source / mastery` | `example`、`detail` 均无缺失 |
| `English_Agent/data/vocabulary.json` | 88 | 含 `english / chinese / pos / ipa` | 未发现缺失核心字段 |
| `English_Agent/data/phrases.json` | 16 | 含 `english / chinese` | 未发现缺失核心字段 |

### 2.2 数据库 schema（真实库只读检查）

当前表：

`practice_records / error_bank / dialogue_sessions / dialogue_turns / weak_points / listening_records / listening_mistakes`

与选句直接相关的表：

#### `practice_records`

字段：

`id, date, mode, question, reference, user_answer, correct_answer, is_correct, error_types, error_reason, independent, mastery, detail`

当前 47 行，全部为 `mode=sentence`。无显式索引。

#### `error_bank`

字段：

`id, date, question, reference, user_answer, correct_answer, error_types, error_reason, mastery, review_count, mastered, last_reviewed`

当前 29 行，其中 `mastered=0` 28 行、`mastered=1` 1 行。无显式索引。

已确认：

- `database.py` 建表时包含 `mastered INTEGER DEFAULT 0`
- `database.py` 中有 `ALTER TABLE error_bank ADD COLUMN mastered` 的幂等迁移
- `get_error_bank()` 已按 `mastered=0` 过滤
- `mark_reviewed()` 采用软标记：`mastered=1` 并保留历史

### 2.3 学习历史与掌握度现状

- 没有按题号聚合的学习状态表；`practice_records` 是唯一可靠训练历史。
- `sentences.json / difficult.json / grammar.json` 里的 `mastery` 是静态字符串（如“未评估”），不是运行期状态。
- `error_bank` 是错题表，但没有稳定关联到 `sentences.json` 的 `sentence_id` 字段；当前按 `question`/`reference` 文本匹配。

## 3. 当前选句算法真实流程

`sentence` 与 `translation` 当前共用 `_select_sentence()`。`grammar`、`word` 走独立分支。

### 3.1 比例分支

每次选题执行一次 `random.random()`：

| 概率 | 分支 | 行为 |
|---|---|---|
| 70% | 已学/复习 | 先查最近 30 条 `error_bank`；约 50% 概率尝试按 `reference` 匹配 `sentences.json` 的 `english` 字段，命中则返回“复习”；否则随机抽一句返回“已学” |
| 20% | 新组合 | 随机抽一句后调用 `_pack_variant()` 做主语替换；无法替换则回退原句并标记“已学” |
| 10% | 挑战 | 60% 概率从 `difficult.json` 随机抽；否则从主库挑 `len(english) > 40` 的长句 |

### 3.2 主语替换

`_pack_variant()` 只支持以下前缀替换：

`I -> She`、`She -> He`、`My mom -> My dad`、`My cat -> My dog`、`We -> They`

中文只尝试替换固定的“我/她/我的猫/我们”等词；没有对应的中文词时中文保持原句。没有做主谓一致校验，替换失败即回退原句。

### 3.3 防重复现状

- `selector.py:34` 存在 `_avoid_repeat()`。
- 但全项目检索确认它**没有被调用**。
- `_last_question` 仅在 `_avoid_repeat()` 内被使用，因此实际上也没有被维护。
- 没有持久化的“最近出题历史”；服务重启后任何内存态都会丢失。

## 4. 已确认的问题及复现方式

### P1. 连续重复保护未生效

位置：`Sentence_Agent/selector.py:34`

现状：`_avoid_repeat()` 未接入选题流程，README 中“防重复”描述与实现不符。

复现：在固定题库下连续请求 `/api/question?mode=sentence`，同一句可能立即重复。

### P2. 已掌握错题仍可能进入普通“复习”候选

位置：`Sentence_Agent/selector.py:157` `_recent_error_questions()`

现状：该函数直接查 `error_bank` 最近 30 条，**没有 `mastered=0` 条件**；而 `get_error_bank()` 已经过滤。刚标记掌握的错题仍可能被当作普通造句的“复习”来源。

### P3. 没有按题目维度的学习状态

现状：只能从 `practice_records` 逐条推断，缺少 `attempt_count / correct_count / last_attempt_at / consecutive_correct` 等按题号聚合指标；JSON 内的 `mastery` 字段是静态文本。

### P4. 挑战题库不是句子翻译任务

位置：`English_Agent/data/difficult.json`

现状：7 条多为语法/词汇辨析说明，如“want 与 let 后面接动词的区别”，`suggestion` 是解释而非标准英文句子。当前被 `_select_sentence()` 当作 `question + reference` 的造句题返回，存在题型语义错配。

### P5. 题库有重复英文

`Tell us the reason why you are here.` 同时出现在 S090 与 S114，中文也相同。若未来按文本去重，需要决定保留哪一个或改用 ID。

### P6. 空题库缺少安全回退

`_select_sentence()` 在 `sentences` 为空时执行 `random.choice(sents)` 会抛 `IndexError`。`difficult` 为空已有条件判断，但主库为空没有保护。

### P7. `mode` 参数未校验

`handle_question()` 对未知 `mode` 不报错，最终落入 `_select_sentence()`；`/api/question?mode=xxx` 实际返回“今日训练”类型，而不是明确的参数错误。

### P8. 随机性不可控、测试覆盖少

当前没有针对 `selector.py` 的独立单元测试，也没有固定随机种子。现有测试主要覆盖数据库、安全和听力，选题逻辑缺少回归保护。

## 5. 兼容性与数据风险

### 5.1 低风险

- 仅修改 `selector.py` 选句逻辑、不重建题库，不触碰用户历史数据。
- 给 `/api/question` 增加可选字段时，旧前端会忽略未知字段，兼容性风险低。

### 5.2 需要谨慎的风险

- `sentence` 与 `translation` 共用 `_select_sentence()`；如果按 V2.0 改变 `sentence` 行为，必须确认是否也要同步改变 `translation`，否则会破坏现有语义。
- `_recent_error_questions()` 当前用文本匹配 `reference`，且依赖最近 30 条错题；改为按 ID 匹配前需要迁移/映射，避免丢失旧数据关联。
- 任何 schema 变更前必须备份 `study.db`；项目已有 `backups/` 与 `backup.py`。
- 服务进程是 `TopicSelector` 单例；如果引入全局状态，需要注意多线程请求下的状态一致性。

## 6. 建议的最小修改方案

### 第一阶段之后的第二阶段修复建议

1. 用稳定 `sentence_id` 做去重标识，并在 `_select_sentence()` 主流程真正调用去重逻辑。
2. 将去重状态做成「内存最近 N 题 + 读取 `practice_records` 最近记录」的兼容实现，服务重启后从历史记录恢复一部分去重能力。
3. 给 `_recent_error_questions()` 增加 `mastered=0` 过滤，与 `get_error_bank()` 口径一致。
4. 给所有 `random.choice` 加空集合保护，空题时返回可理解的错误或安全回退。
5. 为 `selector.py` 建立独立单元测试，覆盖比例、去重、空库、已掌握错题、迁移句校验和 API 兼容。

### 后续 V2.0 设计建议

- 新建按题号聚合的学习状态，或先从 `practice_records` 派生。
- 将 35/25/20/15/5 训练类型比例集中到配置常量。
- 把“错题复习/巩固/新句型/句型迁移/挑战”五类作为候选集合，再按权重抽取，不继续用多个独立 `if` 分支硬编码。
- 迁移题需要规则验证：主谓一致、代词、否定/疑问结构、中文同步；无法安全变换时回退原句。

## 7. 现有测试与运行方式

| 测试脚本 | 命令 | 覆盖范围 |
|---|---|---|
| `tests/regression_v101.py` | `python3 tests/regression_v101.py` | 登录/CSRF、造句提交、错题、口语、Coach、安全、服务重启 |
| `tests/unit_rules_v101.py` | `python3 tests/unit_rules_v101.py` | 规则判分/纠错 |
| `tests/db_fault_injection_v101.py` | `python3 tests/db_fault_injection_v101.py <临时目录> <结果json>` | 数据库事务与回滚 |
| `tests/unit_listening_v11.py` | `python3 tests/unit_listening_v11.py` | 听力比对/缓存/数据库 |
| `tests/listening_v11_e2e.py` | `python3 tests/listening_v11_e2e.py` | 听力端到端 |
| `tests/security_hardening_v11.py` | `python3 tests/security_hardening_v11.py` | 安全加固 |
| `tests/browser_check_v101.py` 等 | `python3 tests/browser_check_v101.py` | 真实浏览器会话/CSRF 冒烟 |

本阶段未修改代码，因此未重跑全量测试；当前未发现因审计动作产生的数据变化。

## 8. 阶段结论

当前选句引擎是“本地题库随机抽题器”：随机比例明确，但防重复未生效、已掌握错题过滤口径不一致、缺少按题号的学习状态，挑战题库与句子任务存在语义错配。

下一步建议按文档第二阶段进入“修复现有选句缺陷”，在保持 API 和题库兼容的前提下最小修改。是否进入第二阶段，请确认。
