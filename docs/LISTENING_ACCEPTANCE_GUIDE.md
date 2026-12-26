# Listening Agent 实际使用验收指南（LISTENING_ACCEPTANCE_GUIDE）

> 编写日期：2026-12-25
> 编写依据：**实际阅读代码 + 现有文档 + 现有测试结果 JSON**（本文件不含未验证的实测结论）
> 状态：P0 已完成；2026-12-25 第一阶段（启动前准备）已在 §13–§17 追加「启动前检查清单 / 数据库变化说明 / 备份恢复方法 / 服务停止方法 / 待处理问题清单」。
> 本文件在 P0、第一阶段两个环节都**没有启动服务、没有修改真实数据库、没有改业务代码**。
> 边界：本文档只描述与验证，**未启动服务、未打开真实数据库、未修改任何代码**。

---

## 0. 本次核对范围与证据来源

| 核对对象 | 具体文件 / 证据 |
|---|---|
| 设计文档 | `docs/LISTENING_AGENT_DESIGN.md`、`docs/V1.1_ROADMAP.md` |
| 测试报告与手册 | `docs/LISTENING_AGENT_TEST_REPORT.md`、`docs/LISTENING_AGENT_USER_MANUAL.md`、`docs/SECURITY_HARDENING_REPORT.md` |
| 后端核心 | `Sentence_Agent/listening_service.py`（540 行）、`server.py`、`database.py`、`voice_service.py`、`coach_data.py`、`coach_service.py` |
| 前端 | `Sentence_Agent/static/listening.html`、`listening.css`、`listening.js`、`auth_helper.js` |
| 题库 | `English_Agent/data/listening.json`（实际读取：30 句，弱读/连读/重音各 10） |
| 启动与配置 | `Sentence_Agent/start.sh`、`.env.example`（`.env` **当前不存在**） |
| 测试结果 | `tests/results/*.json` 中 `passed/total` 字段实测读取（见 §7） |
| 备份 | `backups/20261225_v11_listening_start/`（`study.db`、`data/`、`SHA256SUMS.txt`、`backup_meta.json`） |
| 环境 | `python3 -V` = **3.9.6**；`/usr/bin/say`、`/usr/bin/afconvert` 存在；`say -v ?` 含 **Samantha**；Chrome **159.0.8154.113**；端口 8000 **空闲** |

**代码可编译性**：`server.py`、`listening_service.py`、`database.py`、`voice_service.py`、`coach_service.py`、`coach_data.py` 在当前 Python 3.9.6 下 `py_compile` 全部通过。

---

## 1. 模块功能说明（以代码为准）

Listening Agent 是**打字听写**练习：听本机合成的英语音频 → 打字写出听到的内容 → 提交后与原文逐词比对。

| 能力 | 代码中的实现 |
|---|---|
| 音频生成 | macOS `say -v Samantha -r <170|120> -o aiff` → `afconvert` 转 wav → 原子 `os.replace` 落盘 |
| 音频缓存 | `audio/listening/listen_<sha1(voice|rate|text)[:16]>_<rate>.wav`，同文本同语速只生成一次；`LISTENING_KEEP_HOURS` 默认 7 天、`LISTENING_MAX_MB` 默认 50MB 上限清理，跳过正在生成的文件 |
| 语速 | `RATE_WPM = {"normal": 170, "slow": 120}` |
| 每轮题量 | `QUIZ_SIZE = 5`（页面固定请求 `count=5`）；接口允许 1–10 |
| 题型 | `all`（综合）/ `weak_form`（弱读）/ `linking`（连读）/ `stress`（重音）/ `review`（错题复习） |
| 题库 | `English_Agent/data/listening.json`，**30 句**（各方向 10 句），字段含 `text / zh / focus / weak_points / linking_points / stress_words / difficulty / scene` |
| 归一化 | 大小写、标点忽略；缩写展开（`didn't = did not = didnt`、`I'll = I will`）；数字归一（`8:30 = eight thirty`、`6 = six`） |
| 比对算法 | 词级 Levenshtein 对齐（`_align`），逐词给出五类结果 |
| 五类标签 | `ok 正确` / `spelling 拼写错误（规则判断）` / `wrong 疑似听错（启发式判断）` / `missing 漏写` / `extra 多写` |
| 分类规则 | `spelling`：字母骨架（辅音+元音骨架）完全一致或只差 1 个字母且首字母相同；其余不同词归 `wrong`（Soundex/辅音骨架近似为提示依据） |
| 得分 | `score = round(命中词数 / max(原文词数, 答案词数, 1) × 100)`，**多写会扣分** |
| 满分判定 | `is_perfect = (missing + wrong + spelling + extra) == 0` |
| 记录写入 | `add_listening_record()` 同一事务内写 `listening_records` + upsert `listening_mistakes` |
| 错题规则 | 非满分 → 新增或 `review_count+1` 并 `mastered=0`；同题答对 → `mastered=1` 移出待复习 |
| Coach 联动 | `coach_data._assess_listening()` 读真实成绩；`coach_service.build_review_queue()` 增加「听力」类型条目（最多 10 条） |
| 不做的事 | 不接 ASR、不评分发音、不做语音识别；不改原 6 个知识库；不改造句/口语/周报原口径 |

