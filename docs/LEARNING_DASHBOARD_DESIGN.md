# English Agent 长期学习数据分析设计（LEARNING_DASHBOARD_DESIGN）

> 文档版本：学习仪表盘设计稿（2026-12-25，2026-12-25 按用户三点调整更新）
> 状态：**仅设计，未开发**（Listening Agent V1.0 已开发并测试；按用户要求 Dashboard 暂不开发，未经再次授权不开始）
> 口径修订（用户 2026-12-25 确认）：第 2 项指标由「已掌握词汇」改为 **「累计答对词汇数」**，同时显示 **知识库词汇总数** 与 **练习覆盖率**，避免把一次答对等同于真正掌握。
> 硬性要求：**所有统计必须来自真实数据，不得虚构**；无数据时显示「暂无数据 / 样本不足」，绝不用示例数字或估算冒充实测。
> 约束：不改现有造句、口语、评分、周报、导出逻辑；不新增付费服务；不公网部署；新增统计只读查询（不写旧表）。

---

## 1. 目标与设计原则

### 1.1 目标

在 `/dashboard` 提供一个「长期学习总览」页面，至少包含以下 7 个指标：

1. 累计学习天数
2. 累计答对词汇数（同时显示知识库词汇总数与练习覆盖率）
3. 造句正确率趋势
4. 常见语法错误
5. 口语练习次数
6. 听力正确率
7. 每周学习时间

### 1.2 原则

| 原则 | 落地方式 |
|---|---|
| 只认真实记录 | 每个数字都能追溯到 SQLite 表与字段（见 §3 口径表）；不写死任何示例数 |
| 口径可解释 | 页面每个卡片带「口径说明」小字或悬停说明；与 `coach_data` / `coach_service` 现有口径对齐，避免同一指标两个版本 |
| 无数据不编造 | 后端区分 `null`（无样本）与 `0`（有样本且值为 0）；前端无样本显示「暂无数据」/「样本不足」 |
| 只读、零副作用 | 仪表盘只做 SELECT（`db.connection()` 读连接），不写库、不改训练逻辑 |
| 轻量、离线、零成本 | 纯 HTML/CSS + 原生 JS + 手写内联 SVG 图表；无 CDN、无第三方图表库、无字体外链 |
| 安全一致 | 页面与 API 都要求登录（未登录 302/401）；CSP 保持 `script-src 'self'`（无内联脚本/事件）；POST 不涉及 |

---

## 2. 数据来源盘点（当前真实状态）

| 数据源 | 表 / 文件 | 现有字段（与统计相关） | 当前真实记录数（2026-12-25） |
|---|---|---|---|
| 造句训练记录 | `practice_records` | `date, mode, question, reference, user_answer, is_correct, error_types(JSON), independent, mastery` | **0** |
| 错题库 | `error_bank` | `date, question, error_types, mastery, review_count` | 0 |
| 口语会话 | `dialogue_sessions` | `date, scene, level, ended, suggestion` | 0 |
| 口语明细 | `dialogue_turns` | `session_id, user_text, correction, not_understood, level` | 0 |
| 口语薄弱点 | `weak_points` | `date, point, source_scene, count` | 0 |
| 听力成绩（已备好） | `listening_records`（Listening V1.0 已实现建表与接口） | `date, question_id, score, is_perfect, missing_count, wrong_count, spelling_count, extra_count, rate, plays` | 真实 `study.db` 尚未启动新版本（仍 5 张表）；首次启动应用自动建表，当前无记录 → 暂无数据 |
| 听力错题（已备好） | `listening_mistakes`（Listening V1.0） | `question_id, ref_text, focus, mistake_types, wrong_words, review_count, mastered…` | 同上，当前无记录 |
| 词汇知识库 | `English_Agent/data/vocabulary.json` | `items[88]`，其中 `mastery` 字段全部为「未评估」（静态原值，非学习结果） | 88 个词（全部未评估） |
| 其它知识库 | `sentences.json` 168、`phrases.json` 16、`grammar.json` 15、`difficult.json` 7 | 仅规模统计 | — |

> 重要：`vocabulary.json` 里的 `mastery` 是导入时附带的静态字段（88 个全部「未评估」），**不能**当作学习结果。仪表盘不使用「已掌握」「掌握率」这类措辞：第 2 项指标只展示 **累计答对词汇数**（真实答题记录去重计数）+ **知识库词汇总数**（88，只读）+ **练习覆盖率**（已练去重词数 ÷ 88），并在页面注明「一次答对 ≠ 真正掌握」。

