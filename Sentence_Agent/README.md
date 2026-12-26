# 英语造句训练 Agent V1.0

基于第一阶段 `English_Agent` 知识库，把「认识的单词/短语/句子」转化为「能独立使用的表达能力」。

> 本阶段只做造句训练，不开发语音陪练功能。

## 一、快速启动

```bash
cd /Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent
python3 server.py
```

然后浏览器打开：**http://127.0.0.1:8000**

> 零依赖：仅用 Python 标准库（`http.server` + `sqlite3` + `json`），无需 `pip install`。
> 自定义端口：`python3 server.py 8080`

## 二、功能说明

| 面板 | 对应功能 | 说明 |
|---|---|---|
| 今日训练 | 功能1/2 中文提示造句 | 按 70/20/10 规则选题，出中文题→等你作答→判分→给解析→给相似句再练 |
| 单词造句 | 功能3 单词主动造句 | 随机抽一个已学单词，要求你用词造句，判断用法/语法/自然度 |
| 中文翻译 | 功能1 中文提示造句 | 复用今日训练的中文造句逻辑 |
| 语法专项 | 功能4 语法专项训练 | 根据你的错误类型，自动匹配对应语法点强化 |
| 错题复习 | 功能5 错题重练 | 列出错题库，可点击重新练习 |
| 学习统计 | 功能5 学习记录 | 总次数、正确率、易错知识点 TOP、错题总数 |

### 选题规则（70/20/10）

- **70%** 已学内容（优先最近答错的知识点）
- **20%** 相近新组合（替换主语/宾语，保持主谓一致）
- **10%** 有挑战内容（长句或 difficult 难点）

### 评分反馈（答后 5 步）

1. 判断句子是否正确
2. 给出正确表达
3. 指出具体错误（定位到词）
4. 用简单中文解释语法
5. 给出一个相似句子再练一次

## 三、目录结构

```
Sentence_Agent/
├── server.py            # 主服务（HTTP API，标准库）
├── knowledge_base.py    # 知识库加载器（复用 English_Agent/data）
├── selector.py          # 选题引擎（70/20/10 + 错题优先 + 防重复）
├── ai_client.py         # AI 评分封装（内置规则引擎 + 可选外部 LLM）
├── database.py          # SQLite 学习记录 + 错题库
├── study.db             # 学习记录数据库（运行时生成，长期保存）
├── static/
│   ├── index.html       # 前端页面
│   ├── style.css        # 样式
│   └── app.js           # 前端逻辑
└── kb/                  # （预留，实际知识库在 English_Agent/data）
```

## 四、技术要点

### 1. 复用第一阶段数据

`knowledge_base.py` 直接读取 `English_Agent/data/*.json`，不重建知识库。已加载：
- 单词 88 · 短语 16 · 句子 168 · 语法 15 · 难点 7

### 2. AI 模型独立封装

`ai_client.py` 提供统一评分接口 `evaluate()`，两层实现：

- **默认**：`RuleBasedScorer` 内置规则引擎，无需 API Key 即可完整运行，能识别主谓一致、be 动词、助动词后原形、a few/a little、let+to、want+ing 等常见错误。
- **可选**：`LLMScorer` 通过环境变量接入外部 LLM（不写死 Key）：

```bash
export LLM_API_URL="https://api.xxx.com/v1/chat/completions"
export LLM_API_KEY="你的Key"
export LLM_MODEL="gpt-4o-mini"
```

未配置时自动回退到规则引擎。更换模型只需改环境变量，无需改代码。

### 3. SQLite 长期保存

`database.py` 建立两张表：
- `practice_records`：每次练习记录（日期、题目、回答、答案、错误类型、原因、是否独立、掌握程度）
- `error_bank`：错题库（含 review_count、last_reviewed，支持复习追踪）

数据存于 `study.db`，刷新网页、重启服务均不丢失。

## 五、验收测试结果（2026-12-25）

| # | 验收项 | 结果 |
|---|---|---|
| 1 | 从知识库抽取单词 | ✅ 正常抽取（如 cheese 奶酪 n.） |
| 2 | 生成符合水平的中文造句题 | ✅ 按 70/20/10 出题，标注 tag |
| 3 | 是否真正等待用户回答 | ✅ 出题接口不含答案展示，提交后才返回评分 |
| 4 | 准确识别常见语法错误 | ✅ 识别主谓一致/be 动词/let+to/a few 等 |
| 5 | 记录错题 | ✅ 错误自动写入 error_bank |
| 6 | 根据错题再生成练习 | ✅ review 模式从错题库出题 |
| 7 | 刷新后记录仍存在 | ✅ SQLite 落盘，重启后统计保留 |

### 实测片段

```
【主谓一致】输入 "She drink coffee" → 判错，提示：
  「she drink」：第三人称单数主语后面的动词要加 s，如 drinks。
【let 用法】输入 "They let me to go" → 判错，提示：
  「let me to」：let 是使役动词，后面接动词原形，不加 to。
【正确答案】输入 "My cat is eating my dinner" → 判对，完全正确！
```

## 六、使用建议

1. **每日固定练习**：打开「今日训练」，每次 5-10 道，答完看解析。
2. **先清错题**：优先做「错题复习」，把历史错误清零。
3. **针对性强化**：看「学习统计」里易错知识点 TOP，去「语法专项」对应训练。
4. **持续追踪**：掌握程度会随练习自动更新（已掌握/部分掌握/未掌握）。