---

## 2. 页面入口与接口（代码实际路由）

### 2.1 页面

| 路径 | 类型 | 说明 |
|---|---|---|
| `/login` | 公开 | 登录页 |
| `/listening` | **私人**（未登录 302 → `/login?next=%2Flistening`） | 听力训练主页面 |
| `/app`、`/dialogue`、`/coach` | 私人 | 造句 / 口语 / 教练，三个页面顶部导航均已包含「🎧 听力训练」链接（已在 `index.html`、`dialogue.html`、`coach.html` 中实际确认） |

### 2.2 接口

| 方法 | 路径 | 未登录 | 说明 |
|---|---|---|---|
| GET | `/api/listening/quiz?focus=&count=` | 401 | 组卷，**不返回原文/翻译/训练点** |
| GET | `/api/listening/audio?qid=&rate=` | 401 | 返回 wav（`audio/wav`，`Cache-Control: private, max-age=3600`）；未知题 404、非法 rate 400、路径穿越 403/404 |
| POST | `/api/listening/submit` | 401 | 需 CSRF；写成绩 + 错题 |
| GET | `/api/listening/history?limit=` | 401 | `limit` 1–100 |
| GET | `/api/listening/mistakes?limit=` | 401 | 只列待复习；`limit` 1–200 |
| POST | `/api/listening/review` | 401 | 需 CSRF；标记已掌握 |

参数边界（来自代码）：`answer` 最长 1000 字符；`plays` 为 0–999 整数；`rate ∈ {normal, slow, mixed}`；`qid` 最长 32。

---

## 3. 操作流程（与页面实际元素对应）

1. 启动服务 → 浏览器打开 `http://localhost:8000` → 登录（`/login`）。
2. 进入 `/listening`（或从造句/口语/教练页点「🎧 听力训练」）。
3. 顶部 5 个题型标签：`综合（5 句）` / `弱读` / `连读` / `重音` / `错题复习`。
4. 播放区三个按钮：`▶ 播放常速（170）`、`🐢 慢速播放（120）`、`🔁 重复播放`；状态栏显示「尚未播放 / 正在生成加载… / 正在播放 · 本句已播放 N 次 / 播放结束」。
5. 在文本框输入听到的英文 → 点 `提交对照` 或 `Ctrl + Enter` / `Cmd + Enter`。
6. 结果卡显示：得分（含「原文 N 词，你写了 M 词」）、五类计数 chips、逐词对照（每个词带文字小标签，悬停看说明）、原文、中文、本句训练点、是否已加入复习队列。
7. 点 `下一句` 推进；**第 5 句提交后，按钮文案变为「本轮完成 · 换一组新题」**，点击即换新一组（同时回到页面顶部）。
8. 「本轮成绩单」卡片汇总本轮每句得分与平均分。
9. 展开 `📚 历史记录与听力错题本`：最近 10 条记录 + 统计（累计次数/平均分/满分次数）+ 待复习错题（可点 `标记已掌握`）。

