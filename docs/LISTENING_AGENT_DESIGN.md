# English Agent 听力训练模块设计（LISTENING_AGENT_DESIGN）

> 文档版本：Listening Agent V1.0 实现同步版（2026-12-25）
> 状态：**已开发并完成测试，暂停等待用户验收**；尚未进行公网部署，未购买域名或开通任何付费服务。
> 硬边界：真实 `study.db` 与原有 6 个知识库零改动；全部测试在 `/tmp` 独立临时副本 + 随机端口执行；不改动原有造句、口语、纠错、周报（滚动 7 天口径）、导出逻辑。
> 关键前提：**macOS `say` 只能生成听力音频（TTS），不能替代语音识别（ASR）**。V1.0 采用「听音频 → 打字听写 → 提交后文本规则比对」，不接入任何语音识别。

## 0. 用户三点调整与默认方案落实

| 事项 | 用户要求 | V1.0 实现 |
|---|---|---|
| 比对标签 | 必须区分「拼写错误（规则判断）」「疑似听错（启发式判断）」「漏写」「多写」「正确」；不把启发式判断描述为语音识别 | 后端 `TYPE_LABELS`、API `labels`、前端、错题本、Coach 复习队列统一使用这五条精确文案；所有「疑似听错」提示均写明「依据字母/文本规则，不是语音识别」 |
| 题库规模 | 首期 30 句高质量题，弱读/连读/重音三个方向；完成测试和实际使用后再扩至 60 句 | `English_Agent/data/listening.json` 首期 30 句（L001–L030），每方向各 10 句；`meta.note` 已写明后续扩展条件 |
| 仪表盘词汇口径 | 「已掌握词汇」改「累计答对词汇数」，并显示知识库词汇总数与练习覆盖率 | 仅更新 `docs/LEARNING_DASHBOARD_DESIGN.md` 设计口径；**Dashboard 未开发**，未经再次授权不开始 |
| 其他默认方案 | 每轮 5 句；常速 170 / 慢速 120；仅打字听写；新增 2 张表、`/listening` 私人页、独立题库；听力错题接入 Coach 复习队列；零付费、不买域名、不公网部署；真实数据只读；测试用 `/tmp` 副本 | 全部按默认方案实现并验证（见 §4–§11） |

---

## 1. 目标与非目标

### 1.1 V1.0 目标

| 需求 | V1.0 实现 |
|---|---|
| 播放英语音频 | 服务端用 `say -v Samantha -r <wpm>` + `afconvert` 生成 wav，前端 `<audio>` 同源播放 |
| 隐藏原文进行听写 | 组卷接口只返回题号、方向、难度、是否有慢速，**不返回原文/翻译/训练点**；提交后才返回对照 |
| 提交后自动对照原文 | 服务端做归一化 + 词级 Levenshtein 对齐，返回原文、用户答案、分数、五类计数与逐词明细 |
| 标记五类结果 | `正确` / `拼写错误（规则判断）` / `疑似听错（启发式判断）` / `漏写` / `多写` |
| 慢速与重复播放 | 每题两版音频：常速 170 wpm、慢速 120 wpm；前端支持常速/慢速/重复播放并统计播放次数 |
| 训练弱读、连读、重音 | 3 个方向各 10 句；每题带 `weak_points` / `linking_points` / `stress_words` / `zh`，结果页展示训练点 |
| 错题加入复习队列 | `listening_mistakes` 表 + `coach_service.build_review_queue()` 的「听力」类型条目 + `/listening` 的「错题复习」题型 |
| 记录成绩 | 每次提交写 `listening_records`；错题同事务 upsert `listening_mistakes` |
| 零付费、零 ASR | 系统自带 `say`/`afconvert` + Python 标准库 + 本地 JSON 题库；现金成本 0 元 |

### 1.2 明确不在 V1.0 范围

- 口头作答 / 语音识别评分（ASR）：不接入；`voice_service.ASRProvider` 仍为预留占位；未来若加口头复述，可选本地 `whisper.cpp` 等免费方案，另行授权。
- Dashboard 开发：本轮只更新设计稿，不写代码。
- 公网部署 / 域名 / 付费服务。
- 扩到 60 句：等 V1.0 实际使用后再做。
- 精确保存逐题训练点答案、语音学模型评分、AI 判分。