---

## 3. 指标口径表（核心，逐项定义）

> 通用约定：
> - 「日期」取 `date` 字段前 10 位 `YYYY-MM-DD`（`practice_records.date` / `dialogue_sessions.date` / `listening_records.date` 均为 ISO 时间串）。
> - 所有除法先判分母为 0，为 0 时返回 `null`，前端显示「暂无数据」，不显示 `0%`。
> - 样本不足沿用 `coach_data.MIN_SAMPLE = 3` 的约定：涉及比率/均值的指标样本 < 3 时，可显示原始次数但标注「样本不足，仅供参考」，或直接显示「样本不足」。

### 3.1 累计学习天数

| 项目 | 内容 |
|---|---|
| 定义 | 有真实学习记录的自然日数量（同一天多模块只算 1 天） |
| 数据来源 | `practice_records.date` ∪ `dialogue_sessions.date`（仅 `ended=1` 的会话）∪ `listening_records.date`（Listening V1.0 已实现；表不存在时不参与） |
| 口径 | `COUNT(DISTINCT date(date))` |
| 不计入 | 只创建未结束的口语会话；空记录；未来时间 |
| 空数据展示 | 0 天，并显示引导文案「还没有学习记录」 |
| 当前真实值 | **0 天**（五张表均为 0 条） |
| 辅助信息（可选） | 连续学习天数（streak）：从今天（或昨天）向前连续有记录的天数；断档即重置。同样只来自真实日期，无记录显示 0 |

### 3.2 累计答对词汇数（+ 知识库词汇总数 + 练习覆盖率）

| 项目 | 内容 |
|---|---|
| 定义 | **累计答对词汇数**：在「单词造句」模式（`mode='word'`）中，至少答对过一次的去重单词数（不要求独立；不称「已掌握」，避免把一次答对等同于真正掌握） |
| 数据来源 | `practice_records`：`mode='word' AND is_correct=1`，按 `question` 去重计数 → `correct_words` |
| 配套展示 ① | **知识库词汇总数**：`vocabulary.json` 的 `items` 数量（88，只读参考值）→ `total_words` |
| 配套展示 ② | **练习覆盖率**：单词造句模式下练过的去重单词数 ÷ 知识库词汇总数 × 100%（保留 1 位小数）→ `practiced_words`、`coverage_rate`；分母 88，分子 `COUNT(DISTINCT question) WHERE mode='word'`（答对答错都算练过） |
| 展示 | 主数字 = `累计答对 0 / 88`（答对词数 / 知识库词汇总数）；副文 = `已练 0 词 · 练习覆盖率 —`；再附「易忘词 Top 5」（`mode='word' AND is_correct=0` 按 `question` 聚合）；卡片底部固定说明「累计答对只表示答对过一次，不等于真正掌握」 |
| 样本不足 | `mode='word'` 总记录 < 3 → 对易忘词/比率标注「样本不足（已练 N 次）」，但累计答对词数仍按真实记录展示 |
| 为什么不用 `vocabulary.json` 的 `mastery` | 该字段 88 个全部为静态「未评估」，不是学习结果；写入它需要改原知识库，违反「不覆盖原始知识库」 |
| 空数据展示 | `累计答对 0 / 88 · 练习覆盖率 —`，标注「尚无单词造句记录」 |
| 当前真实值 | **0 / 88，已练 0 词，覆盖率 —**（`practice_records` 为空） |
| 未来扩展 | 若以后有专门的「词汇复习/闪卡」模块，可并列增加「复习通过词汇数」；在此之前不使用「已掌握」措辞 |

### 3.3 造句正确率趋势

| 项目 | 内容 |
|---|---|
| 定义 | 每天「造句/翻译」类练习的正确率：`correct / total × 100%`（保留 1 位小数） |
| 数据来源 | `practice_records` 中 `mode IN ('sentence','translation')`（与 `coach_data._assess_sentence()` 的 `sentence_recs` 口径一致；不含 `word`、`grammar`、`review` 模式） |
| 聚合 | 按 `date(date)` 分组：`total = COUNT(*)`、`correct = SUM(is_correct=1)`、`accuracy = round(correct/total*100, 1)`；按日期升序 |
| 时间范围 | 默认最近 30 天（`date(date) >= date('now','localtime','-29 days')`）；可选 7 / 30 / 90 天切换 |
| 趋势图 | 折线图：横轴日期（只画有记录的日期，不补 0 假点；断档处断开或连线并标注 n=0 无数据），纵轴 0–100%；每个点标注样本数 `n`；点尺寸或标签区分 `n<3`（样本不足，弱化显示） |
| 主数字 | 整体正确率（全部 `sentence/translation` 记录）`round(SUM(is_correct=1)/COUNT(*)*100,1)`；总题数 |
| 空数据 | `total=0` → 显示「暂无造句记录」；不显示 0% 折线 |
| 当前真实值 | 总题数 0，整体正确率 **暂无数据**，趋势 `[]` |

