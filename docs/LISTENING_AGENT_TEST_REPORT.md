# English Agent Listening Agent V1.0 测试报告（LISTENING_AGENT_TEST_REPORT）

> 测试日期：2026-12-25（最终一轮结果时间 22:23–22:24）
> 被测版本：Listening Agent V1.0（V1.1 阶段，用户授权开发；三点调整已落实）
> 结论：**9 个测试套件、366 条用例全部通过（366/366，0 失败）**；真实 `study.db`、原有 6 个知识库与真实 `audio/` 在开发/测试前后哈希一致，未被测试或开发修改。
> 测试原则：全部实际执行；测试环境为 `/tmp` 独立临时副本 + 随机端口的独立服务进程，**不使用真实数据库做写入或破坏性测试**。

---

## 1. 测试总账

| # | 套件 | 结果 | 结果文件 / 日志（`tests/results/`） | 测试对象 |
|---|---|---|---|---|
| 1 | `tests/unit_listening_v11.py` | **30 / 30** | `unit_listening_v11.json` / `.log` | 比对、标签、归一化、题库、组卷、音频缓存与清理、事务回滚、Coach 口径 |
| 2 | `tests/listening_v11_e2e.py` | **37 / 37** | `listening_v11_e2e.json` / `.log` | 真实 HTTP 端到端：鉴权、CSRF、接口、并发、故障注入、重启持久化、数据隔离 |
| 3 | `tests/browser_check_listening_v11.py` | **10 / 10** | `browser_check_listening_v11.json` / `.log` | Chrome 159 headless 真浏览器 + 页面探针 |
| 4 | `tests/unit_rules_v101.py` | **58 / 58** | `unit_rules_v101_after_listening.log` | V1.0.1 规则/修复回归 |
| 5 | `tests/db_fault_injection_v101.py` | **7 / 7** | `db_fault_injection_v101_after_listening.log`、`db_fault_injection_v101.json` | K-02 数据库故障注入（独立临时副本） |
| 6 | `tests/regression_v101.py` | **123 / 123** | `regression_v101_after_listening.log` | V1.0.1 全量端到端回归 |
| 7 | `tests/security_hardening_v11.py` | **67 / 67** | `security_hardening_v11_after_listening.log` | K-11 / K-12 / K-14 安全收尾回归 |
| 8 | `tests/browser_check_v101.py` | **20 / 20** | `browser_check_v101_after_listening.log` | 旧页面 Chrome 回归 |
| 9 | `tests/browser_check_v11.py` | **14 / 14** | `browser_check_v11_after_listening.log` | 安全头 / CSP Chrome 回归 |
| | **合计** | **366 / 366** | | **0 失败** |

> 修复过程中曾出现 1 次失败：`security_hardening_v11.py` 的 K14-U14 因 `voice_service.py --cleanup` 输出新增 `"listening"` 字段、旧断言只允许固定键集合而失败（66/67）。修复方式：保留顶层 `deleted/freed_bytes/skipped/errors` 不变，仅追加 `listening` 子对象，并在该测试中兼容新字段；随后 **67/67** 通过。未放宽任何安全断言。

---

## 2. 测试环境与方法

| 项目 | 内容 |
|---|---|
| 系统 | macOS（本机，Bash） |
| Python | **3.9.6**（本机实际版本；原文误写 3.14.7，2026-12-25 第一阶段核对修正。本机 `which -a python3` 只有 `/usr/bin/python3` = 3.9.6，测试实际在该版本下执行） |
| 浏览器 | Google Chrome 159，headless 模式，独立临时 `--user-data-dir` |
| 服务 | 每套测试在 `/tmp/ea_*` 复制项目（排除 `study.db*`、`audio/`、`__pycache__`、`*.log`、`api_usage.json`），创建全新临时 `study.db`（由代码 `_init_schema()` 初始化），随机空闲端口启动 `server.py` |
| 认证 | 测试账号 `admin`，测试密码哈希通过环境变量注入临时实例（非真实凭据） |
| 音频 | 真实调用系统 `say` / `afconvert` 生成 wav 到临时副本的 `audio/listening/`；真实 `audio/` 不被触碰 |
| 真实数据隔离 | 测试前后计算真实 `study.db`、7 个知识库 JSON（原 6 个 + 新增 `listening.json`）与 `audio/` 文件列表哈希，写入结果 JSON `real_before` / `real_after` 并断言相等（E2E-37） |
| 浏览器说明 | Chrome headless 使用 `--virtual-time-budget` 时不推进媒体时钟，因此页面探针在 `<audio>` 上派发 `playing` / `ended` 事件来验证播放计数、按钮解锁与结果渲染；**wav 本身的有效性（RIFF 头、慢速时长大于常速、缓存文件数）由 E2E-12/13 与 LU-17/18 独立验证**，不把模拟事件当作真实播放证据 |

