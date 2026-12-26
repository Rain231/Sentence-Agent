# English Agent 项目交接说明（供第三方评审决策）

> 生成日期：2026-12-25
> 生成方式：直接阅读代码、文档、备份与测试结果文件后整理；**不含推测**，凡未实测均标注「未验证」
> 用途：交给外部评审（ChatGPT）判断「下一步该做什么」
> 本文档由 Cindy/WorkBuddy 产出，未修改任何业务代码、未启动服务、未改动数据库

---

## 一、这是什么项目

一个人自用的**本地英语学习系统**（单用户），macOS 上跑，零第三方依赖（Python 标准库 `http.server` + `sqlite3`，语音用系统自带 `say`/`afconvert`）。

| 项目 | 内容 |
|---|---|
| 根目录 | `/Users/admin/Documents/_rain/1-Projects/英语口语学习` |
| 知识库 | `English_Agent/`（6 个 JSON，共 297 条：词汇 88 / 短语 16 / 句子 168 / 语法 15 / 对话 3 / 难点 7） |
| 应用 | `Sentence_Agent/`（Python 3.9.6 源码共 5173 行，13 个模块） |
| 数据 | `Sentence_Agent/study.db`（SQLite） |
| 文档 | `docs/`（20 份） |
| 测试 | `tests/`（9 套脚本 + `tests/results/` 结果 JSON） |
| 备份 | `backups/`（5 个快照） |
| 版本控制 | **无 git 仓库**（回滚只能靠 `backups/` 手工快照） |

---

## 二、已完成的能力（代码已落地）

| 模块 | 页面 | 状态 |
|---|---|---|
| 知识库 V1.0 | — | ✅ 297 条，6 个 JSON，只读 |
| 造句训练 | `/app` | ✅ 六面板（今日训练/单词造句/中文翻译/语法专项/错题复习/学习统计） |
| 口语陪练 | `/dialogue` | ✅ 8 场景，TTS 用 macOS say；ASR **未接入**（只有接口占位） |
| 学习教练 Coach | `/coach` | ✅ 能力评估/每日计划/复习队列/周报/本地规则顾问 |
| 听力听写 Listening V1.0 | `/listening` | ✅ 代码完成、自动化测试全过、**未做真实用户体验验收** |
| 用户认证与安全加固 | `/login` | ✅ PBKDF2 密码哈希、会话、CSRF、限流、CSP 等 |
| 公开站点（5 个公开页 + 脱敏进度） | `/` `/about` 等 | ✅ 本地可用，**未公网部署** |
| 学习仪表盘 Dashboard | `/dashboard` | 📐 **只有设计文档，零代码**（用户明确要求未经再次授权不开发） |

### 关键路由（实测自 `server.py`）

- 公开页：`/` `/about` `/features` `/method` `/progress` `/login`
- 私人页（未登录 302 → `/login?next=...`）：`/app` `/dialogue` `/coach` `/listening`
- 私人 API（未登录 401，POST 需 CSRF）：`/api/kb_stats` `/api/question` `/api/submit` `/api/errors` `/api/stats` `/api/dialogue/*` `/api/coach/*` `/api/listening/quiz|audio|submit|history|mistakes|review`
- 公开 API：`/api/health` `/api/auth/login` `/api/auth/status` `/api/auth/csrf`(需会话) `/api/public/progress`

---

## 三、当前真实数据状态（2026-12-25 实测）

| 项目 | 实测值 |
|---|---|
| `Sentence_Agent/study.db` | 28672 字节，SHA256 `a900a8f8b9e76d5c8c0e95f86265a9c02bc05579e4445fd0eebcfa20128a8850` |
| 实际表 | **仅 5 张旧表**：`practice_records` `error_bank` `dialogue_sessions` `dialogue_turns` `weak_points` |
| 各表记录数 | **全部 0 条**（系统从未真实使用过，全是开发+测试数据） |
| 听力表 | **尚未创建**（`listening_records` / `listening_mistakes` 不存在）—— 说明新版服务从未在真实库上启动 |
| `Sentence_Agent/audio/` | 10 个 `tts_*` 旧文件（aiff+wav 各 5），**无 `listening/` 子目录** |
| `Sentence_Agent/.env` | **不存在** |
| 备份 `backups/20261225_v11_listening_start/` | 完整：`study.db`（哈希与现库一致）+ `data/` 6 个 JSON + `SHA256SUMS.txt` + `backup_meta.json`；6 个 JSON 哈希与当前知识库**逐一比对一致** |
| 端口 8000 | 无监听 |

### 环境