### 3.4 常见语法错误

| 项目 | 内容 |
|---|---|
| 定义 | 造句/单词等练习记录中 `error_types`（JSON 数组，如 `["主谓一致","be 动词"]`）的出现频次 Top 5 及占比 |
| 数据来源 | `practice_records.error_types`（非空且 ≠ `'[]'`），逐条 `json.loads` 解析；解析失败跳过（不崩溃） |
| 口径 | `count[type]` = 该类型在所有记录中出现的总次数；`ratio` = `count[type] / sum(all counts) × 100%`（占全部错误提及次数的比例，保留 1 位小数）；同时给出 `records_with_error`（至少 1 个错误的记录数）作为参考 |
| 展示 | 横向条形图 Top 5（类型名 + 次数 + 占比）；若不足 5 类就展示现有类别；同时展示「错误类型总数」 |
| 辅助数据 | 可选并列 `error_bank` 中 `error_types` 分布用于核对（两者来源相同记录，默认只用 `practice_records` 避免重复计数） |
| 空数据 | 无任何错误记录 → 「暂无语法错误记录」（若全是正确记录也显示「暂无错误记录，继续保持」） |
| 当前真实值 | **[]**（0 条记录）；提示「暂无语法错误记录」 |

### 3.5 口语练习次数

| 项目 | 内容 |
|---|---|
| 定义 | 已完成的口语陪练会话次数（`dialogue_sessions.ended=1`），与 `weekly_report` 的 `dialogue_sessions` 口径一致 |
| 数据来源 | `dialogue_sessions`（`ended=1` 计数）；`dialogue_turns` JOIN 会话统计轮数 |
| 口径 | `sessions = COUNT(*) WHERE ended=1`；`turns = COUNT(*)`（`dialogue_turns` 中 `user_text` 非空的用户发言轮数，与 `_assess_speaking` 的 `user_turns` 一致）；`avg_len` = 用户发言平均词数（`round(avg(len(user_text.split())),1)`）；`not_understood` = `not_understood=1` 的轮数 |
| 不纳入 | 进行中未结束的会话（`ended=0`），但可单独显示小字「进行中 N 次」 |
| 展示 | 主数字 = 已结束会话次数；副行「共 X 轮发言，平均每轮 Y 词，听不懂 Z 次」 |
| 空数据 | 0 次 → 「暂无口语练习记录」 |
| 当前真实值 | **0 次 / 0 轮**；`avg_len` 暂无 |

### 3.6 听力正确率

| 项目 | 内容 |
|---|---|
| 定义 | 听力听写题的平均得分（0–100），来自 Listening Agent V1.0 已实现的 `listening_records.score`（每句得分 = 正确词数 ÷ max(原文词数, 答案词数, 1) × 100，多写会扣分） |
| 数据来源 | `listening_records`（Listening V1.0 已实现建表与写入；真实 `study.db` 在首次启动新版本前仍无此表，后端用 `_table_exists` 优雅降级） |
| 口径 | `sentences = COUNT(*)`；`accuracy = round(AVG(score), 1)`；`perfect_rate = round(SUM(is_perfect=1)/COUNT(*)*100, 1)`；可按 `date(date)` 聚合最近趋势 |
| 样本不足 | `sentences < 3` → 标注「样本不足（已练 N 句）」 |
| 空数据 / 表不存在 | 表不存在（旧库未启动新版本）→ 返回 `{"available": false, "sentences": 0, "accuracy": null}`；表存在但 0 条 → `{"available": true, "sentences": 0, "accuracy": null, "note": "尚未开展听力训练，暂无听写数据。"}`；前端卡片显示「暂无听力记录（尚未开展听力训练）」+ 链接到 `/listening` |
| 当前真实值 | **暂无数据**（真实 `study.db` 尚未启动新版本，`listening_records` 表尚不存在；启动后为空表，仍暂无数据） |