---

## 3. 单元测试 `unit_listening_v11.py`（30/30）

| 编号 | 用例 | 结果 |
|---|---|---|
| LU-01 | 五类标签文案精确（`正确` / `拼写错误（规则判断）` / `疑似听错（启发式判断）` / `漏写` / `多写`；标签本身不含「语音识别」字样） | ✅ |
| LU-02 | 大小写/句号忽略，全对 100 分 | ✅ |
| LU-03 | 漏写 `to`：`missing=1`，得分 86（6/7） | ✅ |
| LU-04 | `sheep` / `ship` 元音不同 → 疑似听错（启发式判断），不是拼写错误 | ✅ |
| LU-05 | `milk` / `mikl` 字母重排 → 拼写错误（规则判断） | ✅ |
| LU-06 | 多写 `ok`：`extra=1`，得分 86（6/7，多写扣分） | ✅ |
| LU-07 | 缩写等价：`didn't = did not = didnt`、`I'll = I will`，均全对 | ✅ |
| LU-08 | 数字等价：`eight thirty = 8:30`、`six = 6` | ✅ |
| LU-09 | 空答案 / 纯中文答案被明确拒绝（`ValueError` 中文提示） | ✅ |
| LU-10 | 混合答案自洽：词数守恒 / 得分公式 / `is_perfect` 一致 | ✅ |
| LU-11 | 比对结果 `items` 每项带中文 `label`，类型均在五类内 | ✅ |
| LU-12 | 题库首期 30 句：弱读/连读/重音各 10 句，字段完整且无重复 | ✅ |
| LU-13 | 组卷：默认 5 句且不返回原文/翻译/训练点 | ✅ |
| LU-14 | 分方向组卷：`weak_form` / `linking` / `stress` 各 5 句且方向正确 | ✅ |
| LU-15 | 非法 `focus` / `count` 被拒绝且为中文错误提示 | ✅ |
| LU-16 | 错题复习无错题时：回退新题 5 句并明确提示 | ✅ |
| LU-17 | 听力音频生成 wav：常速 170 与慢速 120，存放在 `audio/listening/` 内容寻址命名 | ✅ |
| LU-18 | 音频缓存命中：同文本同语速复用同一文件与内容（不重复生成） | ✅ |
| LU-19 | K-14 `cleanup_audio()` 不误删 `audio/listening/` 下的听力缓存 | ✅ |
| LU-20 | `cleanup_listening_cache` 跳过活动文件，同时正常清理过期缓存 | ✅ |
| LU-21 | 解除活动后 TTL=0 正常清理，且无 tmp 残留 | ✅ |
| LU-22 | `cleanup_listening_cache` 总量上限：超限时按最旧优先删除 | ✅ |
| LU-23 | `cleanup_listening_cache` 不递归子目录、不删非 `listen_` 文件 | ✅ |
| LU-24 | 新增两张听力表已创建（旧表保留） | ✅ |
| LU-25 | 同题重复答错：成绩新增 2 条，错题表仅 1 行且 `review_count` 递增 | ✅ |
| LU-26 | 同题答对后：错题自动移出待复习（`mastered=1`） | ✅ |
| LU-27 | 错题写入异常（INSERT 后 `TypeError`）：整笔事务回滚（无残留），异常后仍可继续正常写入 | ✅ |
| LU-28 | Coach 听力评估读取真实 `listening_records`：样本数/平均分与库一致 | ✅ |
| LU-29 | Coach 听力评估空库：如实返回样本不足 + 原文案（不虚构数据） | ✅ |
| LU-30 | Coach 复习队列：无待复习听力错题时不出现听力条目 | ✅ |