---

## 2. 用户流程（实际页面）

1. 登录后从首页/造句/口语/教练导航点击「🎧 听力训练」进入 `/listening`（未登录 302 → `/login?next=%2Flistening`）。
2. 选择题型标签：`综合`（默认）/ `弱读` / `连读` / `重音` / `错题复习`；每轮 5 句（接口支持 `count` 1–10，页面固定请求 5）。
3. 点击「▶ 常速 170」「🐢 慢速 120」或「🔁 重复播放」；页面只显示播放状态与「已听 N 次」，不显示原文；播放中可切题/切题型（会先停止当前音频）。
4. 在 `textarea` 输入听到的句子（仅打字），可点「提交对照」或按 `Ctrl/Cmd + Enter`；输入为空/无英文时给出明确中文错误提示，不静默失败。
5. 提交后展示：
   - 分数（0–100）与「完全正确 🎉」标记；
   - 五类计数 chips，文案精确为：`正确`、`拼写错误（规则判断）`、`疑似听错（启发式判断）`、`漏写`、`多写`；
   - 逐词对照：绿=正确、黄=拼写错误、红=疑似听错、紫=漏写、蓝=多写，每词带 `data-tag` 与 `title` 完整说明（不只靠颜色）；
   - 原文、中文意思、训练点提示（弱读/连读/重音词）；
   - 有错误时提示「已加入复习队列」，并显示本题错因标签。
6. 点「下一句」继续，直到本轮 5 句完成 → 显示本轮成绩单（各句得分与五类计数汇总）。
7. 页面下方：「历史记录」（最近 10 条 + 累计次数/平均分/满分次数）与「待复习错题」（可点「标记已掌握」移出）；「错题复习」题型优先抽待复习错题，不足 5 句用新题补齐并给明确提示；无错题时回退新题并提示「暂无待复习的听力错题，已为你安排新题。」
8. 第 5 句提交后，原「下一句」按钮文案变为「本轮完成 · 换一组新题」，点它即重新组卷并回到页面顶部；页面上**没有**独立的「再来一轮」「换一组新题」按钮（「重新组卷」按钮仅在「暂无可用题目」空态出现）。

前端实现位于 `static/listening.html`、`static/listening.css`、`static/listening.js`：无内联脚本/内联事件（CSP 合规，仅外部 `auth_helper.js` + `listening.js`），移动端单列布局，导航含造句/口语/教练/听力(active)/首页/退出。

---

## 3. 题库（独立文件，不动原 6 个知识库）

- 路径：`English_Agent/data/listening.json`（SHA256 `5629a201…`，14773 字节）。
- `meta`：`version=1.0`、`size=30`、`focus_values=["weak_form","linking","stress"]`、`focus_zh`、`note`、`source`。
- 单题字段：`id`、`focus`、`text`、`weak_points[]`、`linking_points[]`、`stress_words[]`、`zh`、`difficulty`(1–3)、`scene`、`source`。不设 `ipa` 字段。
- 首期 30 句：**弱读 L001–L010 / 连读 L011–L020 / 重音 L021–L030，各 10 句**。

