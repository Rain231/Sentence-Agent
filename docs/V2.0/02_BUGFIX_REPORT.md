# Sentence Agent V2.0 第二阶段：选句缺陷修复报告

> 阶段：第二阶段「修复现有选句缺陷」
> 日期：2026-12-26
> 结论：阶段验收通过，可进入下一阶段

## 1. 修改文件

- `Sentence_Agent/selector.py`
- `tests/unit_selector_v2.py`（新增）
- 测试结果：`tests/results/unit_selector_v2.json`、`tests/results/regression_v101.json`、`tests/results/unit_rules_v101.json` 等由测试自动更新

## 2. 数据库是否变更

否。本阶段未修改任何表结构，也未写真实 `study.db`。

## 3. 修复内容

### 3.1 连续重复问题

- 新增 `RECENT_WINDOW = 10` 的去重窗口，使用 `deque(maxlen=10)` 保存最近题目的稳定 ID。
- 原 `_avoid_repeat()` 改为候选过滤函数，并在 `_pick_candidate()` 的主流程中真正调用。
- 服务重启后，`_ensure_history_seed()` 从 `practice_records` 的最近记录尽力恢复去重窗口；历史记录无法匹配题库时使用规范化文本作为兜底键。
- 候选全部命中最近窗口时，先尝试回退到另一个候选集合，仍不可用则允许重复，保证不会返回空题或死循环。

### 3.2 已掌握错题仍被抽取

- `_recent_error_questions()` 与 `_recent_error_types()` 改为调用 `database.get_error_bank()`。
- `get_error_bank()` 已过滤 `mastered=0`，因此已掌握错题不再进入普通造句的“复习”候选，也不参与语法专项的错误类型匹配。
- 不删除已掌握错题，历史记录继续保留。

### 3.3 主语迁移安全校验

- 不再盲目执行 `I -> She` 等字符串替换。
- 安全替换规则：
  - `She -> He`
  - `My mom -> My dad`
  - `My cat -> My dog`
  - `We -> They`
  - `I -> She` 仅在 `I am / I will / I won't / I can / I could / I should / I must / I may / I might / I would / 规则过去式` 等不会造成主谓不一致的情况下执行。
- `I want coffee.` 等会变成 `She want` 的题目现在直接回退，不再生成错误英文。

### 3.4 空题库与边界情况

- `sentences` 为空：返回可读错误“当前造句题库为空，暂时无法出题”。
- `vocabulary` 为空：返回“词汇题库为空，暂时无法出题”。
- `grammar` 为空：返回“语法题库为空，暂时无法出题”。
- `difficult` 为空或候选不足：回退到主库长句。
- 非法 `mode`：返回明确错误，不再静默落回“今日训练”。

### 3.5 API 兼容

- `sentence` 与 `translation` 仍共用 `_select_sentence()`，保持既有行为。
- 原有响应字段 `mode / question / reference / chapter / tag` 不变。
- 原有 `sentence_id` 继续保留；`difficult` 与迁移题新增 `sentence_id` 为可选增量字段，旧前端不受影响。

## 4. 执行的测试命令

```bash
python3 tests/unit_selector_v2.py
python3 tests/regression_v101.py
python3 tests/unit_rules_v101.py
```

## 5. 测试结果

| 测试 | 结果 |
|---|---|
| `tests/unit_selector_v2.py` | 13 / 13 通过 |
| `tests/regression_v101.py` | 123 / 123 通过 |
| `tests/unit_rules_v101.py` | 58 / 58 通过 |

新增测试覆盖：

- 最近窗口去重与候选不足回退
- 已掌握错题不进入 selector 复习候选
- 无错题、空题库、非法 mode、连续多次抽样
- 主语迁移正反例
- 原 sentence 响应字段兼容

## 6. 尚存问题

- `difficult.json` 仍是语法/词汇辨析说明，不是标准句子任务；属于第三/四阶段的数据与题型设计问题。
- 尚无按题号聚合的学习状态模型，当前仍依赖 `practice_records` 与 `error_bank` 的现状数据。
- `sentence` 与 `translation` 是否拆分为独立行为，留待第五阶段 API 兼容设计时确认。
- 去重窗口的历史恢复是“尽力而为”的文本匹配；没有稳定题目 ID 的历史记录只能使用兜底键。

## 7. 是否需要用户决策

是。请确认是否进入第三阶段「建立学习状态模型」。

## 8. 下一阶段计划

第三阶段先输出 `docs/V2.0/03_LEARNING_STATE_DESIGN.md`，核对现有 schema 后可复用字段、设计按题号聚合的学习指标、掌握度规则、数据迁移与回滚方案；经确认后再改数据库或业务代码。