**关键实测数值**：漏写 `to`（`I want go to the store`）= 86 分；多写 `now`（7/8）= 88 分；`can → ken` = 83 分；拼写 `six → sixx` = 86 分；全对 100 分。

---

## 4. 端到端测试 `listening_v11_e2e.py`（37/37）

运行时间：2026-12-25 22:24:00。全部通过 Python `urllib` 对临时实例发真实 HTTP 请求。

| 编号 | 用例 | 结果 |
|---|---|---|
| E2E-01 | 未登录访问 `/listening` → 302 登录页（带 `next=%2Flistening`），听力 API → 401 | ✅ |
| E2E-02 | 全部听力私人 API 未登录均 401（含音频/历史/错题/提交/复习） | ✅ |
| E2E-03 | 登录成功并拿到 `session` + `csrf` | ✅ |
| E2E-04 | 登录后 `/listening` 返回 200 HTML，无内联脚本/内联事件（CSP 合规） | ✅ |
| E2E-05 | 登录后 `/api/auth/status` 返回 `authenticated=true` | ✅ |
| E2E-06 | 静态资源 `listening.js` / `listening.css` 200 且类型正确 | ✅ |
| E2E-07 | 造句/口语/教练三个页面导航均新增「听力训练」入口且保留退出登录 | ✅ |
| E2E-08 | 默认组卷：5 句综合题，不返回原文/翻译/训练点 | ✅ |
| E2E-09 | 分方向组卷：弱读/连读/重音各 5 句且方向正确；`count=3` 生效 | ✅ |
| E2E-10 | 组卷非法参数：全部 400 且中文错误提示 | ✅ |
| E2E-11 | 错题复习（暂无错题）：回退 5 句新题并明确提示 | ✅ |
| E2E-12 | 常速音频 L001：200 `audio/wav`，RIFF 头，安全响应头齐全 | ✅ |
| E2E-13 | 慢速音频 120 可播放且比常速长；缓存 2 个文件，重复请求命中缓存 | ✅ |
| E2E-14 | 音频参数校验：未知题 404 / 非法 rate 400 / 缺 qid 400 / 路径穿越 404，均中文提示且无垃圾文件 | ✅ |
| E2E-15 | 全对提交 L001：100 分、`is_perfect`、五类标签文案精确、不加入错题 | ✅ |
| E2E-16 | 漏写 `to` 提交：86 分、`missing=1`、标签「漏写」、自动加入复习队列 | ✅ |
| E2E-17 | 疑似听错（启发式判断）：`can → ken` 归入 `wrong`，83 分 | ✅ |
| E2E-18 | 拼写错误（规则判断）：`six → sixx` 归入 `spelling`，86 分 | ✅ |
| E2E-19 | 多写 `now`：`extra=1`、88 分（7/8，多写扣分）、标签「多写」 | ✅ |
| E2E-20 | 提交非法字段/非法输入全部明确中文错误（400/404），数据库无新增记录 | ✅ |
| E2E-21 | CSRF 拦截：无令牌 / 伪造令牌提交听力答案均 403，不写库 | ✅ |
| E2E-22 | 同题再答错累加复习次数；答对后自动移出待复习；错题表仍只 1 行 | ✅ |
| E2E-23 | 标记已掌握：L002 移出待复习；非法 `mistake_id` 400/404；无 CSRF 403 | ✅ |
| E2E-24 | 错题复习接口校验：非法 body 400/404 中文提示，无 CSRF 403 | ✅ |
| E2E-25 | 历史记录：倒序、条数与统计（`total` / `avg_score` / `perfect_count`）与数据库一致 | ✅ |
| E2E-26 | 错题本：只列待复习、JSON 字段已解析，错因含五类精确标签 | ✅ |
| E2E-27 | 历史/错题 `limit` 非法 → 400 中文提示 | ✅ |
| E2E-28 | Coach 听力能力：读取真实 `listening_records`（样本 7、平均分 89.9、全对 2 次） | ✅ |
| E2E-29 | Coach 复习队列接入听力错题：包含 L003/L005 原文与精确错因标签 | ✅ |
| E2E-30 | Coach summary / weekly / export 正常 200，导出报告包含听力评估（真实数据） | ✅ |
| E2E-31 | 并发 6 次提交全部 200 且无锁死；并发 4 次合成同一音频只生成 1 个缓存文件 | ✅ |
| E2E-32 | 数据库故障注入：约束错误 / 事务中途异常均回滚 + 连接关闭，随后可立即写入且无残留 | ✅ |
| E2E-33 | 故障注入后通过 API 继续正常写入（L006 全对 100 分） | ✅ |
| E2E-34 | 服务重启后重新登录：听力历史统计与记录持久化，`/listening` 仍可访问 | ✅ |
| E2E-35 | 退出登录后 `/listening` → 302、API → 401；重新登录后组卷恢复 200 | ✅ |
| E2E-36 | 临时库最终：听力记录 15 条 / 错题表 4 行 / `integrity_check=ok`，旧表保持 0 条 | ✅ |
| E2E-37 | 真实数据隔离：测试前后真实 `study.db` 与 7 个知识库 JSON 哈希完全一致，`audio` 文件列表未变 | ✅ |