---

## 4. 每项功能的验收方法（供 P3–P8 使用）

> 下表的「观察点」是可被用户直接看到的现象；「判定依据」指代码中对应的真实行为。

| # | 验收项 | 操作方法 | 判定依据 / 观察点 |
|---|---|---|---|
| A1 | 音频生成与播放 | 第 1 句点「播放常速」 | 状态栏先出现「正在生成 / 加载…（首次约 1 秒）」，随后「正在播放」且能听到英文；按钮在播放期间禁用 |
| A2 | 常速 vs 慢速 | 同一句先后播常速、慢速 | 两次都能播放；慢速明显更慢；`已播放 N 次` 递增 |
| A3 | 重复播放 | 播完后点「🔁 重复播放」 | 从头再播；计数继续递增（`repeat` 沿用上次语速） |
| A4 | 音频与题号对应 | 连续两句各播一次，对照提交后的原文 | 音频内容应与提交后显示的原文一致 |
| A5 | 空输入提交 | 不输入直接点「提交对照」 | 显示红色中文提示「请先输入你听到的内容再提交（只支持打字听写）」，不写库 |
| A6 | 全对判定 | 完整输入原文（大小写/标点可随意） | 得分 100、「✅ 全对！」、五类计数中 `正确` = 词数、其余 0、提示「全对，无需加入复习队列」 |
| A7 | 漏写判定 | 故意漏掉原文中的 `to` 之类的词 | `漏写` 计数 +1；功能词漏写时逐词卡片 note 提示「功能词常弱读，容易一带而过」 |
| A8 | 拼写错误判定 | 故意把某词字母打乱（如 `milk → mikl`） | 归入 `拼写错误（规则判断）`，颜色为黄色，词卡显示 `原文 → 你写的` |
| A9 | 疑似听错判定 | 用近音词替换（如 `can → ken`、`sheep → ship`） | 归入 `疑似听错（启发式判断）`，颜色红色；note 明确写「依据字母规则，不是语音识别」 |
| A10 | 多写判定 | 在正确句子后多加一个词（如多写 `now`） | `多写` 计数 +1，**分数低于 100**（分母取原文与答案词数较大者） |
| A11 | 成绩入库 | 提交后展开历史记录，并（可选）查库 | 历史新增一条：时间、题号、方向、得分、四类错误计数；统计的累计次数/平均分/满分次数同步变化 |
| A12 | 错题入库 | 故意答错 2 道以上 | 错题本出现对应原文、错因标签、错题词、复习次数；同题再错一次只保留一行且次数 +1 |
| A13 | 错题复习题型 | 点「错题复习」标签 | 优先出现待复习错题；无错题时页面显示「暂无待复习的听力错题，已为你安排新题。」；不足 5 句时显示补齐提示 |
| A14 | 答对移出复习 | 对已错的题再次提交且完全正确 | 提示「全对！这道题之前在错题本中，已标记为已掌握。」，错题本中该题消失 |
| A15 | 手动标记掌握 | 错题本中点「标记已掌握」 | 该条从待复习列表消失（按钮短暂显示「处理中…」） |
| A16 | 数据持久化 | 停止服务再启动，重新登录后看历史 | 之前的成绩与错题仍在（数据在 `study.db`，不是内存） |
| A17 | Coach 联动 | 进入 `/coach` 看听力能力与复习队列 | 有记录时显示真实完成次数/平均分/满分次数/错因分布；无记录时显示「尚未开展听力训练，暂无听写数据。」；复习队列出现「听力」条目，理由含精确错因标签 |
| A18 | 原有功能回归 | 造句、口语、教练、导出、退出登录各走一遍 | 均应正常；退出后访问 `/listening` 应 302 回登录页 |
| A19 | 安全机制 | 未登录直接访问 `/listening`；另可测试无 CSRF 提交 | 302 跳登录带 `next`；无 CSRF 的 POST 应 403 |
| A20 | 数据零改动（旧数据） | 启动前后核对（方法见 P1 追加节） | 五张旧表数据条数不变、6 个原知识库哈希不变、`audio/` 原有 10 个 `tts_*` 文件仍在 |