### 3.7 每周学习时间

| 项目 | 内容 |
|---|---|
| 定义 | **估算**学习分钟数。现有系统没有记录每条练习真实耗时的字段，`coach_service.weekly_report()` 已采用固定估算：`造句每题 ≈ 1 分钟 + 口语每轮 ≈ 0.5 分钟`；本仪表盘沿用并明确标注「估算」 |
| 数据来源 | `practice_records`（题数）、`dialogue_turns` JOIN `dialogue_sessions`（已结束会话的轮数）、`listening_records`（听力句数；Listening V1.0 已上线，可计入） |
| 计算公式 | `estimated_minutes = practice_count × 1 + dialogue_turns × 0.5 + listening_sentences × 0.5`（听力已上线，系数 0.5 分钟/句为设计假设，开发前可确认；表不存在时按 0 计） |
| 「每周」口径 | 主卡片：**本自然周（周一 00:00 至今天）**，右上角明确显示日期范围（如「2026-12-21 ~ 2026-12-27」）；副图：近 4 个自然周柱状图（本周 + 前 3 周） |
| 与现有周报的区别（如实说明） | `coach_service.weekly_report()` 用的是「今天往前滚动 7 天」，本仪表盘用「自然周（周一起）」，两者窗口不同但公式一致；页面上写明「估算规则：造句每题约 1 分钟、口语每轮约 0.5 分钟（与学习周报一致）」，避免用户误解为精确计时 |
| 空数据 | 本周无记录 → 显示「0 分钟（本周暂无学习记录）」，并保留近 4 周柱状图（全 0 时显示空态） |
| 当前真实值 | 本周（2026-12-21 ~ 2026-12-27）**0 分钟**；近 4 周（11-30、12-07、12-14、12-21 起始）均 0 分钟 |
| 精确计时的未来选项（不在 V1.1 虚构） | 若需要真实时长：前端在每道题开始/提交时上报 `duration_ms`，新增 `time_spent` 表或字段；在未实现前，一律标注「估算」 |

---

## 4. 后端设计

### 4.1 新模块 `Sentence_Agent/dashboard_service.py`（只读）

```
dashboard_service.overview(days=30) -> dict
  ├─ _study_days()             # 3 表日期并集（listening 表不存在则跳过）
  ├─ _vocabulary()             # 复用 coach_data._assess_vocabulary() 或同 SQL
  ├─ _sentence_trend(days)     # 按日聚合 practice_records
  ├─ _grammar_errors()         # error_types 频率 Top5 + 总数
  ├─ _speaking()               # dialogue_sessions ended=1 + turns 统计
  ├─ _listening()              # listening_records 或 {available:false}
  └─ _weekly_minutes(weeks=4)  # 自然周（周一起）聚合，标注估算规则
```

- 全部使用 `with db.connection() as conn:`（`database.py` 只读 SELECT；连接自动关闭，无写锁风险）。
- 表存在性辅助函数 `_table_exists(conn, name)`（查 `sqlite_master`），用于 `listening_records` 的优雅降级。
- 与现有模块的复用关系：
  - 词汇：`dashboard_service` 独立只读聚合 `correct_words / total_words / practiced_words / coverage_rate / sample_count / sample_insufficient / forget_prone`（`practice_records` 的 `mode='word'` 统计 + 只读 `vocabulary.json` 的 `items` 数量）；**不**复用 `coach_data` 的「已掌握/主动使用」措辞，避免口径混淆。
  - 造句：复用 `coach_data._practice_records_since()` 或独立 SQL（口径与 `_assess_sentence` 的 `sentence/translation` 一致）。
  - 口语：复用 `coach_data._dialogue_sessions_since` / `_dialogue_turns_since` 的过滤条件；周报的 `_report_for_range` 估算公式作为 `estimated_minutes` 依据。
  - 听力：Listening V1.0 已实现 `listening_records`，`coach_data._assess_listening()` 已改为读真实记录（空表返回 `sample_insufficient=true` 与原空库文案）；仪表盘可直接调用它，保持单一实现。

### 4.2 SQL 口径示例（核心查询）

