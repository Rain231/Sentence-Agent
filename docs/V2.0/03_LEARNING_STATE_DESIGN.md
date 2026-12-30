# Sentence Agent V2.0 第三阶段：学习状态模型设计

> 阶段：第三阶段「建立学习状态模型」
> 日期：2026-12-26
> 边界：本文件只给出设计方案、兼容性分析、迁移与回滚方案，**未修改数据库 schema，也未修改业务代码**；需你确认后再落地。

## 1. 设计原则

- **可解释、规则驱动**：不引入机器学习或外部依赖，所有状态迁移由清晰规则计算，方便调试和写单元测试。
- **不改旧表语义，不破坏旧数据**：保留 `practice_records`、`error_bank` 与 `English_Agent/data/*.json` 原有字段与只读属性；老记录默认补全默认值。
- **集中配置**：所有状态阈值集中到单个配置对象，后续可按真实学习数据调参。
- **可重复迁移、可回滚**：使用 `CREATE TABLE IF NOT EXISTS` + 幂等版本表，新增独立聚合表，不改写原有业务表结构，迁移前使用 `backup.py` 留存快照。

## 2. 现有字段复用与缺口分析

### 2.1 可直接复用

- `practice_records`：保留作为唯一完整作答流水，继续支撑 Coach 报告、周报与历史核对。
  - 已有：`date`、`mode`、`question`、`reference`、`is_correct`、`independent`、`mastery`、`detail`。
- `error_bank`：保留作为造句错题本，并继续使用 `mastered` 软标记（`0` 待复习 / `1` 已掌握）与 `review_count`、`last_reviewed`。
- `English_Agent/data/sentences.json`：继续作为只读主题库（168 句），不修改其 JSON 文件。

### 2.2 现有缺口

- `practice_records` 按「作答流水」存储，没有稳定题目键 `item_key`（无法直接区分原句与主语迁移句）。
- `practice_records.independent` 只记录了是否独立完成，缺少「是否使用提示（`hint_used`）」字段。
- 缺少按题目维度的聚合指标：`attempt_count`、`correct_count`、`last_attempt_at`、`last_result`、`consecutive_correct`、`mastered`。
- JSON 里的 `mastery` 字段是静态字符串（“未评估”），不能直接写回题库文件作为运行期状态。

## 3. 拟新增数据结构（向后兼容）

### 3.1 新增聚合表 `learning_state`

不改写现有 7 张表的任何列，新增一张按题号聚合的学习状态表：

```sql
CREATE TABLE IF NOT EXISTS learning_state (
    item_key TEXT PRIMARY KEY,           -- 稳定题目键，优先 sentence_id，兜底规范文本键
    mode TEXT NOT NULL DEFAULT 'sentence',
    attempt_count INTEGER NOT NULL DEFAULT 0,
    correct_count INTEGER NOT NULL DEFAULT 0,
    consecutive_correct INTEGER NOT NULL DEFAULT 0,
    hint_used_count INTEGER NOT NULL DEFAULT 0,
    last_result TEXT NOT NULL DEFAULT '',       -- correct / wrong / ''
    last_independent INTEGER NOT NULL DEFAULT 1,
    last_hint_used INTEGER NOT NULL DEFAULT 0,
    last_attempt_at TEXT NOT NULL DEFAULT '',
    mastered INTEGER NOT NULL DEFAULT 0,        -- 0 未掌握，1 已掌握
    manual_mastered INTEGER NOT NULL DEFAULT 0, -- 1 表示用户手动标记掌握
    updated_at TEXT NOT NULL DEFAULT ''
);
```

### 3.2 可选增量：迁移版本表 `schema_migrations`

用于记录一次性回填与迁移状态，保证重复启动不会反复扫描回填：

```sql
CREATE TABLE IF NOT EXISTS schema_migrations (
    version TEXT PRIMARY KEY,
    applied_at TEXT NOT NULL
);
```

### 3.3 现有表最小扩展（可选，待确认）

- `practice_records` 可按需增加一列可选字段 `item_key TEXT`（或 `hint_used INTEGER DEFAULT 0`），旧行默认为 `NULL / 0`。
- 若你希望**完全不改动 `practice_records` 表结构**，也可以把 `item_key` 和 `hint_used` 放进现有 `detail` JSON 字段中，保持旧表列数零变化。**默认推荐零改旧表方案（存入 `detail` JSON）**，风险最低。

## 4. 题目唯一键（`item_key`）规则

优先级如下：

1. 主库句子：使用 `sentences.json` 的 `id`（例如 `S001`）。
2. 主语迁移句：沿用第二阶段规则生成的稳定 ID（例如 `S005:variant:He`）。
3. 挑战题：使用 `difficult:<id>` 或回退长句的原 `sentence_id`。
4. 老数据或无 ID 题目：按规范化英文参考句或中文题干生成兜底键 `text:<sha1(normalized_text)[:16]>`。