| id | focus | 原文 | 训练点（节选） |
|---|---|---|---|
| L001 | weak_form | I want to go to the store. | `to` 弱读 /tə/；`want to` 常连读成 wanna；重读 `store` |
| L002 | weak_form | What can I do for you? | `can` /kən/、`for` /fər/ 弱读 |
| L003 | weak_form | I have to get up at six. | `have to` /hæftə/、`at` /ət/ 弱读 |
| L004 | weak_form | She was at the station yesterday. | `was` /wəz/、`at the` 轻读 |
| L005 | weak_form | Do you want a cup of tea? | `of` /əv/、`a` /ə/ 弱读 |
| L006 | weak_form | There are a lot of books on the desk. | `are` /ər/、`of` /əv/、the 在辅音前读 /ðə/ |
| L007 | weak_form | I can take it from here. | `can` /kən/、`from` /frəm/ 弱读 |
| L008 | weak_form | We should wait for the next bus. | `for` /fər/ 弱读；`next` 的 /t/ 常失去爆破 |
| L009 | weak_form | Some of them are coming with us. | `of` /əv/、`are` /ər/ 弱读 |
| L010 | weak_form | He has been working as a teacher for years. | `has been` 轻读；`as a` /əzə/；`for` /fər/ |
| L011 | linking | Turn it off and take it away. | `turn it off`、`take it away` 连续辅元连读；`and` /ən/ |
| L012 | linking | Can I get a cup of coffee? | `get a` /ɡetə/、`cup of` /kʌpəv/ 连读 |
| L013 | linking | It's an old book on the desk. | `an old` /ənəʊld/、`book on` /bʊkɒn/ 连读 |
| L014 | linking | Look at it and tell me. | `look at it` /lʊkætɪt/ 三词连续连读 |
| L015 | linking | I'll be back in an hour. | `back in` /bækɪn/；`an hour` /ənaʊər/（h 不发音） |
| L016 | linking | Take a look at this picture. | `take a` /teɪkə/、`look at` /lʊkæt/ 连读 |
| L017 | linking | She lives in an apartment near the airport. | `lives in`、`an apartment` 连读 |
| L018 | linking | Put it on and check it out. | `put it on` /pʊtɪtɒn/、`check it out` /tʃekɪtaʊt/ |
| L019 | linking | I need to fill out this form right away. | `fill out` /fɪlaʊt/、`right away` 连读 |
| L020 | linking | We had a great time at the party last night. | `had a` /hædə/、`time at` /taɪmət/ 连读 |
| L021 | stress | I want a red pen, not a blue one. | 对比重音 `red` / `blue` |
| L022 | stress | I didn't say he stole the money. | 强调不同词会改变句意（`say` / `stole` / `money`） |
| L023 | stress | Please call me at eight thirty. | 重读 `call` / `eight` / `thirty` |
| L024 | stress | She works in a hospital, not a school. | 对比重音 `hospital` / `school` |
| L025 | stress | I said the blue one, not the black one. | 对比重音 `blue` / `black` |
| L026 | stress | He can swim, and he can also drive. | 重读 `swim` / `drive` / `also` |
| L027 | stress | The meeting starts at nine, not at ten. | 对比重音 `nine` / `ten` |
| L028 | stress | Please bring the documents to my office, not the meeting room. | 重读 `documents` / `office` / `meeting room` |
| L029 | stress | What matters most is your health. | 重读 `matters` / `most` / `health` |
| L030 | stress | I thought you wanted coffee, but you ordered tea. | 对比重音 `thought` / `wanted` / `coffee` / `ordered` / `tea` |

> 完整标注以 JSON 为准。重音训练不依赖 `say` 的未验证语音标记，而是选用自然对比重音明显的句子，结果页展示重读词提示。

### 3.1 组卷规则（`build_quiz`）

- 每轮默认 5 句（`QUIZ_SIZE=5`），随机抽取；优先避开最近 20 条已练 `question_id`，不足再回补。
- `focus=all`：三方向合并后随机，实际约均衡；`weak_form`/`linking`/`stress` 按方向过滤，题量不足时用其它方向补齐；`review` 先取待复习错题（`mastered=0`），不足用新题补齐并返回 `message`/`fallback`。
- 组卷只返回公开字段：`id / focus / focus_zh / difficulty / has_slow / has_normal`（`has_slow`、`has_normal` 均为 true），不泄露原文。

### 3.2 扩到 60 句的触发条件（后续）

1. 30 句完成一轮真实使用并收集反馈；
2. 扩充时保持每题字段齐全、三方向均衡（目标各 20 句）、无重复文本；
3. 扩充后重跑 `unit_listening_v11.py`（含 30 句断言需同步更新为 60）、`listening_v11_e2e.py`、Chrome 检查与全量旧回归；
4. 仍不修改原 6 个知识库。

---

## 4. 音频生成与缓存