- Python **3.9.6**（注意：`LISTENING_AGENT_TEST_REPORT.md` 写的是 3.14.7，与实际不符，见 §6-C1）
- `/usr/bin/say`、`/usr/bin/afconvert` 存在；`say -v ?` 含 **Samantha** 音色
- Chrome **159.0.8154.113**
- `cloudflared` **未安装**；Homebrew 未确认

---

## 四、Listening Agent V1.0 的真实完成度

### 4.1 已实现（代码核对）

| 能力 | 实现细节（代码位置） |
|---|---|
| 音频生成 | `voice_service.ensure_listening_audio()`：`say -v Samantha -r <170\|120> -o aiff` → `afconvert` → wav，原子 `os.replace` |
| 缓存 | `audio/listening/listen_<sha1(voice\|rate\|text)[:16]>_<rate>.wav`；TTL 7 天 / 上限 50MB，跳过正在合成的文件 |
| 题库 | `English_Agent/data/listening.json` 30 句（弱读/连读/重音各 10），难度分布 13/13/4，SHA256 `5629a201…` |
| 组卷 | `build_quiz()`：`all/weak_form/linking/stress/review` 五种题型，**不返回原文**，避开最近 20 题 |
| 比对 | `compare_text()`：词级 Levenshtein 对齐 + 缩写/数字归一化 |
| 五类标签 | `正确` / `拼写错误（规则判断）` / `疑似听错（启发式判断）` / `漏写` / `多写` |
| 得分 | `round(命中词数 / max(原文词数, 答案词数, 1) × 100)`，**多写扣分** |
| 入库 | `add_listening_record()`：成绩 + 错题 upsert 同一事务；答错 `review_count+1` 且 `mastered=0`；答对自动 `mastered=1` |
| Coach 联动 | `coach_data._assess_listening()` 读真实成绩；`coach_service.build_review_queue()` 增加「听力」类型（最多 10 条） |
| 前端 | `listening.html/css/js`，CSP 合规（无内联脚本/事件），5 个题型标签、常速/慢速/重复播放、逐词着色+文字小标签、本轮成绩单、历史、错题本、标记已掌握 |

### 4.2 自动化测试（引用 `tests/results/*.json` 的 `passed/total` 字段，本轮未重跑）

| 套件 | 结果 |
|---|---|
| `unit_listening_v11.py` | 30/30 |
| `listening_v11_e2e.py` | 37/37 |
| `browser_check_listening_v11.py` | 10/10 |
| `unit_rules_v101.py` | 58/58 |
| `db_fault_injection_v101.py` | 7/7 |
| `regression_v101.py` | 123/123 |
| `security_hardening_v11.py` | 67/67 |
| `browser_check_v101.py` | 20/20 |
| `browser_check_v11.py` | 14/14 |
| **合计** | **366/366，0 失败** |

全部测试在 `/tmp` 独立副本 + 随机端口运行；E2E-37 断言真实 `study.db`、7 个知识库 JSON 哈希、`audio/` 文件列表在测试前后完全一致。

重跑方式（从项目根目录，全部自动用临时副本，不碰真实数据）：
```bash
python3 tests/unit_listening_v11.py
python3 tests/listening_v11_e2e.py
python3 tests/browser_check_listening_v11.py
python3 tests/regression_v101.py
```

### 4.3 未被自动化覆盖、必须真人体验的部分

1. **音频实际听感**（`say` 的语调/重音/弱读自然度；常速 170 是否偏快、慢速 120 是否够慢）
2. **整体难度是否匹配**（30 句对本人是太难还是太简单）
3. **判定是否服人**（五类标签解释是否有帮助；有没有「写对了却判错」）
4. **真实浏览器完整流程与状态同步**（播放中切题、重复点提交等）
5. **移动端 / Safari / Firefox**（完全未测）
6. **服务重启后登录态**（会话只存内存，重启必掉登录，属设计取舍 K-20）

---

## 五、验收流程停在哪一步

用户自己写了一份《Listening Agent 实际使用验收执行手册》，分 P0–P10 十一个阶段，要求**一次只推进一个阶段、每阶段等确认**。

| 阶段 | 内容 | 状态 |
|---|---|---|
| **P0** | 读文档 + 核对代码 + 写验收指南 | ✅ **已完成**（产出 `docs/LISTENING_ACCEPTANCE_GUIDE.md`，229 行） |
| P1 | 项目结构与备份检查（明确禁止启动服务） | ⬜ 未开始 |
| P2 | 写极简启动说明 `LISTENING_QUICK_START.md` | ⬜ 未开始 |
| P3 | **用户启动本地服务**（真实库首次会新增 2 张空表） | ⬜ 未开始 |
| P4 | 第一轮 5 句基础听写验收 | ⬜ 未开始 |
| P5 | 音频与语速功能验收 | ⬜ 未开始 |
| P6 | 五类错误识别验收 | ⬜ 未开始 |
| P7 | 成绩保存与错题复习验收 | ⬜ 未开始 |
| P8 | 原有功能回归验收（造句/口语/Coach/导出/安全） | ⬜ 未开始 |
| P9 | 连续使用 7–14 天 | ⬜ 未开始 |
| P10 | 汇总验收报告 + 下一阶段建议 | ⬜ 未开始 |