```sql
-- 累计学习天数（listening_records 存在时 UNION 第三段）
SELECT COUNT(DISTINCT d) FROM (
  SELECT date(date) d FROM practice_records
  UNION
  SELECT date(date) d FROM dialogue_sessions WHERE ended=1
  -- UNION SELECT date(date) d FROM listening_records
);

-- 造句正确率按日趋势（days=30）
SELECT date(date) d, COUNT(*) total, SUM(is_correct=1) correct
FROM practice_records
WHERE mode IN ('sentence','translation')
  AND date(date) >= date('now','localtime', ?)   -- '-29 days'
GROUP BY d ORDER BY d;
-- accuracy = round(correct/total*100, 1) 在 Python 侧计算（空分母保护）

-- 语法错误分布（Python 侧解析 JSON error_types 后计数）
SELECT error_types FROM practice_records WHERE error_types IS NOT NULL AND error_types != '[]';

-- 口语练习次数 / 轮数 / 平均词数
SELECT COUNT(*) FROM dialogue_sessions WHERE ended=1;
SELECT COUNT(*) FROM dialogue_turns t JOIN dialogue_sessions s ON t.session_id=s.id
WHERE s.ended=1 AND t.user_text IS NOT NULL AND TRIM(t.user_text) != '';

-- 自然周估算（周一为一周起点；SQLite 计算周一：date(d, 'weekday 0', '-6 days')）
SELECT date(d, 'weekday 0', '-6 days') week_start,
       SUM(1) practice_count
FROM practice_records
WHERE date(date) >= date('now','localtime','-27 days')
GROUP BY week_start;
```

### 4.3 接口设计

| 方法 | 路径 | 说明 |
|---|---|---|
| `GET` | `/api/dashboard/overview?days=30` | 一次返回全部指标；`days` 仅允许 `7/30/90`，非法 → 400 中文提示；需登录（401 JSON）；`Cache-Control: no-store` |
| `GET` | `/dashboard` | 私人页面（`PRIVATE_PAGES` 增加 `"/dashboard"`，对应 `static/dashboard.html`）；未登录 302 → `/login?next=%2Fdashboard` |

**响应示例（全部为当前真实空库值，2026-12-25 21:52 实测状态）**

```json
{
  "generated_at": "2026-12-25T21:52:10+08:00",
  "days": 30,
  "study_days": {"value": 0, "streak": 0},
  "vocabulary": {
    "correct_words": 0, "total_words": 88, "practiced_words": 0, "coverage_rate": null,
    "sample_count": 0, "sample_insufficient": true, "forget_prone": []
  },
  "sentence": {
    "total": 0, "correct": 0, "accuracy": null,
    "trend": []
  },
  "grammar_errors": {
    "records_with_error": 0, "total_mentions": 0, "top": []
  },
  "speaking": {
    "sessions": 0, "in_progress": 0, "turns": 0,
    "avg_len": null, "not_understood": 0
  },
  "listening": {
    "available": false, "sentences": 0, "accuracy": null,
    "perfect_rate": null, "trend": [],
    "note": "尚未开展听力训练，暂无听写数据。"
  },
  "weekly_minutes": {
    "this_week": {"start": "2026-12-21", "end": "2026-12-27", "estimated_minutes": 0,
                  "practice_count": 0, "dialogue_turns": 0, "listening_sentences": 0},
    "recent": [
      {"start": "2026-11-30", "end": "2026-12-06", "estimated_minutes": 0},
      {"start": "2026-12-07", "end": "2026-12-13", "estimated_minutes": 0},
      {"start": "2026-12-14", "end": "2026-12-20", "estimated_minutes": 0},
      {"start": "2026-12-21", "end": "2026-12-27", "estimated_minutes": 0}
    ],
    "estimation_basis": "造句每题约 1 分钟，口语每轮约 0.5 分钟（与学习周报一致；听力每句约 0.5 分钟计入估算）",
    "is_estimate": true
  }
}
```

> 表中的数字 = 当前真实数据库状态（五张表 0 条、词汇 88 个未评估）；这是「空库真实值」，不是示例编造。有真实记录后由 SQL 实时计算。

### 4.4 字段语义约定（null vs 0）

| 字段 | 无样本时 | 有样本且为 0 时 |
|---|---|---|
| `accuracy`（造句/听力） | `null` | 0.0 |
| `avg_len`（口语） | `null` | 0.0（用户发言只有空白时不会计入 `turns`） |
| `coverage_rate`（练习覆盖率） | `null`（一个词都没练过） | 0.0（若有记录但覆盖词数为 0 不会出现，保留约定） |
| `correct_words` / `total_words` / `practiced_words` / `sessions` / `turns` / `estimated_minutes` 等计数 | `0`（`total_words` 恒为 88） | `0` / 实际计数 |
| `study_days.value` | `0` | `0` |