---

## 5. 已知限制（务必不要当成故障）

1. **不是语音识别**：不采集麦克风、不分析发音。「疑似听错（启发式判断）」只依据字母/近音规则给复习提示，边界个例可能把拼写近似的词判成「疑似听错」或反之。
2. **拼写 vs 疑似听错是规则判定**：`spelling` 依赖「字母骨架一致 / 差 1 字母且首字母相同」，不满足的替换一律进 `wrong`。
3. **`say` 的合成局限**：语调、重音、连读、弱读不如真人；重音题只能靠选句与文本提示（`stress_words`），系统**不能测量**你对重音的感知。
4. **多写扣分是设计行为**：分母取原文与答案词数较大者，多写不会满分。
5. **播放计数依赖浏览器媒体事件**：若浏览器静音或被系统策略阻止，`已播放 N 次` 可能不增加（自动化测试里该计数是用探针事件验证的，不是真实音频时钟）。
6. **题库仅 30 句**：每轮 5 句，`review` 与各方向都在 30 句范围内抽取，容易较快重复遇到相同句子；扩到 60 句需另行授权（且需同步改测试里的固定 30 断言）。
7. **`review` 补齐提示文案固定写「不足 5 句」**：即使请求 `count` 不是 5，提示文字仍是这句（措辞瑕疵，不影响功能）。
8. **首次播放需手动点击**：浏览器自动播放策略限制，无法自动播放。
9. **服务监听 `127.0.0.1`**：仅本机可访问，未做公网部署（按授权不做）。

---

## 6. 可能出现的问题与排查（代码依据）

| 现象 | 可能原因 | 处理 |
|---|---|---|
| `./start.sh` 直接退出，提示「尚未配置密码」 | **当前 `.env` 不存在**，`start.sh` 在 `OWNER_PASSWORD_HASH` 为空时 `exit 1` | 先 `python3 auth.py <密码>` 生成哈希，写入 `.env`（参考 `.env.example`）；这是启动前必须完成的一步 |
| 打开 `/listening` 跳登录页 | 未登录 / 会话过期 | 重新登录（会带 `next` 回到听力页）；反复跳转时检查浏览器是否禁用 Cookie |
| 点播放报「播放失败：…」 | `say`/`afconvert` 不可用、磁盘问题、会话过期（401 → 「登录已过期，请重新登录」） | 终端验证 `say -v Samantha "test"`；看页面红色错误文字 |
| 首句播放约 1 秒才出声 | 首次需实时合成 wav | 正常；第二次起命中缓存 |
| 「拼写错误」但自己觉得没错 | 规则只看字母 | 展开原文对照，按规则解释判断依据 |
| 错题本里没有刚才答错的题 | 该题后来答对过（自动 `mastered=1`），或已手动标记掌握 | 属预期 |
| 历史/错题空着 | 会话未登录或连的不是同一个库 | 确认地址为 `http://localhost:8000`，且未改动 `study.db` |
| 音频目录变大 | 缓存累积 | `python3 voice_service.py --cleanup`（输出含 `listening` 子字段） |

---

## 7. 现有自动化测试结果（引用真实 JSON，不是重新跑出来的）

从 `tests/results/*.json` 直接读取 `passed/total` 字段：

| 结果文件 | passed / total |
|---|---|
| `unit_listening_v11.json` | 30 / 30 |
| `listening_v11_e2e.json` | 37 / 37 |
| `browser_check_listening_v11.json` | 10 / 10 |
| `unit_rules_v101.json` | 58 / 58 |
| `db_fault_injection_v101.json` | 7 / 7 |
| `regression_v101.json` | 123 / 123 |
| `security_hardening_v11.json` | 67 / 67 |
| `browser_check_v101.json` | 20 / 20 |
| `browser_check_v11.json` | 14 / 14 |
| **合计** | **366 / 366** |

> 说明：以上是**开发阶段的自动化结果**，不代表真实用户体验已通过；本轮 P0 未重跑任何测试。