**当前障碍：P3 会直接卡住**——见 §6-C5（`.env` 不存在，`start.sh` 会 `exit 1`）。

---

## 六、P0 阶段发现的问题（已记录，**未修改任何代码**）

| # | 问题 | 位置 | 影响 |
|---|---|---|---|
| C1 | 测试报告写 Python 3.14.7，本机实为 **3.9.6** | `docs/LISTENING_AGENT_TEST_REPORT.md` §2 | 低（6 个核心 py 文件已在 3.9.6 下 `py_compile` 全过） |
| C2 | 用户手册说第 5 句后可点「再来一轮」「换一组新题」两个按钮，实际**没有这两个按钮**：第 5 句提交后「下一句」按钮文案变成「本轮完成 · 换一组新题」，真正点一下即换新组 | `static/listening.js:364`、`listening.html:43` | 低（功能等价，文案不符） |
| C3 | **Coach 每日计划里听力项仍写「待开发，当前建议听 AI 口语回答做跟读」**，`_focus_for` 也写「听 AI 回答后复述」 | `coach_service.py:160`、`coach_service.py:178` | 低—中（听力早已可用，用户会看到过期文案并被误导） |
| C4 | `review` 题型补齐提示固定写「待复习错题不足 5 句」，与实际请求 `count` 无关 | `listening_service.py`（review 分支） | 极低 |
| **C5** | **`Sentence_Agent/.env` 不存在**，而 `start.sh` 在 `OWNER_PASSWORD_HASH` 为空时打印提示后 `exit 1`；用户手册 §2.1 把启动写成一步到位 | `start.sh:19-29`、`LISTENING_AGENT_USER_MANUAL.md` §2.1 | **中——会直接阻断 P3** |

---

## 七、历史遗留问题清单（`docs/KNOWN_ISSUES.md`）

原始 26 项（K-01~K-26）。修复状态：

**已修复并回归通过**：K-01（CSRF 存 sessionStorage 导致新标签页全 403）、K-02（一次写异常残留 SQLite 写锁）、K-03/K-04（登录后无入口 / 未登录返原始 JSON）、K-05/K-06/K-07（口语模板重复 / 纠错覆盖少 / 规则评分漏判误判）、K-08/K-09/K-10（错题本空致输入框永久禁用 / 导出夹原始 JSON / 参数校验与 500 泄露）、K-11（限流可伪造头绕过）、K-12（缺安全响应头）、K-13（logout 无 CSRF 未清 Cookie）、K-14（TTS 临时文件从不清理）、K-15、K-16、K-22。

**仍保留（P2/低优先）**：

| 编号 | 一句话 |
|---|---|
| K-17 | 知识库有 1 条重复句子（S090 = S114） |
| K-18 | 知识库无检索能力（不能按关键词/章节查词） |
| K-19 | 学习记录无修改/删除入口，手删也不级联清理错题 |
| K-20 | 登录会话只存内存，重启必掉登录、无法多实例 |
| K-21 | Coach 顾问只认固定关键词，换说法就答通用帮助 |
| K-23 | 首页「累计词汇 88」易被误读为「已学 88 个词」 |
| K-24 | 口语页录音按钮可点但 ASR 未接入（会让人以为录音失败） |
| K-25 | 周报「学习时长(估算)」口径未解释 |
| K-26 | 无持久化日志与审计，排障只能看终端 |

另有 Listening 相关「已知边界（非缺陷）」L-01~L-06：不做语音识别、多写扣分、题库仅 30 句、`say` 无法精确控重音、真实库首次启动会加表、headless 播放计数用探针验证。

---

## 八、硬边界（用户反复强调，任何方案都不得违反）

1. 不改原有 6 个知识库 JSON
2. 不清空/覆盖/重置真实 `study.db`，不删原有学习记录
3. 不删原有音频文件
4. 不改造句/口语/评分/纠错/Coach 的原有逻辑
5. **不擅自开发 Dashboard**
6. **不擅自扩题库**（30 → 60）
7. **不擅自接 ASR**
8. 不买域名/服务器/任何付费服务
9. 不启 Cloudflare Tunnel，不公网部署
10. 不擅自改代码「掩盖」验收问题

---

## 九、需要评审决策的开放问题

### Q1. 下一步优先级（三选一或排序）