| 项目 | 实际实现 |
|---|---|
| 语速 | 常速 170 wpm、慢速 120 wpm（`RATE_WPM={"normal":170,"slow":120}`） |
| 生成命令 | `say -v Samantha -r <wpm> -o <tmp.aiff> -- <text>` → `afconvert -f WAVE -d LEI16 <tmp.aiff> <tmp.wav>` → `os.replace` 原子写入 |
| 目录 | `Sentence_Agent/audio/listening/`（可用 `TTS_AUDIO_DIR` 覆盖 audio 根目录） |
| 命名 | `listen_<sha1(voice\|rate\|text)[:16]>_<rate>.wav`；同句同语速内容寻址只生成一次 |
| 并发 | `_listening_gen_lock` 串行化合成；临时文件名唯一，失败清理临时文件；`_active_files` 标记使用中文件 |
| 清理 | `cleanup_listening_cache(max_age_hours=168, max_total_mb=50)`：只扫 `audio/listening/listen_*.wav` 普通文件；跳过 active 文件、符号链接、子目录；超 7 天未访问先删，总量超 50MB 再按最旧优先删；缓存命中时 `os.utime` 刷新访问时间 |
| 与 K-14 清理兼容 | 原 `cleanup_audio()` 只清 `audio/` 顶层 `tts_*.aiff|wav`，**不递归** `audio/listening/`；`--cleanup` CLI 输出保持顶层 `deleted/freed_bytes/skipped/errors` 兼容，同时新增 `listening` 字段报告听力缓存清理结果 |
| 容量估算 | 30 句 × 2 语速 × 平均约 150 KB ≈ **9 MB**；50MB 上限足够扩到 60 句（约 18 MB） |
| 接口防护 | `/api/listening/audio` 只允许 `qid` + `rate=normal|slow`；`_send_audio` 校验 realpath 必须位于听力缓存目录且为 `.wav`，响应带 `Cache-Control: private, max-age=3600` 与统一安全响应头 |

本次浏览器测试说明：Chrome headless 的 `--virtual-time-budget` 不推进媒体时钟，播放计数与按钮解锁由测试探针派发 `playing`/`ended` 事件验证；真实 wav 有效性（RIFF 头、时长、缓存）由 E2E-12/13 与 LU-17/18 验证。

---

## 5. 文本比对算法（纯标准库）

### 5.1 文本归一化 `normalize_text`

1. 转小写，统一弯撇号 `’` → `'`。
2. 去标点（保留词内撇号），折叠空白。
3. 缩写展开（等价，不算错）：`i'm → i am`、`didn't → did not`、`can't → can not`、`it's → it is`、`let's → let us` 等；同时接受常见不带撇号写法（`dont`、`didnt`、`its`、`cant` 等），仍是文本归一。
4. 数字归一为英文单词形式：`0–20`、整十 `30…90` 直接映射；`21–99` 两位数字拼接（`21 → twentyone`）；`twenty-one` / `twenty one` 先合并为 `twentyone`；`8:30` 中冒号去标点后为 `8 30 → eight thirty`。因此 `six ↔ 6`、`eight thirty ↔ 8:30` 等价。
5. 输入为空或归一化后没有英文/数字 token → `compare_text` 抛 `ValueError`，接口返回 400 中文提示（如「请先输入你听到的内容」「答案里没有可识别的英文单词，请用英文听写」）。

### 5.2 词级对齐

- 对参考 token 列表 `R` 与用户 token 列表 `H` 做词级 Levenshtein 动态规划并回溯，得 `eq / sub / del / ins` 操作序列。
- `del` → **漏写**（`missing`）；`ins` → **多写**（`extra`）；`sub` → 按 §5.3 细分；`eq` → **正确**。
- 漏写功能词（`a/an/the/to/of/for/from/at/and/can/was…`）时 note 为「漏写：功能词常弱读，容易一带而过（规则提示）」。

### 5.3 替换词细分（五类标签的唯一来源）

`TYPE_LABELS` 精确文案：

| 类型码 | 中文标签 | 触发规则（全部基于字母文本） | 说明 |
|---|---|---|---|
| `ok` | 正确 | 归一化后相同 | — |
| `spelling` | 拼写错误（规则判断） | ① 辅音字母骨架与元音字母骨架都相同；或 ② 编辑距离 = 1 且首字母相同 | 例：`milk ↔ mikl`、`store ↔ stor` |
| `wrong` | 疑似听错（启发式判断） | ① 辅音骨架相同但元音不同；或 ② 简化 Soundex 相同；或 ③ 其余不同词 | 例：`sheep ↔ ship`、`can ↔ ken`；note 明确写「依据字母/文本规则，不是语音识别」 |
| `missing` | 漏写 | `del` | 原文有、答案没有 |
| `extra` | 多写 | `ins` | 答案多写了原文没有的词 |