---

## 8. 关键事实核对（P0 实测命令结果）

| 项目 | 实测值 |
|---|---|
| `Sentence_Agent/study.db` | 存在，28672 字节，SHA256 `a900a8f8b9e76d5c8c0e95f86265a9c02bc05579e4445fd0eebcfa20128a8850` |
| 真实库表 | 仅 5 张旧表（`practice_records` / `error_bank` / `dialogue_sessions` / `dialogue_turns` / `weak_points`），**无听力表** |
| 真实库记录数 | 五张表均 **0 条** |
| `audio/` 目录 | 10 个 `tts_*` 文件，**无 `listening/` 子目录** |
| 备份 `backups/20261225_v11_listening_start/` | `study.db`（哈希与现库一致）+ `data/` 6 个 JSON + `SHA256SUMS.txt` + `backup_meta.json`，清单中 6 个 JSON 哈希与当前 `English_Agent/data` 完全一致 |
| `listening.json` | 当前库中唯一「备份里没有」的知识库文件（SHA256 `5629a201…`），30 句 |
| `.env` | **不存在**（需先配置才能启动） |
| 端口 8000 | 当前无监听 |

---

## 9. 文档 / 代码一致性核对结果（发现的差异，先记录不修改）

| # | 差异 | 位置 | 影响 | 建议 |
|---|---|---|---|---|
| C1 | 用户手册写测试环境 `Python 3.14.7`，当前实际运行 `python3 -V` = **3.9.6** | `LISTENING_AGENT_TEST_REPORT.md` §2；本机环境 | 低（代码已在本机 3.9.6 下编译通过） | ✅ **第一阶段已修正**：测试报告 §2 改为 3.9.6 并注明原文误写 |
| C2 | 手册 §3.5 提到「再来一轮」与「换一组新题」两个按钮，实际 UI 中没有这两个独立按钮：第 5 句提交后 `下一句` 按钮文案变为「本轮完成 · 换一组新题」，`重新组卷` 按钮只在「暂无可用题目」空态出现 | `static/listening.js:364`、`static/listening.html:43` | 低（功能等价，文案不同） | 记录到验收日志；如需修文案，待单独授权 |
| C3 | Coach 每日计划里听力项仍写着「打开听力训练（**待开发**，当前建议听 AI 口语回答做跟读）」，`_focus_for` 也写「听 AI 回答后复述」 | `coach_service.py:160`、`coach_service.py:178` | 低（文案过期，听力早已可用） | ⏸ **按授权保留待处理**（不改 Coach 代码），登记于 §17 |
| C4 | `build_quiz` 的 review 补齐提示固定为「待复习错题不足 5 句」，与请求 `count` 无关 | `listening_service.py`（review 分支） | 极低 | ⏸ **按授权保留待处理**（不改听力业务逻辑），登记于 §17 |
| C5 | `.env` 缺失会导致 `start.sh` 直接退出，但手册把启动写成一步到位 | `start.sh:19-29`、`LISTENING_AGENT_USER_MANUAL.md` §2.1 | 中（会挡住 P3 启动） | ✅ **第一阶段已补文档**：手册 §2.1 增前置条件段；新建 `LISTENING_QUICK_START.md` 第 2 节给出配置步骤。**`.env` 本身仍需用户本人在终端创建（未创建）** |

---

## 10. 用户需要重点观察的地方（本轮验收的主观部分）

代码与自动化测试无法替代的体验点，请在 P4–P8 重点记录：

1. **音频自然度**：常速 170 是否偏快/偏慢；慢速 120 是否足以分辨弱读与连读；`say` 的语调是否影响理解。
2. **难度是否匹配**：30 句整体对你是否太简单/太难；`difficulty 1–3` 的分布与你的感受是否一致。
3. **判定是否服人**：故意犯错时，五类标签给你的解释是否「看得懂、有帮助」；有没有出现「明明写对了却判错」或「明显错了却满分」。
4. **弱读/连读/重音训练点提示是否有用**：`本句训练点` 里的说明是不是你真正需要的。
5. **流程顺畅度**：播放→输入→提交→下一句→本轮成绩单，是否有卡顿、误触、状态不同步（例如播放中切题型、切题、重复点提交）。
6. **长期可用性**：30 句是否很快刷完；是否会想反复打开这个页面。