前端判断规则：`value === null || undefined` → 「暂无数据」；`sample_insufficient === true` → 数字后标「样本不足」；计数为 0 且无相关记录 → 显示对应空态文案。

---

## 5. 前端页面设计（`/dashboard`）

### 5.1 文件与路由

- 新增 `static/dashboard.html`、`static/dashboard.js`（同源外部脚本，无内联脚本/事件属性，符合 K-12 CSP）；样式追加到 `static/style.css`。
- `server.py`：`PRIVATE_PAGES` 加 `/dashboard`，`PRIVATE_PAGE_FILES` 加 `/dashboard → dashboard.html`；`_route_get` 加 `GET /api/dashboard/overview`（走 `_require_auth`）。
- 入口：`coach.html` / 首页导航加「学习仪表盘」链接（仅新增链接，不改原页面逻辑）。
- 复用 `auth_helper.js` 的登录态错误处理：401 跳 `/login?expired=1`，网络错误显示 `#global-error` 明确提示。

### 5.2 页面布局（移动端优先，单列 → 宽屏两列）

1. **顶部**：标题「学习仪表盘」、生成时间、时间范围切换（近 7 天 / 近 30 天 / 近 90 天，仅影响趋势图与错误分布）。
2. **核心指标卡（4 张，2×2 网格）**
   - 累计学习天数：大数字 `0 天`；副文「连续 N 天」；无记录时「还没有学习记录」。
   - 累计答对词汇数：`0 / 88`（累计答对 / 知识库词汇总数）；副文「已练 0 词 · 练习覆盖率 —」；固定说明「一次答对不等于真正掌握」；样本不足标注；无记录时「尚无单词造句记录」。
   - 口语练习：`0 次`；副文「共 0 轮 · 平均每轮 — 词 · 听不懂 0 次」。
   - 听力正确率：`暂无数据`；副文「暂无听力记录（尚未开展听力训练）」；有数据后显示 `xx.x%`、`n 句`、`满分率 %`。
3. **造句正确率趋势卡**（折线图，纯 SVG，占满宽度）：纵轴 0–100%、横轴日期；点上标 `n=x`；`n<3` 点时虚线/浅色并标「样本不足」；无数据时显示空态插画（CSS 图形）+「完成第一次造句后，这里会出现趋势」。
4. **常见语法错误卡**（横向条形图 Top 5）：每行「类型名 · N 次 · xx.x%」；空态「暂无语法错误记录」。
5. **每周学习时间卡**：
   - 主数字：本周（自然周，显示 `2026-12-21 ~ 2026-12-27`）估算 `0 分钟`；旁边小徽标「估算」。
   - 近 4 周柱状图（SVG）：每柱顶标分钟数。
   - 口径说明小字：「估算规则：造句每题约 1 分钟、口语每轮约 0.5 分钟（与学习周报一致）」。
6. **口径与说明区**（折叠）：逐项写明数据来源表、口径、样本不足阈值、估算规则——对应 §3。

### 5.3 图表规范（纯 SVG，无 CDN）

| 图表 | 形式 | 技术 | 数据为空时 |
|---|---|---|---|
| 造句正确率趋势 | 折线 + 圆点 + 样本数标签 | 手写 `<svg viewBox="0 0 600 220">`，JS 计算坐标（`x = 左边距 + i/(n-1)*宽`；单点居中），无第三方库 | 居中空态文字 |
| 常见语法错误 | 横向条形（4px 圆角矩形） | 纯 HTML/CSS 进度条即可（类型名 + 条形 + 次数/占比），无需 SVG | 空态文字 |
| 每周学习时间 | 竖向柱状（4 根柱） | 手写 SVG 或 CSS flex 柱状；柱高 = 分钟 / 最大分钟 × 100%（最大为 0 时全 0 高度） | 全 0 时显示「本周暂无学习记录」 |

- 颜色克制：主色沿用现有站点色（与 `style.css` 变量一致），错误类橙色、正确/正常蓝色/绿色；**不单靠颜色传达信息**（配文字/数值/形状）。
- 响应式：SVG `width:100%`，`viewBox` 固定比例；移动端卡片单列。
- 不引入 `<canvas>` 外部库；不写内联 `<script>`；事件用 `addEventListener`（CSP 合规）。