### 4.1 故障注入与并发实测细节（E2E-31/32/33、LU-27）

- **故障注入 A（约束错误）**：向 `listening_records` 写入缺 `ref_text` 的 `NOT NULL` 违规数据 → 抛 `IntegrityError`，连接回滚并关闭；随后正常写入成功。
- **故障注入 B（事务中途异常）**：在成绩 INSERT 已执行、错题 upsert 阶段注入 `TypeError` → 整笔回滚，无残留行；随后使用同一数据库继续写入成功。
- **锁状态**：异常后立刻以 `BEGIN IMMEDIATE` 验证无写锁残留，并执行 `PRAGMA integrity_check` = `ok`。
- **通过 API 继续写入**：故障注入后提交 L006 全对 → 200、100 分，证明一次错误不会导致后续写入持续失败。
- **并发提交**：6 个并发提交全部 200，无 `database is locked`、无丢失。
- **并发音频合成**：4 个并发请求同一题同一语速 → 仅 1 个缓存 wav 生成，其余命中缓存。
- **沿用 K-02 机制**：`database.connection()` 上下文管理器统一 `commit/rollback/close`，听力写入与原有练习写入使用同一可靠事务封装，未用「加大超时」掩盖问题。

---

## 5. 浏览器测试 `browser_check_listening_v11.py`（10/10）

运行环境：Chrome 159 headless，独立临时 profile。测试时在临时副本的 `listening.html` 追加仅测试用的外部探针脚本（不进入真实 `static/`）。

| 编号 | 用例 | 结果 |
|---|---|---|
| LBR-01 | Chrome 通过同源外部脚本页面登录成功（拿到会话 Cookie） | ✅ |
| LBR-02 | 真实 Chrome 打开 `/listening`：5 句组卷加载完成，无 CSP 违规 / JS 错误 / 内联脚本 | ✅ |
| LBR-03 | 空输入提交：页面明确显示中文错误提示（不是静默失败） | ✅ |
| LBR-04 | 常速（170）与慢速（120）音频按钮在真实 Chrome 均触发加载与播放，播放计数递增（≥2） | ✅ |
| LBR-05 | 提交后对照结果：分数、五类中文标签计数、逐词着色、原文/中文/训练点齐全 | ✅ |
| LBR-06 | 答错后明确提示已加入复习队列，并出现在本轮成绩单、历史统计与错题本 | ✅ |
| LBR-07 | 浏览器会话内 `/api/coach/review` 已出现 1 条「听力」错题（与页面提交联动） | ✅ |
| LBR-08 | 下一句 → 第 `2/5` 句且结果区收起；切「连读」→ 连读题；切「错题复习」→ 优先复习并提示 | ✅ |
| LBR-09 | 浏览器重启后（新 Chrome 进程，同 profile）访问 `/listening`：登录态保持、组卷与历史正常、无 CSP 违规 | ✅ |
| LBR-10 | 浏览器内非法音频请求：返回 404 JSON 中文错误（不静默失败） | ✅ |

> 真实性说明：LBR-04 的播放计数由测试探针派发 `playing`/`ended` 事件验证（headless 虚拟时间不推进媒体时钟）；`<audio>` 元素实际加载了同源 `/api/listening/audio?...` 响应且无错误事件。真实 wav 时长/RIFF 校验见 E2E-12/13、LU-17。