---

## 11. 本阶段「未验证」清单（如实标注）

| 项目 | 原因 |
|---|---|
| 真实启动服务 | P0 明确禁止启动 |
| 真实 `study.db` 首次加表行为 | 未启动，故真实库仍为 5 表 0 条（这是零改动证据，不是故障） |
| 真实浏览器点击一次完整流程 | 仅验证页面元素与 JS 逻辑，未跑真实交互 |
| 音频实际听感与音质 | 无法由自动化断言替代 |
| Coach 页面听力条目的视觉呈现 | 仅确认后端字段与路由 |
| 移动端 / 多设备 | 未在验收范围内 |
| 公网 HTTPS / Cloudflare Tunnel | 按授权不做 |

---

## 12. 后续阶段

- ✅ 第一阶段（启动前准备）已完成：本文件追加 §13–§17；新建 `docs/LISTENING_QUICK_START.md`；产出 `docs/LISTENING_ACCEPTANCE_PREPARATION_REPORT.md`。
- ⬜ 尚未开始：首次启动与真实库初始化（需用户明确确认后才做）。
- ⬜ 验收记录将在首次真人验收时写入 `docs/LISTENING_ACCEPTANCE_LOG.md`。

---

## 13. 启动前检查清单

> 全部为 2026-12-25 第一阶段实测结果，不是推测。

| # | 检查项 | 实测结果 | 结论 |
|---|---|---|---|
| 1 | 旧备份 `backups/20261225_v11_listening_start/` 存在且可核验 | 目录含 `study.db`、`data/`（6 个原知识库）、`SHA256SUMS.txt`、`backup_meta.json`；`shasum -a 256 -c SHA256SUMS.txt` **7 项全 OK** | ✅ |
| 2 | 旧备份 `study.db` 与当前真实库一致 | 均为 `a900a8f8…38fd98` | ✅ |
| 3 | 旧备份 6 个原知识库与当前 `English_Agent/data` 一致 | 6 个 SHA256 逐一相同 | ✅ |
| 4 | 新增启动前备份 | `backups/20261225_225404_v11_prelaunch/`：`study.db` + `data/`（**7 个** JSON，含 `listening.json`）+ `SHA256SUMS.txt` + `backup_meta.json`；自校验 8 项全 OK | ✅ |
| 5 | 真实 `study.db` 状态 | 28672 字节，SHA256 `a900a8f8…38fd98`；5 张旧表全 0 条；`integrity_check = ok`；`journal_mode = wal` | ✅ 未改动 |
| 6 | `.env` 是否存在 | **不存在** | ⚠️ 必须先由用户本机创建（步骤见 `LISTENING_QUICK_START.md` §2） |
| 7 | 密码哈希生成工具 | `Sentence_Agent/auth.py` 支持 `python3 auth.py '<密码>'` 输出 `salt$hash`；PBKDF2-HMAC-SHA256 / 200000 次迭代；明文不落盘 | ✅ 可用 |
| 8 | 服务进程 / 端口 | 无 `python3 server.py` 进程；8000 端口无监听 | ✅ 干净 |
| 9 | 系统依赖 | `/usr/bin/say`、`/usr/bin/afconvert` 存在；`say -v ?` 含 `Samantha` | ✅ |
| 10 | Python 版本 | `which -a python3` 只有 `/usr/bin/python3` = **3.9.6**（无 Homebrew/其它解释器） | ✅ 与修正后文档一致 |
| 11 | 真实 `audio/` | 10 个 `tts_*` 旧文件，无 `listening/` 子目录 | ✅ 未改动 |
| 12 | `start.sh` 可执行 | 权限 `-rwxr-xr-x` | ✅ |

---

## 14. 数据库变化说明（含 `/tmp` 副本迁移实测）

### 14.1 启动时会发生什么