### 5.4 空状态文案表（必须真实、不吓人也不夸大）

| 指标 | 空状态文案 |
|---|---|
| 累计学习天数 | 「还没有学习记录，完成第一次练习后会开始累计」 |
| 累计答对词汇数 | 「尚无单词造句记录（累计答对 0 / 88 · 练习覆盖率 —）」 |
| 造句正确率 | 「暂无造句记录」 |
| 常见语法错误 | 「暂无语法错误记录」 |
| 口语练习次数 | 「暂无口语练习记录」 |
| 听力正确率 | 「暂无听力记录（尚未开展听力训练）」 |
| 每周学习时间 | 「本周暂无学习记录（估算 0 分钟）」 |

---

## 6. 权限、安全与性能

| 项目 | 设计 |
|---|---|
| 登录保护 | `/dashboard` 在 `PRIVATE_PAGES`；未登录 302 → `/login?next=%2Fdashboard`；`/api/dashboard/overview` 未登录 401 JSON |
| CSRF | 仪表盘只有 GET（无写操作），不需要 CSRF；不新增 POST |
| 响应头 | 沿用 V1.1 K-12 统一安全头；页面无内联脚本（`script-src 'self'`） |
| 缓存 | API 响应 `Cache-Control: no-store`（学习数据不缓存到中间层）；静态 JS/CSS 沿用现有缓存策略 |
| 输入校验 | `days` 仅 7/30/90 枚举，其余 400「时间范围只支持 7 / 30 / 90 天」 |
| 数据库 | 只读 SELECT；`with db.connection()`；不写任何表、不建索引（数据量小；如未来记录 > 5 万条再评估添加 `practice_records(date)` 索引） |
| 性能 | 单次 overview 约 6–8 条聚合 SQL；万行以内毫秒级；无外部网络请求 |
| 移动端 | 沿用现有 viewport 设置；触摸按钮 ≥ 44px |

---

## 7. 与现有功能的边界

- **不改** `coach_data.py` 现有函数签名与返回字段（`_assess_listening` 的接入属于 Listening 模块实施项；仪表盘本身只调用，不改旧逻辑）。
- **不改** `weekly_report()` 滚动 7 天口径；仪表盘的「每周学习时间」用自然周并在页面注明与周报窗口的差异，两者不冲突。
- **不改** 原有 `/coach` 页面与导出报告；`/dashboard` 是新增独立页面。
- **不覆盖** 知识库；不新增 JSON 文件（仪表盘纯读库）。
- **不新增付费服务**；不引入前端依赖。

---

## 8. 测试计划（实现阶段必须实测，不能只看代码）

### 8.1 口径单测（`tests/unit_dashboard_v11.py`，固定临时库数据）

| 用例 | 构造数据 | 期望 |
|---|---|---|
| DB-01 空库 | 五张表 0 条（临时库） | 所有计数 0、所有比率为 `null`、`sample_insufficient=true`、`listening.available=false`、`trend=[]` |
| DB-02 累计天数 | practice 3 天（其中 1 天 2 条）+ 口语 2 次同一天 + 进行中 1 次 | `study_days=4`（并集去重；进行中不计） |
| DB-03 累计答对词汇数 + 覆盖率 | word 模式：3 条答对（2 个不同词，其中 1 条非独立）、2 条答错（含 1 个新词） | `correct_words=2`、`total_words=88`、`practiced_words=3`、`coverage_rate=3.4`（3/88）、`sample_count=5`、`sample_insufficient=false`、`forget_prone` 命中答错词 |
| DB-04 造句趋势 | 跨 3 天，sentence/translation 与 word/grammar 混合 | 只统计 sentence/translation；按日 accuracy 正确；断档日不出现 0 假点；`n` 正确 |
| DB-05 语法错误 | 记录 error_types 含 `["主谓一致"]`×3、`["be 动词"]`×2、空、`[]`、非法 JSON 1 条 | Top 排序正确、占比分母为总提及数、非法 JSON 被跳过不崩溃 |
| DB-06 口语次数 | 2 次 ended=1、1 次 ended=0；turns 含开场白空 user_text | `sessions=2`、`in_progress=1`、`turns` 不计空发言、`avg_len` 正确、`not_understood` 正确 |
| DB-07 听力降级 | 无 listening 表 | `available=false`、`accuracy=null`、接口 200 不报错 |
| DB-08 听力有数据 | 临时库手动建 `listening_records`，3 条 score 100/80/60 | `available=true`、`accuracy=80.0`、`perfect_rate=33.3`、`sample_insufficient=false` |
| DB-09 每周学习时间 | 本周 2 题造句 + 4 轮口语 + 上周 4 题造句 | 本周估算 `2×1 + 4×0.5 = 4` 分钟；上周 `4` 分钟；自然周周一日期正确 |
| DB-10 除零保护 | 有记录但全错 / 全对 | accuracy 为 0.0 / 100.0，不出现除零异常 |
| DB-11 `days` 校验 | `days=5` / `days=abc` | HTTP 400 中文提示；`days=7/30/90` 正常 |
| DB-12 权限 | 未登录 GET `/api/dashboard/overview`；未登录 GET `/dashboard` | 401 JSON；302 → `/login?next=%2Fdashboard` |

