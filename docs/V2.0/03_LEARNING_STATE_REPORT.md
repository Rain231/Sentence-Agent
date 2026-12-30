# Sentence Agent V2.0 第三阶段：学习状态模型实施报告

> 阶段：第三阶段「建立学习状态模型」
> 日期：2026-12-26
> 结论：阶段验收通过

## 1. 完成内容

- 按确认方案采用**老表零改动**：`practice_records`、`error_bank` 等原有 7 张表列结构不变；新增题目键和提示使用信息写入 `practice_records.detail` JSON。
- 新增 `learning_state` 聚合表与 `schema_migrations` 迁移版本表。
- 实现 `make_item_key()`：优先题目 ID，缺失时使用规范化英文/中文文本哈希兜底。
- 实现学习事件更新：`add_record()` 与 `mark_reviewed()` 同步维护 `learning_state`。
- 实现 5 类学习状态推导：`unseen / learned / learning / review / mastered`。
- 实现 `v2_learning_state` 幂等回填：从现有 `practice_records` 与 `error_bank` 恢复学习状态。
- 提交链路补充 `item_key`：前端提交当前题目稳定 ID，服务端在缺 ID 时按参考句回退匹配主题库。

## 2. 修改文件

- `Sentence_Agent/database.py`
- `Sentence_Agent/server.py`
- `Sentence_Agent/static/app.js`
- `tests/unit_learning_state_v2.py`（新增）
- `tests/results/unit_learning_state_v2.json`（测试生成）

## 3. 数据库是否变更

是，且只新增表，不修改旧表结构：

- 新增 `learning_state`
- 新增 `schema_migrations`
- 写入迁移记录：`v2_learning_state`

迁移前已备份：

`backups/20261228_212805/`

## 4. 真实库迁移核对

迁移前后原有表行数：

| 表 | 迁移前 | 迁移后 |
|---|---:|---:|
| `practice_records` | 56 | 56 |
| `error_bank` | 32 | 32 |
| `dialogue_sessions` | 0 | 0 |
| `dialogue_turns` | 0 | 0 |
| `weak_points` | 0 | 0 |
| `listening_records` | 5 | 5 |
| `listening_mistakes` | 3 | 3 |

其他结果：

- `PRAGMA integrity_check` = `ok`
- `learning_state` 回填 30 条唯一题目状态
- `schema_migrations` 1 条记录

## 5. 执行测试

```bash
python3 tests/unit_learning_state_v2.py
python3 tests/unit_selector_v2.py
python3 tests/regression_v101.py
```

## 6. 测试结果

| 测试 | 结果 |
|---|---|
| `tests/unit_learning_state_v2.py` | 10 / 10 通过 |
| `tests/unit_selector_v2.py` | 13 / 13 通过 |
| `tests/regression_v101.py` | 123 / 123 通过 |

覆盖：旧库幂等回填、五类状态、连续两次独立答对掌握、使用提示不推进连续掌握、答错重置、14 天到期复习、手动标记掌握同步、旧表结构兼容。

## 7. 尚存问题

- `learning_state` 已建立，但尚未接入第四阶段自适应选句权重与候选分类。
- `difficult.json` 的题型语义问题仍待第四阶段处理。
- 提示使用字段链路已预留，但当前页面还没有“使用提示”交互。

## 8. 下一阶段

进入第四阶段：实现 V2.0 自适应选句算法（35% 错题复习 / 25% 已学巩固 / 20% 新句型 / 15% 句型迁移 / 5% 综合挑战），并输出 `docs/V2.0/04_SELECTOR_V2_DESIGN.md` 与实现。