`database._init_schema()` 在**首次建立连接时**执行（`_ensure_schema` 进程内只跑一次）：

1. `PRAGMA journal_mode=WAL` —— **仅当当前不是 wal 才切换**；本机真实库**已是 wal**，因此不会因模式切换改哈希。
2. `CREATE TABLE IF NOT EXISTS listening_records …`、`CREATE TABLE IF NOT EXISTS listening_mistakes …` —— 幂等，只加表不改旧表。
3. 旧表（`practice_records` / `error_bank` / `dialogue_sessions` / `dialogue_turns` / `weak_points`）结构与数据不动；`sqlite_sequence` 不动。

注意：DDL 只在遇到第一个数据库操作时执行。仅打开首页/登录页（`/`、`/login`、`/api/health`）**不会**触库；`/app`、`/coach`、`/listening` 与 `/api/*` 私接口会。

### 14.2 副本实测（`/tmp/ea_mig_sim`，真实库未参与）

| 项目 | 迁移前 | 迁移后 |
|---|---|---|
| 表清单 | 5 张旧表 + `sqlite_sequence` | 5 张旧表 + **2 张听力表** + `sqlite_sequence` |
| 5 张旧表记录数 | 全 0 | 全 0 |
| `sqlite_sequence` 行数 | 5 | **5**（CREATE 不会新增行，已单独验证） |
| `journal_mode` | wal | wal |
| `integrity_check` | — | **ok** |
| `study.db` SHA256 | `a900a8f8b9e76d5c…` | `494388af009f31d5…`（**预期变化**） |

结论：**哈希变化 = 加了两张表，数据条数不变**。可以用 `SHA256SUMS.txt` 之外的记录数/表清单核对来确认「不是数据丢失」。

### 14.3 旁文件（`study.db-wal` / `study.db-shm`）

- 真实目录当前已有 `study.db-shm`（32768 字节）与 `study.db-wal`（0 字节），是 WAL 工作文件，**主库哈希不受影响**（仍为 `a900a8f8…`）。
- 服务运行期间**不要删除**这两个文件。
- 只需只读查看时，`sqlite3` 打开也会重新生成它们（第一阶段核对时即如此），属正常现象。

---

## 15. 备份恢复方法

### 15.1 现有可用备份

| 备份目录 | `study.db` | 知识库 JSON 数 | 含 `listening.json` | 含校验清单 |
|---|---|---|---|---|
| `20261225_204409` | 有 | 6 | ❌ | ❌ |
| `20261225_205621` | 有 | 6 | ❌ | ❌ |
| `20261225_210854` | 有 | 6 | ❌ | ✅ |
| `20261225_v11_start` | 有 | 6 | ❌ | ✅ |
| `20261225_v11_listening_start` | 有 | 6 | ❌ | ✅ |
| **`20261225_225404_v11_prelaunch`（本次新建）** | 有 | **7** | ✅ | ✅ |

### 15.2 恢复方式一：手工复制（最保险，推荐）

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习"
B=backups/20261225_225404_v11_prelaunch

# 0) 先确认没有服务在跑
lsof -nP -iTCP:8000 -sTCP:LISTEN      # 应无输出

# 1) 恢复数据库（同时清掉 WAL 旁文件，避免旧日志被回放）
cp -p "$B/study.db" Sentence_Agent/study.db
rm -f Sentence_Agent/study.db-wal Sentence_Agent/study.db-shm

