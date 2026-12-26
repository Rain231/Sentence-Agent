# English_Agent — 个人英语学习知识库

个人英语学习知识库，数据源自多邻国（Duolingo）学习积累，已结构化整理，供 AI Agent 检索、学习与训练使用。

## 目录结构

```
English_Agent/
├── README.md                          # 本文件
├── data/                              # 结构化数据（UTF-8 JSON）
│   ├── vocabulary.json                # 单词（88 条）
│   ├── phrases.json                   # 短语（16 条）
│   ├── sentences.json                 # 句子（168 条）
│   ├── grammar.json                   # 语法知识点（15 条）
│   ├── dialogues.json                 # 情景对话（3 段）
│   └── difficult.json                 # 难懂/易错内容（7 条）
├── reports/                           # 分析报告
│   ├── extraction_report.md           # 提取报告
│   ├── quality_report.md              # 质量检查报告
│   └── learning_analysis_report.md    # 学习分析报告
├── config/
│   └── learning_profile.json          # 学习档案配置
└── build_data.py / build_part1.py     # 数据构建脚本（可重复运行）
```

## 数据字段说明

各 JSON 文件统一包含 `meta`（元信息）和 `items`（条目数组）两部分。条目通用字段：

| 字段 | 说明 |
|---|---|
| `id` | 唯一编号（V=单词 P=短语 S=句子 G=语法 D=对话 F=难点） |
| `english` / `chinese` | 英文原文 / 中文释义 |
| `chapter` | 原始章节 |
| `pos` / `ipa` | 词性 / 音标（仅单词类） |
| `note` / `grammar_note` | 补充说明 / 语法说明 |
| `source` | 来源文档（口语.docx） |
| `mastery` | 掌握状态（默认「未评估」） |

对话类额外含 `turns`（对话轮次）字段；难点类额外含 `issue`、`suggestion`、`reason`、`original` 字段。

## 数据读取示例（Python）

```python
import json

with open("data/vocabulary.json", encoding="utf-8") as f:
    vocab = json.load(f)

for item in vocab["items"]:
    print(item["id"], item["english"], "=", item["chinese"])
```

## 下一步

- 基于 `data/` 开发英语学习 Agent（词汇复习、口语陪练、场景对话等）。
- 更新 `mastery` 字段追踪掌握状态。
- 确认 `quality_report.md` 中的 20 处疑似错误后，决定是否采纳修正建议。