---

## 6. 旧回归 6 套（289/289）

| 套件 | 结果 | 覆盖重点 |
|---|---|---|
| `unit_rules_v101.py` | 58/58 | 评分规则、CSRF、会话、错误提示、口语模板、P1 修复 |
| `db_fault_injection_v101.py` | 7/7 | K-02 约束错误/中途异常回滚、连接关闭、锁释放、之后仍可写、`integrity_check` |
| `regression_v101.py` | 123/123 | 登录/登出、造句、口语、教练、报告、导出、未登录 API、CSRF、XSS 等端到端 |
| `security_hardening_v11.py` | 67/67 | K-11 IP 信任/限流、K-12 安全响应头/CSP、K-14 TTS 清理（含新增听力缓存不误删、`--cleanup` 兼容） |
| `browser_check_v101.py` | 20/20 | 旧页面 Chrome 交互、新标签页、刷新、重启后会话、CSRF 等 |
| `browser_check_v11.py` | 14/14 | 安全头、CSP 拦截内联脚本/事件、页面零违规、浏览器检查 |

原有英语学习逻辑未改动：造句、口语、纠错、周报滚动 7 天口径、导出逻辑均保持原回归通过与测试前一致。

---

## 7. 数据保护与完整性核对

### 7.1 开发前备份

- 目录：`backups/20261225_v11_listening_start/`（2026-12-25 22:09:17）
- 内容：`study.db`、`data/`（6 个原知识库 JSON）、`SHA256SUMS.txt`、`backup_meta.json`
- `study.db` 稳定 SHA256：`a900a8f8b9e76d5c8c0e95f86265a9c02bc05579e4445fd0eebcfa20128a8850`（28672 字节；五张旧表均 0 条、`sqlite_sequence` 5 行、`integrity_check=ok`）
- 更早备份 `backups/20261225_v11_start/study.db`（`33f766e3…`）与本备份逻辑 dump 完全一致（已复制到 `/tmp` 对比 `iterdump()` 相等）。

### 7.2 知识库哈希（测试前后完全一致）

| 文件 | SHA256 |
|---|---|
| `dialogues.json` | `cdb061f20580d7e19faac251c8e67500e194745bf2dbf492997b2a054e3c8df5` |
| `difficult.json` | `0c56302133ff48769da2a154559d88c26c70f27eece0b98f8cc719ed3d0e580b` |
| `grammar.json` | `47a11c21960affb3c8b1d9ba16dbf27f6f7047ac41ab94a0411e0e88aa211d02` |
| `phrases.json` | `daeacd84c4f636ae89a023667e4cf9a5c6e3859e43f06b8b52745e745bf78e01` |
| `sentences.json` | `6e7561c161ba5aa392de0125526956bb72bd9f076aaa1790928e40fc51848e83` |
| `vocabulary.json` | `d7a6d8bebf22dff87653431623e6431ffabf991bdc75685c45a7dd67572cfe07` |
| `listening.json`（唯一新增） | `5629a20178c5a36af46d753f572fcffcb01cb76b27e9289315a3450f5a31e990`（14773 字节） |

### 7.3 测试结束后的真实数据状态（最终核对）

| 项目 | 结果 |
|---|---|
| 真实 `study.db` SHA256 | `a900a8f8b9e76d5c8c0e95f86265a9c02bc05579e4445fd0eebcfa20128a8850`（28672 字节，22:06 mtime，与备份一致） |
| 真实 `study.db` 附带文件 | 仅 `study.db` 单文件；临时 `-shm`/`-wal` 已 checkpoint 关闭并清理 |
| 真实库表与记录 | 仍为 5 张旧表（`practice_records` / `error_bank` / `dialogue_sessions` / `dialogue_turns` / `weak_points`），均 0 条；未新增听力表（**真实库从未被测试/开发打开**） |
| 逻辑一致性 | 复制到 `/tmp` 后的 `iterdump()` 与 `backups/20261225_v11_start/study.db` 完全一致 |
| E2E-37 测试前后对照 | `real_before == real_after`：`study.db` 哈希、7 个 JSON 哈希、`audio/` 文件列表（10 个旧 tts 文件，无 `listening/` 子目录）完全一致 |
| 真实 `static/` | 仅新增 `listening.html` / `listening.css` / `listening.js`，无测试探针残留 |
| 真实服务进程 | 端口 8000 无监听、无 `server.py` 残留进程（测试全部使用随机端口临时实例） |