# 2) 只恢复原 6 个知识库（不动 listening.json）
cp -p "$B/data"/*.json English_Agent/data/

# 3) 校验
shasum -a 256 Sentence_Agent/study.db     # 应为 a900a8f8…38fd98
(cd "$B" && shasum -a 256 -c SHA256SUMS.txt)
```

### 15.3 恢复方式二：`backup.py --restore`（**有风险，慎用**）

```bash
cd ".../Sentence_Agent"
python3 backup.py --list
python3 backup.py --restore 20261225_225404_v11_prelaunch
```

**已知风险（代码核对）**：`restore()` 对知识库执行 `shutil.rmtree(KB_DATA_DIR)` 再 `copytree`。
- 从**新备份**恢复：`data/` 里有 7 个 JSON，`listening.json` 会被覆盖为同一份，无损。
- 从**旧备份**（任何 `listening.json` 为 ❌ 的目录）恢复：整个 `English_Agent/data/` 会被删除重建为 6 个 JSON，**`listening.json` 会消失**，听力模块随即报「题库为空或读取失败」。
- `restore()` 也**不处理** `study.db-wal` / `study.db-shm`。

因此：**恢复请优先用 §15.2 手工复制**；若必须用 `backup.py`，只恢复到新备份，并在恢复后确认 `English_Agent/data/listening.json` 仍在。

### 15.4 回滚后要重新核对的三件事

1. `shasum -a 256 Sentence_Agent/study.db` = `a900a8f8b9e76d5c8c0e95f86265a9c02bc05579e4445fd0eebcfa20128a8850`
2. `sqlite3 Sentence_Agent/study.db ".tables"` 只剩 5 张旧表（无 `listening_records` / `listening_mistakes`）
3. `ls English_Agent/data/` 仍有 7 个 JSON，其中 `listening.json` 的 SHA256 = `5629a201…`

---

## 16. 服务停止方法

| 场景 | 做法 |
|---|---|
| 前台运行（用 `./start.sh` 起的） | 在**那个终端窗口**按 `Ctrl + C`，终端打印「已停止。」 |
| 终端已关闭、端口仍占用 | `lsof -nP -iTCP:8000 -sTCP:LISTEN` 查 PID → `kill <PID>`；仍不退则 `kill -9 <PID>` |
| 停完确认 | 端口无监听；`study.db` 主库哈希应仍为迁移后的值（不会因停止而回退） |
| 旁文件 | 正常停止后 `study.db-wal` 变空或消失；确认无进程占用后可 `rm -f` 清理 |

> 停止服务**不会**删除任何学习记录。会话（登录态）存在内存里，重启后需要重新登录（K-20 既有设计）。

---

## 17. 待处理问题清单（第一阶段登记，按授权未修）

| # | 问题 | 位置 | 级别 | 状态 |
|---|---|---|---|---|
| C3 | Coach 每日计划听力项仍写「待开发，当前建议听 AI 口语回答做跟读」；`_focus_for` 写「听 AI 回答后复述」 | `coach_service.py:160`、`coach_service.py:178` | P3 文案 | ⏸ 保留待处理（不改 Coach 代码） |
| C4 | `build_quiz` 的 review 补齐提示固定「待复习错题不足 5 句」，与请求 `count` 无关 | `listening_service.py`（review 分支） | P3 文案 | ⏸ 保留待处理（不改听力业务逻辑） |
| N1 | **`.gitignore` 位置在 `Sentence_Agent/` 内部**，若在项目根 `git init`，根级 `backups/`、`English_Agent/` 不受它约束 | `Sentence_Agent/.gitignore` | 中（未来纳管风险） | 未做 git init；纳管时需在根目录补 `.gitignore` |
| N2 | `.gitignore` 只写了 `study.db` / `*.db`，**未覆盖 `*.db-wal` / `*.db-shm`** | `Sentence_Agent/.gitignore` | 低 | 纳管时一并补 |
| N3 | 真实目录现有 `study.db-shm`（32768B）/ `study.db-wal`（0B） | `Sentence_Agent/` | 信息 | 正常 WAL 工作文件，无需处理 |
| C1 | Python 版本文档与实际不一致 | `LISTENING_AGENT_TEST_REPORT.md` §2 | 低 | ✅ 已修正为 3.9.6 |
| C2 | 手册「再来一轮 / 换一组新题」按钮描述与实际 UI 不符 | `LISTENING_AGENT_USER_MANUAL.md` §3.1/§3.5、`LISTENING_AGENT_DESIGN.md` §流程第 8 条 | 低 | ✅ 已修正 |
| C5 | `.env` 缺失导致 `start.sh` 直接退出 | `start.sh:19-29` | 中 | ✅ 文档已补前置条件；**`.env` 仍需用户本人创建** |