> 限制说明：这是透明的规则/启发式判定，不是语音识别，也不是语音学模型。「疑似听错」只是给学生的一个复习提示；边界情况（如 `their/there`）按规则落入 `wrong` 或 `spelling`，页面始终同时展示原文对照，不夸大精度。

### 5.4 评分口径

- `ok` = 对齐后完全匹配的 token 数（缩写/数字等价已在归一化阶段处理）。
- **`score = round(ok / max(原文 token 数, 答案 token 数, 1) × 100)`**（整数 0–100）。分母取两者较多一方，因此多写也会扣分（修正了早期设计“只除原文词数”导致多写仍可能满分的口径）。
- `is_perfect = (missing + wrong + spelling + extra) == 0`。
- 例：参考 `I want to go to the store.`（7 词），答案 `I want go to the store`（漏 `to`）→ ok=6 → 86 分；答案 `I want to go to the store now`（多 `now`，8 词）→ ok=7 → 88 分。
- 返回结构（`compare_text`）：

```json
{
  "ref_text": "I want to go to the store.",
  "user_text": "I want go to the store",
  "score": 86,
  "is_perfect": false,
  "counts": {"ok": 6, "missing": 1, "wrong": 0, "spelling": 0, "extra": 0},
  "items": [
    {"type": "ok", "ref": "i", "hyp": "i", "ref_index": 0, "hyp_index": 0, "label": "正确", "note": ""},
    {"type": "missing", "ref": "to", "hyp": null, "ref_index": 2, "hyp_index": null, "label": "漏写", "note": "漏写：功能词常弱读，容易一带而过（规则提示）"}
  ],
  "labels": {
    "ok": "正确",
    "spelling": "拼写错误（规则判断）",
    "wrong": "疑似听错（启发式判断）",
    "missing": "漏写",
    "extra": "多写"
  },
  "ref_token_count": 7
}
```

### 5.5 单元测试样例（实际通过，见 `tests/unit_listening_v11.py`）

| 编号 | 样例 | 实际结果 |
|---|---|---|
| LU-01 | 五类标签文案 | 精确匹配，不含「语音识别」字样（仅说明「不是语音识别」） |
| LU-02 | `She likes milk.` ← `she likes milk` | 100 分全对 |
| LU-03 | `I want to go to the store.` ← `I want go to the store` | 漏写 1，86 分 |
| LU-04 | `The sheep is white.` ← `The ship is white.` | `wrong` 疑似听错（启发式判断） |
| LU-05 | `I drink milk every day.` ← `I drink mikl every day.` | `spelling` 拼写错误（规则判断） |
| LU-06 | `She likes apples.` ← `She really likes apples.` | 多写 1，86 分（6/7） |
| LU-07 | `didn't` / `did not` / `didnt`；`I'll` / `I will` | 等价全对 |
| LU-08 | `eight thirty` ↔ `8:30`；`six` ↔ `6` | 等价全对 |
| LU-09 | 空答案 / 纯中文答案 | 明确中文错误，不入库 |
| LU-10 | 混合答案自洽 | 词数守恒、得分公式、`is_perfect` 一致 |
| LU-11 | items 标签 | 每项带中文 `label`，类型属于五类 |

---

## 6. 数据模型（新增 2 张表，旧表零改动）

在 `database._init_schema()` 末尾追加 `CREATE TABLE IF NOT EXISTS`（幂等）：