| 选项 | 工作量 | 收益 | 风险 |
|---|---|---|---|
| **A. 开发 Learning Dashboard**（`/dashboard`，7 项真实指标；设计文档 `LEARNING_DASHBOARD_DESIGN.md` 已就绪） | 大（新服务模块 + 新页面 + SVG 图表 + 单测/E2E/Chrome + 全量回归） | 把 4 个模块的数据汇总成可看趋势的看板 | 设计已定但从未验证；真实库目前 0 条记录，**做完也没有数据可看** |
| **B. 题库 30 → 60 句** | 中（编写 30 句 + 同步改单测/E2E 里固定 30 的断言 + 重跑全量） | 直接缓解「刷两轮就重复」 | 无新代码风险低；但用户尚未真实用过 30 句，扩题依据不足 |
| **C. 修剩余 P2（K-17~K-21、K-23~K-26）** | 中（分散的 9 项） | 提升长期可用性与可维护性（尤其 K-26 日志、K-20 会话） | 改动面广，容易碰老逻辑；需逐项授权与回归 |

**当前推荐顺序（Cindy 的判断）**：先把 C5 解决掉、走完 P3–P8 真人验收 → 再按体验结果决定 A/B/C。理由是真实库至今 **0 条记录**，任何「看板」或「扩题」都缺乏实际使用依据；且 P9 要求连续使用 7–14 天，这期间不适合并行大改。

### Q2. 真实库首次加表怎么看

首次启动新版会在真实 `study.db` 幂等 `CREATE TABLE IF NOT EXISTS` 新增 `listening_records` / `listening_mistakes`，同时 `_init_schema()` 会把 `journal_mode` 切到 WAL → **文件 SHA256 必定变化**（数据仍 0 条）。已备份 `backups/20261225_v11_listening_start/`。

需要评审判断：**是否接受「哈希变化」作为正常迁移**，还是要求「先在副本上验证再加表」。（Cindy 倾向：启动前再复制一份 `study.db` 到 `backups/`，然后正常启动，把哈希变化记为预期事件。）

### Q3. 安全与部署

- 系统当前监听 `127.0.0.1`，`TRUST_PROXY=0`、`FORCE_SECURE_COOKIE=0`（本地 http 正确配置）
- 公网部署需装 `cloudflared` + 设 `FORCE_SECURE_COOKIE=1` + `TRUST_PROXY=1`，且源站端口不得直接暴露
- 用户已明确「不公网部署」，但**是否要现在就把公网部署的材料补齐（不执行）**，需评审确认

### Q4. ASR

口语与听力都**不做语音识别**。听力是「打字听写」，口语是「文字输入 + TTS 朗读」。`voice_service.ASRProvider.recognize()` 是空壳占位。是否值得投入接 ASR（本地 Whisper 免费但需装依赖/模型，云端要付费）需评审给出方向。

### Q5. 无版本控制的风险

项目**不是 git 仓库**。回滚完全依赖 `backups/` 下 5 个手工快照，`.gitignore` 已写好但从未 `git init`。是否要先 `git init` 把源码纳入版本控制（注意 `.env`、`study.db`、`audio/`、`backups/` 已在 `.gitignore` 中排除），是一个独立的工程决策。

### Q6. 验收手册本身的合理性

P0–P10 要求「一次一个阶段、每阶段等确认」，节奏很稳但很慢（P9 还要连续用 7–14 天）。是否值得把 P0/P1/P2 合并成一次「准备」、P4–P7 合并成一次「功能验收」以降低往返成本，请评审判断。

---

## 十、可直接复现的核查命令

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习"

# 1) 数据库状态（应为 5 表 0 条、无听力表）
shasum -a 256 Sentence_Agent/study.db
sqlite3 Sentence_Agent/study.db ".tables"

# 2) 备份完整性
cat backups/20261225_v11_listening_start/SHA256SUMS.txt
shasum -a 256 backups/20261225_v11_listening_start/study.db

# 3) 题库
python3 -c "import json;d=json.load(open('English_Agent/data/listening.json',encoding='utf-8'));print(len(d['items']))"

# 4) 代码可编译（本机 Python 3.9.6）
cd Sentence_Agent && python3 -m py_compile server.py listening_service.py database.py voice_service.py coach_service.py coach_data.py

# 5) 环境
python3 -V; which say afconvert; say -v '?' | grep -i samantha
```

---

## 十一、一句话总结

> **代码层面：Listening Agent V1.0 已完整落地并有 366/366 自动化测试背书；运维层面：真实 `study.db` 仍是 5 张空表、系统从未被真人用过；流程层面：P0 已完成，卡在 P3 启动前（缺 `.env`）。**
> 需要评审决定的是「先补 `.env` 走完真人验收，还是直接做 Dashboard / 扩题库 / 修 P2」。