> 说明：真实 `study.db` 仍处于「Listening 开发前」的 5 表状态，这是**零改动**的证据。用户验收后如启动新版站点，`_init_schema()` 会幂等 `CREATE TABLE IF NOT EXISTS` 新增 2 张空听力表（不改旧表、不清数据），届时 `study.db` 哈希会因 schema 变化而改变；回退方法：停止服务后用 `backups/20261225_v11_listening_start/study.db` 恢复。首次启动前建议再备份一次。

---

## 8. 需求—证据对照（验收清单）

| 验收要求 | 证据 | 结果 |
|---|---|---|
| 每轮 5 句、常速 170 / 慢速 120、仅打字听写不接 ASR | LU-13/17、E2E-08/09/12/13、LBR-04；`RATE_WPM={"normal":170,"slow":120}` | ✅ |
| 五类标签精确区分，不把启发式描述成语音识别 | LU-01/04/05/11、E2E-15~19/26、LBR-05；`TYPE_LABELS` 与前端一致 | ✅ |
| 听力错题接入 Coach 复习队列 | LU-28~30、E2E-28/29/30、LBR-07 | ✅ |
| 数据库异常后连接关闭、回滚、可继续写入 | LU-27、E2E-32/33、旧 `db_fault_injection_v101` 7/7 | ✅ |
| 并发写入与并发音频合成 | E2E-31（6 并发提交、4 并发合成） | ✅ |
| CSRF 拦截与未登录访问私人 API | E2E-01/02/21/23/24、LBR-09 | ✅ |
| 造句记录、错题记录、口语对话、学习报告不受影响 | `regression_v101` 123/123、`unit_rules_v101` 58/58、`browser_check_v101` 20/20 | ✅ |
| 安全收尾不回归 | `security_hardening_v11` 67/67、`browser_check_v11` 14/14 | ✅ |
| 题库首期 30 句（三方向各 10） | LU-12、题库 JSON `meta.size=30` | ✅ |
| 真实 `study.db` 与原有知识库零改动 | §7、E2E-37 | ✅ |
| 零付费、不买域名、不公网部署 | 全部使用系统自带工具与本地文件；无 cloudflared/域名/付费调用 | ✅ |
| 未开发 Dashboard | 本轮无 Dashboard 代码；仅更新设计文档 | ✅ |

---

## 9. 局限与如实说明

1. **不是语音识别**：本模块不分析用户发音；`疑似听错（启发式判断）` 仅依据字母/文本规则（辅音骨架、Soundex、词形差异）给复习提示，边界情况可能把拼写近似的词判为「疑似听错」或反之，页面始终给出原文对照与规则说明。
2. **浏览器播放事件为探针验证**：Chrome headless 虚拟时间不推进媒体时钟；真实音频文件有效性由 E2E/LU 验证，浏览器侧验证了元素加载、按钮解锁、计数逻辑、切题停止与无 JS/CSP 错误。
3. **重音合成限制**：`say` 不能精确控制句中重读，重音题依赖自然对比重音选句与文本提示，不声称能测量用户对重音的感知。
4. **题库 30 句**：按用户要求首期 30 句，`review`/`all` 抽取在 30 句范围内；扩至 60 句需用户实际使用后另行确认（单测/E2E 中固定 30 的断言需同步更新）。
5. **真实库首次启动**：会让真实 `study.db` 幂等加 2 张空表，文件哈希将改变（数据仍为 0 条）；本报告只对**当前未改动状态**负责，验收体验前请知悉并可先备份。

---

## 10. 结论

Listening Agent V1.0 全部功能已实现并通过 9 套、366 条真实执行测试；三点用户调整（五类精确标签、30 句首期题库、Dashboard 词汇口径仅改设计）均已落实；真实数据完整性核对通过；未进行公网部署、未新增付费服务、未开发 Dashboard。**暂停，等待用户验收。**