```sql
CREATE TABLE IF NOT EXISTS listening_records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    question_id TEXT NOT NULL,
    focus TEXT,
    ref_text TEXT NOT NULL,
    user_text TEXT NOT NULL,
    score INTEGER NOT NULL,
    is_perfect INTEGER NOT NULL,
    missing_count INTEGER DEFAULT 0,
    wrong_count INTEGER DEFAULT 0,
    spelling_count INTEGER DEFAULT 0,
    extra_count INTEGER DEFAULT 0,
    rate TEXT,
    plays INTEGER DEFAULT 0,
    detail TEXT
);

CREATE TABLE IF NOT EXISTS listening_mistakes (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    date TEXT NOT NULL,
    question_id TEXT NOT NULL UNIQUE,
    ref_text TEXT NOT NULL,
    focus TEXT,
    mistake_types TEXT,      -- JSON 数组：五类中的错误标签
    wrong_words TEXT,        -- JSON 数组：错误词明细
    tips TEXT,               -- JSON 数组：训练点
    review_count INTEGER DEFAULT 0,
    last_reviewed TEXT,
    mastered INTEGER DEFAULT 0
);
```

### 6.1 写入语义（同一事务）

- `db.add_listening_record(...)` 在同一个 `with connection() as conn:` 中写成绩 + upsert 错题，任何异常整体回滚（沿用 K-02 机制）。
- 答错（非满分）：`listening_mistakes` 首次插入 `review_count=1, mastered=0`；同题再次答错则 `review_count += 1`、更新日期与错因，**同题只保留一行**。
- 答对（满分）且该题在错题表中待复习：`review_count += 1`、`last_reviewed=now`、`mastered=1`（答对一次即移出待复习）。
- 前端「标记已掌握」调 `db.mark_listening_mistake_reviewed(mistake_id)`，幂等置 `mastered=1`。
- 其他函数：`get_listening_history(limit)`、`get_listening_stats()`（total/avg_score/perfect_count）、`get_listening_mistakes(limit, only_pending=True)`（JSON 字段解析为 list）、`get_recent_listening_question_ids(limit)`。

### 6.2 真实库状态

真实 `study.db` 在 Listening 开发/测试期间**未被打开**，仍是 5 张旧表（0 条记录）；首次启动新版 `server.py` 时会幂等创建上述 2 张空表（`CREATE TABLE IF NOT EXISTS`，不动旧表与旧数据）。开发前已备份至 `backups/20261225_v11_listening_start/`。

---

## 7. 接口（全部在 `server.py`，私人接口需登录，POST 需 CSRF）

| 方法 | 路径 | 说明 |
|---|---|---|
| GET | `/listening` | 私人页面（未登录 302 → `/login?next=%2Flistening`），对应 `static/listening.html` |
| GET | `/api/listening/quiz?focus=all\|weak_form\|linking\|stress\|review&count=5` | 组卷；`focus` 枚举不合法或 `count` 非 1–10 整数 → 400 中文；返回 `{focus, focus_zh, count, items:[{id, focus, focus_zh, difficulty, has_slow, has_normal}], fallback, message}`，不含原文 |
| GET | `/api/listening/audio?qid=L001&rate=normal\|slow` | 返回 `audio/wav`；缺 `qid`/`qid` 过长 → 400；未知题 → 404；非法 `rate` → 400；合成失败 → 500；全部中文错误；路径不在听力缓存目录的请求被拒绝 |
| POST | `/api/listening/submit` | body `{question_id, answer, rate: normal\|slow\|mixed, plays: 0–999}`；校验题号、答案非空/≤1000 字、`rate` 枚举、`plays` 范围；写库后返回 `question_id, ref_text, user_text, score, is_perfect, counts, items, labels, focus, focus_zh, tips, zh, stress_words, added_to_review, mistake_types, mistake_id, rate, plays` |
| GET | `/api/listening/history?limit=10` | 返回 `{items, stats}`；`limit` 1–100，否则 400 |
| GET | `/api/listening/mistakes?limit=50` | 返回待复习错题 `{items}`；`limit` 1–200，否则 400 |
| POST | `/api/listening/review` | body `{mistake_id}`；标记已掌握；非法 id → 400/404 中文；需 CSRF |

- 未登录访问以上 `/api/listening/*` 均 401 JSON；POST 无令牌或伪造令牌 → 403，不写库。
- 错误响应统一中文 JSON `{error: "..."}`，不静默失败。

---

## 8. Coach 接入