这样既兼容 168 句主题库，也能覆盖老记录、迁移句与挑战题。

## 5. 五类学习状态与掌握度规则

每道题的状态由 `learning_state` 推导，不靠猜：

| 状态 | 判定条件 | 选句引擎中的角色 |
|---|---|---|
| 未学习（`unseen`） | 无状态行或 `attempt_count == 0` | 新句型学习候选 |
| 已学习（`learned`） | `attempt_count >= 1` 且不满足下面更具体条件 | 已学内容巩固候选 |
| 学习中（`learning`） | `mastered == 0` 且 `attempt_count >= 1` 且 `last_result == 'correct'` 且未达到掌握阈值 | 短期巩固候选 |
| 需要复习（`review`） | `mastered == 0` 且存在未掌握错题，或 `last_result == 'wrong'`，或已掌握但超过复习间隔 | 错题复习候选 |
| 已掌握（`mastered`） | `manual_mastered == 1` 或 `mastered == 1` 且未超过复习间隔 | 降权，不作为普通未掌握错题抽取 |

### 5.1 配置化初始阈值（集中于 `STATE_CONFIG`）

- `master_consecutive_correct = 2`：连续独立答对 2 次且未使用提示，进入 `mastered = 1`。
- `hint_used_blocks_mastery = True`：使用提示后答对可记 `correct_count + 1`，但不累计 `consecutive_correct`（不直接判为独立掌握）。
- `review_interval_days = 14`：已掌握题超过 14 天未复习，自动重新进入“需要复习”候选。
- `wrong_resets_consecutive = True`：答错后 `consecutive_correct` 归零，`last_result = 'wrong'`，并提高复习优先级。
- 用户手动标记掌握（`mark_reviewed`）：置 `mastered = 1`、`manual_mastered = 1`，保留全部历史计数与时间。

### 5.2 与既有 `error_bank` 规则的衔接

- 答错时：`error_bank` 写入新错题（`mastered = 0`），`learning_state` 同步记 `last_result = 'wrong'`、`consecutive_correct = 0`、`mastered = 0`。
- 普通练习答对时：仅当连续独立答对达到 `master_consecutive_correct` 且未使用提示时，才把该题 `learning_state.mastered` 置为 `1`；并按 `reference` 同步把对应待复习 `error_bank` 置为已掌握。
- 错题复习模式下答对：尊重现有“复习答对即移出待复习列表”的交互体验，同时同步更新 `learning_state`。

## 6. 历史数据回填与新旧兼容

### 6.1 老数据回填策略

- 首次启用 `v2_learning_state` 迁移时，按时间正序读取现有 `practice_records`（当前真实库 55 条）与 `error_bank`，幂等回填 `learning_state`。
- 老记录没有 `hint_used` 字段，默认按 `hint_used = 0` 处理；`independent` 沿用原值。
- 对已经在 `error_bank` 中标记 `mastered = 1` 的题，回填后尊重原状态，不强行重置为未掌握。
- 回填过程放在单个事务内，完成后在 `schema_migrations` 写入 `v2_learning_state`，重复启动直接跳过。

### 6.2 题库 JSON 兼容

- 题库 JSON 新增可选字段（例如未来的 `difficulty`）缺失时一律使用默认值，不修改现有 6 个知识库文件。

## 7. 备份、迁移与回滚方案

### 7.1 迁移前备份

在执行任何代码变更或首次启动前，先运行：

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
python3 backup.py
```

保留一份 `backups/<timestamp>/study.db` 作为 V2.0 迁移前快照。

### 7.2 迁移验证

迁移后核对：

1. `PRAGMA integrity_check` 返回 `ok`。
2. 原有 7 张表行数与迁移前一致。
3. `learning_state` 行数与历史已练唯一题数一致，且旧 `error_bank` 中 `mastered=1` 的题未被错误拉回待复习。
4. 全部既有回归测试通过。

### 7.3 回滚方案

由于本方案不修改原有 7 张表结构：

- **代码回滚**：切回上一 Git 提交并重启服务即可，新增的 `learning_state` 表不会影响旧代码运行。
- **数据库彻底回滚**：停止服务后，用迁移前备份目录中的 `study.db` 覆盖回 `Sentence_Agent/study.db`（并清理无进程占用下的 `-wal`/`-shm`）。

## 8. 需要你确认的决策项

请确认以下两点后，我再开始写代码与测试：

1. **老表零改动方案**：把新增的 `item_key`、`hint_used` 存在 `practice_records.detail` JSON 中，只新增独立表 `learning_state` + `schema_migrations`（推荐，零旧表风险）。
2. **初版掌握阈值**：`连续独立答对 2 次（无提示）` 视为掌握、`14 天` 未复习重新进入复习候选，是否符合你的预期？