### 8.2 端到端与浏览器

- 临时副本 + 随机端口：登录 → 造 3 条造句（含 1 条错题）+ 1 次口语 → 打开 `/dashboard`，断言页面显示数字与接口返回值一致（不是写死模板）。
- Chrome headless（真实浏览器）：`/dashboard` 在 CSP 下无 `securitypolicyviolation`；SVG 图表渲染出节点；空库与有数据两种状态截图/DOM 断言。
- 回归：`unit_rules_v101` 58、`db_fault_injection_v101` 7、`regression_v101` 123、`browser_check_v101` 20、`security_hardening_v11` 67 全部保持通过；真实 `study.db` 与知识库 SHA256 不变。

### 8.3 验收清单

- [ ] 7 个指标全部能追溯到 §3 的 SQL/字段；空库时全部显示「暂无数据/0」，无任何虚构数字。
- [ ] 词汇卡片使用「累计答对词汇数 + 知识库词汇总数 + 练习覆盖率」，页面不出现「已掌握」措辞。
- [ ] 构造真实记录后，页面数字与 SQL 手算一致（DB-01~DB-12 实测通过）。
- [ ] 仪表盘页面未登录不可访问；登录后正常；CSP 无违规。
- [ ] 原有页面、原有回归全部通过；真实数据零改动。
- [ ] 无听力记录（表不存在或空表）时「听力正确率」显示「暂无听力记录（尚未开展听力训练）」，不报错；有真实听力记录后自动出现数据（同一接口）。

---

## 9. 实施拆分（待确认后执行，预计 1–1.5 个工作日）

| 步骤 | 内容 | 产出 |
|---|---|---|
| D1 | `dashboard_service.py` 只读聚合（7 项指标 + 空数据语义） | 模块 + 单测 `tests/unit_dashboard_v11.py` |
| D2 | `server.py` 加 `/dashboard`、`/api/dashboard/overview`（登录校验、参数校验） | 路由改动 |
| D3 | `static/dashboard.html` + `dashboard.js` + `style.css` 追加（SVG 图表、空态、口径说明） | 前端页面 |
| D4 | 导航入口（coach/首页加链接） | 仅新增链接 |
| D5 | E2E + Chrome CSP 检查 + 更新用户手册 | 测试与文档 |

---

## 10. 需要用户确认的问题

1. **词汇口径（已由用户 2026-12-25 确认）**：不使用「已掌握词汇」，改为「累计答对词汇数」（`mode='word' AND is_correct=1` 去重词数），同时显示知识库词汇总数（88）与练习覆盖率（已练去重词数 ÷ 88）。无需再确认。
2. **「每周学习时间」**：是否接受继续用「估算」（造句每题 1 分钟、口语每轮 0.5 分钟、听力每句 0.5 分钟，听力已上线可计入）并显式标注「估算」，还是要求加前端计时埋点做精确时长（需要改造句/口语页面提交逻辑，工作量和回归范围会变大）？
3. **「每周」窗口**：主卡片用「本自然周（周一至今天）」+ 近 4 周柱状，是否认可？还是希望与周报保持「最近滚动 7 天」？
4. **听力正确率**：无记录时显示「暂无听力记录（尚未开展听力训练）」；Listening V1.0 已上线，已有真实数据来源，无需再确认。
5. **页面入口与范围**：是否同意新增 `/dashboard` 私人页面与 `dashboard_service.py`（只读、不改旧表、不加索引）？是否需要额外加「每日学习热力图」（非必需，可作为 D3 可选子项）？
6. **时间范围切换**：默认近 30 天，是否够用（可选 7/30/90）？