| 位置 | 实现 |
|---|---|
| `coach_data._assess_listening()` | 无记录时返回与原实现一致的 `{sample_insufficient: True, note: "尚未开展听力训练，暂无听写数据。", sample_count: 0}`；有记录时返回 `sample_count`、`accuracy`（平均分，1 位小数）、`perfect_count`、`perfect_rate`、`mistake_counts`、`note`；`sample_insufficient = total < MIN_SAMPLE(3)` |
| `coach_service.build_review_queue()` | 在原错题/语法/听不懂/薄弱点之后新增「听力」条目（最多 10 条待复习）：`{type:"听力", content: ref_text, reference:"", count: review_count, reason:"听写答错：" + 五类精确标签拼接, hint:"…慢速再听一遍…（不是语音识别评分）"}`；无待复习听力错题时不出现 |
| `coach_service._answer_listening` | 有听力记录时回答真实统计文本（如已完成 N 次、平均分、满分次数） |
| 周报 | **未改**滚动 7 天周报口径；`summary/weekly/export` 正常 200，导出中包含听力评估（来自 `_assess_listening`） |

---

## 9. 安全与数据保护

- `/listening` 与全部听力 API 均为私人资源：页面在 `PRIVATE_PAGES`，API 走统一登录校验，POST 走统一 CSRF 校验（表单/JSON 均需 `X-CSRF-Token`）。
- 页面与静态资源符合 K-12 CSP：无内联 `<script>`、无内联事件属性；`listening.js` 使用 `addEventListener`。
- 音频接口只读听力缓存目录内 `.wav`（realpath 校验），响应头带统一安全头；`Cache-Control: private, max-age=3600`。
- 测试全部在 `/tmp` 复制出的临时副本 + 随机端口执行；真实 `study.db`、6 个原知识库、真实 `audio/` 均未被测试写入；开发前已备份并记录 SHA256（见 `docs/LISTENING_AGENT_TEST_REPORT.md` §6）。
- 不修改 `coach_data` 原有输出字段，不改变原有造句/口语/评分/纠错/导出逻辑。

---

## 10. 测试与验收（摘要，详见 `docs/LISTENING_AGENT_TEST_REPORT.md`）

| 套件 | 结果 |
|---|---|
| `tests/unit_listening_v11.py` | **30/30**：五类标签、归一化、对齐、评分、组卷、音频缓存与清理、事务回滚、Coach 口径 |
| `tests/listening_v11_e2e.py` | **37/37**：权限/CSRF/组卷/音频/提交/错题/历史/Coach/并发/故障注入/重启持久化/真实数据隔离 |
| `tests/browser_check_listening_v11.py`（Chrome 159 headless） | **10/10**：登录、CSP 零违规、空提交提示、常速/慢速播放计数、对照结果五类标签、错题进复习、下一句/切题型、浏览器重启后登录态与历史 |
| 旧回归 6 套 | 58+7+123+67+20+14 = **289/289** 全部通过 |
| **合计** | **366/366 通过，0 失败** |

---

## 11. 已知限制与后续

1. **不是 ASR**：本模块只比较文本，不判断用户发音；「疑似听错」仅是字母规则提示。未来如加口头作答，可评估本地 `whisper.cpp`（base 约 150MB，免费离线）或 Vosk（小模型约 40–50MB），需另行授权与测试。
2. **重音合成能力有限**：`say` 不能精确控制句中重音；V1.0 用自然对比重音明显的句子 + 重读词提示。
3. **每题 5 句固定**：页面按默认 5 句，接口支持 1–10，未做难度自适应。
4. **题库 30 句**：按用户要求首期 30 句，实际使用后再扩到 60 句。
5. **真实库首次启动迁移**：启动新版站点会自动给真实 `study.db` 增加 2 张空表（不改旧表），届时文件哈希会因 schema 变化而改变，学习记录仍为原有数据（当前 0 条）；需要回退可直接用 `backups/20261225_v11_listening_start/` 恢复。

---

## 12. 版本记录

- 2026-12-25 初稿：V1.1 阶段设计稿（60 句、仅设计未开发）。
- 2026-12-25 实现同步版：按用户授权与三点调整落地 Listening Agent V1.0（30 句、五类精确标签与启发式说明、得分分母改为 `max(原文词数, 答案词数)`、新增 `/api/listening/*` 与 `/listening`、Coach 接入、测试 366/366）；Dashboard 仍未开发。