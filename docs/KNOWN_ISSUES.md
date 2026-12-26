# English Agent V1.0 — 已知问题清单（KNOWN_ISSUES）

> 记录日期：2026-12-25（交付验收）
> 说明：以下问题均在验收中**实际复现或经代码核对**，未列出未经验证的猜测。验收未修改任何业务代码，因此全部仍处于"待修复"状态。
> 级别定义：**P0** 阻断核心使用 / 数据风险；**P1** 严重影响体验或学习质量；**P2** 中低危或改进项。
> 统计：P0 × 2，P1 × 8，P2 × 16，共 26 项。

---

## V1.1 状态更新（2026-12-25，排在历史清单之前阅读）

> 本清单是 V1.0 验收时的历史快照（K-01~K-26 原文保留供追溯）。后续修复状态如下：

| 项目 | 状态 |
|---|---|
| K-01、K-02、K-03/K-04、K-05/K-06/K-07、P1 项（K-08/K-09/K-10/K-13/K-15/K-16/K-22 等） | ✅ V1.0.1 已修复并回归通过（见 `FIX_REPORT_V1.0.1.md`） |
| K-11 登录限流 IP 信任、K-12 安全响应头、K-14 TTS 临时文件清理 | ✅ V1.1 安全收尾已修复并实测（见 `SECURITY_HARDENING_REPORT.md`） |
| K-24 录音按钮占位 | 仍保留（ASR 未接入；Listening V1.0 只做打字听写，不录音） |
| K-17~K-21、K-23、K-25、K-26 | 仍保留（P2 / 低优先，未在本轮改动） |
| 听力模块 | ✅ V1.1 Listening Agent V1.0 已开发并测试通过（`/listening`、30 句题库、2 张听力表、Coach 接入）；仍不接 ASR |
| 学习仪表盘 | 📐 仅设计未开发（`LEARNING_DASHBOARD_DESIGN.md`），等待用户再次授权 |

### Listening Agent V1.0 已知边界（不是缺陷，但使用时需知悉）

| 编号 | 说明 |
|---|---|
| L-01 | 不做语音识别：不评发音、不用麦克风；"疑似听错（启发式判断）"只是字母/近音规则提示，不是 ASR，也不保证与真实听感一致 |
| L-02 | 得分分母为 `max(原文词数, 答案词数)`，多写会扣分（有意设计，避免多写仍满分） |
| L-03 | 题库首期 30 句（弱读/连读/重音各 10 句）；按用户要求实际使用后再扩到 60 句（扩题需同步更新单测/E2E 里固定 30 句的断言） |
| L-04 | 重音训练依赖自然对比重音句 + 文本提示，`say` 不能精确控制句中重读，不衡量用户发音 |
| L-05 | 真实 `study.db` 目前仍是旧 5 表（开发/测试未触碰）；**首次启动新版站点**会幂等新增 2 张空表，文件 SHA256 会因 schema 变化而改变（数据仍为空）；启动前建议备份 |
| L-06 | Chrome headless 的播放计数由测试探针派发 `playing/ended` 事件验证（虚拟时间不推进媒体时钟）；wav 有效性与时长由 E2E/LU 实测 |

---

## P0 — 阻断级

### K-01 防跨站令牌只存在标签页内存，新标签页/重开浏览器后所有提交失败且无法自救
- **位置**：`static/login.js`、`static/auth_helper.js`、`static/app.js`
- **现象**：登录后 `csrf_token` 只写入 `sessionStorage`（每个标签页独立、关闭即清）。新开标签页或关闭浏览器再打开（Cookie 仍有效，7 天）访问 `/app` 时，所有 POST 被服务端以 403 `invalid csrf token` 拒绝。
- **连锁问题**：
  1. `app.js` 的 `submit()` 不检查 HTTP 状态码，收到 `{"error":...}` 仍走"❌ 需要改进"渲染，用户看到一张几乎空白的反馈卡，以为系统坏了；
  2. `login.js` 打开 `/login` 时若检测到已登录会直接 `location.href='/'`，用户**无法重新登录**来取回 token；
  3. 因此只能手动清除站点 Cookie 才能恢复。
- **复现**：`curl -b session=<有效会话> -X POST /api/submit -d '{...}'`（不带 `X-CSRF-Token`）→ 403；正常浏览器流程为"登录 → 关闭 → 重开浏览器 → 进入 /app → 提交"。
- **证据**：UX4 实测 `GET /api/stats=200` 而 `POST /api/submit=403`；`auth_helper.js:16` 只在 `sessionStorage` 取 token，全项目仅 `login.js:43` 写入。
- **影响**：日常使用中每次新开标签页/重开浏览器都会踩到，属"核心功能不可用"。
- **建议修复**：① 增加 `GET /api/auth/csrf`（凭 Cookie 返回当前会话 token），`auth_helper.js` 初始化时若 `sessionStorage` 为空先拉取；或改成双提交 Cookie（非 HttpOnly 的 `csrf` Cookie + 请求头比对）；② `login.js` 已登录时跳 `/app` 而非 `/`；③ `app.js` 统一判断 `res.status===403/401` 并提示重新登录。
- **临时规避**：清除 `localhost:8000` 的 Cookie → `/login` 重新登录 → 在同一标签页内使用。

### K-02 一次写入异常导致 SQLite 写锁残留，之后所有写入失败直到重启
- **位置**：`Sentence_Agent/database.py`（`add_record` 等写函数无 `try/finally` 关闭连接）、`server.py`
- **现象**：任何进入 `add_record()` 后抛异常的请求（如提交字段为 `null` 触发 `NOT NULL constraint failed`）都不会执行 `conn.close()`。该连接保持未回滚的写事务，SQLite 进入写锁状态：之后所有提交/对话/标记复习都等约 5 秒后返回 500 `database is locked`，新学习记录全部丢失；服务进程内可见泄漏的 `study.db` 文件句柄；**只有重启服务才恢复**（重启后既有数据完好）。
- **复现**：干净实例上 `POST /api/submit` body `{"mode":null,"question":null,"reference":null,"answer":null}` → 500；紧接着正常提交 → 5198 ms 后 500 `database is locked`，持续复现。
- **证据**：R6-1、R6-1b（`lsof` 2 个句柄）；W1–W5 重启后恢复、`integrity_check=ok`、数据行数不变。
- **影响**：一次异常请求即可让整个系统的写功能瘫痪；虽然正常界面不会发出这种请求，但任何未来引入的写路径 bug 都会引发同样后果，且用户会误以为"学习记录丢了"。
- **建议修复**：`database.py` 所有函数改为 `try: ... finally: conn.close()`（异常时先 `conn.rollback()`）；`server.py` 的 `handle_submit` 对字段做类型校验后返回 400；可给 `sqlite3.connect(..., timeout=10)` 并启用 WAL。
- **临时规避**：遇到"提交卡几秒后失败"→ 重启服务（`Ctrl+C` 后 `./start.sh`），数据不会丢。

---

## P1 — 严重影响

### K-03 登录后落在公开首页，全站没有进入学习区的入口
- **位置**：`static/login.js:44`（`window.location.href='/'`）、`static/public_home.html`（无 `/app` 链接）
- **现象**：登录成功 → 进入公开首页；该页导航只有 首页/项目介绍/功能介绍/学习方法/学习成长 + 「登录」按钮（点登录又因已登录被弹回 `/`）。三个私人页面 `/app` `/dialogue` `/coach` 只能手动输入地址。
- **证据**：UX1 实测首页 HTML 不含 `/app`；首页与登录页截图。
- **建议**：登录后跳 `/app`；公开首页在已登录状态下把右上角「登录」替换为「进入学习区」→ `/app`。
- **规避**：手动访问 `http://localhost:8000/app`。

### K-04 未登录访问私人页面显示原始 JSON，不跳转登录页
- **位置**：`server.py` `_require_auth()`（对 HTML 请求也返回 JSON 401）
- **现象**：直接访问 `/app`、`/dialogue`、`/coach` → 浏览器显示 `{"error": "unauthorized", "redirect": "/login"}`（Chrome 会弹出"美观输出"JSON 查看器）。`redirect` 字段没有任何前端逻辑消费。
- **证据**：截图 `app_unauth.png`；A6 组测试。
- **建议**：对 `Accept: text/html` 的页面请求返回 302 `Location: /login`，API 保持 401 JSON。
- **规避**：手动去 `/login`。

### K-05 口语陪练（本地模板）Level 1 反复问同一句
- **位置**：`ai_service.py` `_local_reply()`（Level 1 每个场景只有 2 句提问，`fresh` 池只剩 1 句）
- **现象**：开场白 `Hello! How are you today?` 之后，无论用户说什么，AI 每轮都回复 `What's your name?`。
- **证据**：D7 实测 5 轮回复 `["Hello! How are you today?","What's your name?","What's your name?","What's your name?","What's your name?"]`。
- **建议**：Level 1 每场景至少补 4–5 句；池子耗尽时允许轮回（而非卡在同一句），或从高一级难度取句。
- **规避**：升级到 Level 2，或配置 `DEEPSEEK_API_KEY` 走大模型（未验证）。

### K-06 本地模板纠错只覆盖 6 条固定短语，多数错误不纠
- **位置**：`ai_service.py` `_COMMON_FIXES`（`arrive the`/`arrive to`/`i am agree`/`i very like`/`more better`/`go to home`）
- **现象**：`I goes to school yesterday`、`She drinking milk` 等明显错误返回 `correction=""`，用户得不到任何反馈；未配置 DeepSeek Key 时也没有真 AI 对话。
- **证据**：D4 实测 `correction=''`、`used_llm=false`；只有 `I go to home now` 命中返回 `go home`（D3）。
- **建议**：至少复用 `ai_client.RuleBasedScorer` 的错误规则做本地纠错；文档/界面明确标注"本地模式纠错有限"；配置 DeepSeek 后走真实模型。
- **规避**：把 `DEEPSEEK_API_KEY` 写入 `.env`（本机未验证该路径）。

### K-07 造句规则评分存在漏判、误判与不存在的词形建议
- **位置**：`ai_client.py` `RuleBasedScorer.evaluate()`、`_check_subject_verb_agreement()`
- **实测反例**（参考答案均为 `She drinks milk every morning.`）：

| 用户答案 | 系统判定 | 问题 |
|---|---|---|
| `She drinking milk every morning.` | ✅ 判「完全正确 / 已掌握」 | 漏掉 be 动词 + 错用 -ing，应为明显错误 |
| `I likes apples.`（参考 `I like apples.`） | ✅ 判正确 | 主语 I 后动词误加 s 被相似度掩盖，也不进错题本 |
| `She drinks milks every morning.` | ✅ 判「很好，基本正确 / 已掌握」 | milk 不可数被加 s 被放过 |
| `She every morning drinks milk.` | ❌ 报「主谓一致」，建议 `everies` | 把副词 every 当动词变位，生成不存在的英文 |
| `He don't like apples.` | ❌ 报「主谓一致」，建议 `dons` | 应提示 `doesn't like`，而非错误变形 |

- **影响**：错误被当作掌握会误导学习，错误建议更会教错词形。
- **建议**：相似度阈值与规则命中优先级调整（命中规则时不得判正确）；`_check_subject_verb_agreement` 仅对常见动词词典/词尾规则生效，避免对任意词造变形；补充 be+doing、不可数名词、第三人称 don't→doesn't 等规则；给每个规则配单测。
- **规避**：以"正确表达"和讲解文字为准，不迷信分数。

### K-08 错题本为空时点「错题复习」会永久禁用造句输入框
- **位置**：`static/app.js`（`showEmpty()` 设置 `#answer.disabled=true`，`loadQuestion()` 从不恢复）
- **现象**：无错题时点「错题复习」→ 显示"暂无错题，先去练习吧！"→ 输入框和提交按钮被禁用；切回「今日训练」等其他标签，题目会换，但输入框仍为灰色无法输入，只能刷新页面。
- **证据**：代码核对 `app.js:90-91` 与 `app.js:47-58`（`loadQuestion` 只恢复 `#submit-btn`）；全部 `disabled =` 语句仅 4 处，无 `$('#answer').disabled = false`。
- **建议**：`loadQuestion()` 补 `$('#answer').disabled = false;`。
- **规避**：刷新页面（F5）。

### K-09 导出的成长报告里嵌着原始 JSON
- **位置**：`coach_service.py` `export_report()` 的周报段落
- **现象**：导出文本中出现 `{"practice_count": 0, "accuracy": 0, "dialogue_sessions": 0, ...}` 和 `周环比：{"practice_count": "持平", ...}` 这样的原样 JSON 字符串。
- **证据**：C9 输出片段。
- **建议**：把周报小节格式化成 `- 完成题目：0 题｜正确率：0%｜环比：持平` 这类文字行。
- **规避**：复制时手动删掉 JSON 行。

### K-10 异常输入处理不完整：500、内部信息泄露、连接断开、垃圾记录入库、参数越界
逐条实测（均发生在已登录会话内）：

| 输入 | 实际行为 | 位置 |
|---|---|---|
| `POST /api/submit` body 为非法 JSON `{not json` | 被当成空答案 → 返回 200 并**写入一条空题目记录**（E1） | `server.py:355-357` 解析失败静默为 `{}` |
| 空请求体 `""` | 同上，写入垃圾记录（E2） | 同上 |
| `answer` 为数字 `123` | 500，返回 `'int' object has no attribute 'strip'`（E3） | `ai_client.normalize` 未校验类型 |
| `session_id: "abc"` | 500，返回 `invalid literal for int()`（E4） | `server.py` `int()` 未包 try |
| `error_id: "1 OR 1=1"` 调 `/api/mark_reviewed` | **服务端抛未捕获异常，连接直接断开无任何响应**（E5） | `server.py:403` `int(eid)` 在 try 外 |
| 全部字段 `null` | 500，返回 `NOT NULL constraint failed: practice_records.mode`（E6），并触发 K-02 锁库 | `database.add_record` |
| `/api/dialogue/start` `level=99` | 正常接受并入库（D19） | 无范围校验 |
| `/api/coach/plan?minutes=-5` | 返回 `total_minutes:-5` 与负数分配（C5） | 无下限校验 |

- **建议**：统一 JSON 解析失败 → 400；字段类型/范围校验（level 1–5、minutes 5–240、error_id 为正整数）；异常响应只返回通用文案，堆栈仅写日志。
- **规避**：不手工构造异常请求；界面不提供这些入口。

---

## P2 — 中低危 / 改进项

### K-11 登录限流可被伪造头绕过，且仅按 IP+用户名计数

> **V1.1 已修复（2026-12-25）**：`server.resolve_client_ip()` 默认不信任 `CF-Connecting-IP`，仅 `TRUST_PROXY=1` 且直连对端 ∈ `TRUSTED_PROXIES` 时才采用合法代理头；`auth.py` 增加同 IP 跨用户名 20 次/5 分钟全局限流。验证：`tests/security_hardening_v11.py` K11-U01~U19、K11-H01~H11；详见 `SECURITY_HARDENING_REPORT.md`。
- `server.py` 优先信任请求头 `CF-Connecting-IP`；本机直连或未经过 Cloudflare 时，客户端每次换该头即可无限尝试（L3 实测 6 次均返回"用户名或密码错误"未锁定）。
- 限流键为 `IP|用户名`，换 IP 或换用户名猜测即重置（L4 实测换头后立即可以登录）；无全局速率限制。
- **建议**：仅在明确配置"在 Cloudflare 之后"时才信任该头（如环境变量 `TRUST_CF_HEADER=1` 且服务只监听本地）；增加按 IP 的全局冷却。

### K-12 缺少常见安全响应头

> **V1.1 已修复（2026-12-25）**：`Handler.end_headers()` 统一加 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、CSP、`Permissions-Policy`、COOP/CORP；HTTPS 模式（`FORCE_SECURE_COOKIE=1`）额外下发 HSTS；`dialogue.js` 唯一内联 onclick 改为事件监听。验证：K12-S01~S04、K12-H01~H12、`browser_check_v11.py` 14/14；详见 `SECURITY_HARDENING_REPORT.md`。
- 实测 `/login` 等响应无 `X-Content-Type-Options: nosniff`、`X-Frame-Options`、`Content-Security-Policy`、`Referrer-Policy`（H1）。存在点击劫持/ MIME 嗅探风险；单用户系统影响有限。
- **建议**：在 `_send_file`/`_send_json` 统一加 `X-Content-Type-Options: nosniff`、`X-Frame-Options: DENY`、`Referrer-Policy: no-referrer`、基本 CSP。

### K-13 退出登录无 CSRF 保护，且未清除 Cookie
- `GET /api/auth/logout` 即可注销（GET 带 Cookie 可被跨站顶层跳转触发，X10 实测有效）；`POST` 形式也不需要 CSRF。
- 服务端销毁了会话但响应没有 `Set-Cookie: session=; Max-Age=0`，浏览器残留无效 Cookie（7 天）。
- **建议**：logout 仅接受 POST 并校验 CSRF，同时下发过期 Cookie。

### K-14 TTS 细节问题

> **V1.1 已修复（2026-12-25）**：空文本接口层 400 且模块兜底；`synthesize_to_base64()` 读完立即删除 aiff/wav；`cleanup_audio()` 跳过 active/保留期内新文件/符号链接/非 tts 文件，支持自动清理与 `--cleanup` CLI；`say` 命令加 `--`。验证：K14-U01~U14、K14-H01~H04。真实 `audio/` 遗留的 10 个 V1.0.1 旧文件未动，可执行 `python3 voice_service.py --cleanup 0` 清理。详见 `SECURITY_HARDENING_REPORT.md`。
- 空文本返回一段空音频（`{"audio": "data:audio/wav;base64,..."}`）而不是错误（D11）。
- 每次合成在 `Sentence_Agent/audio/` 同时留下 `.aiff` 与 `.wav` 两个文件，从不清理（验收后目录已有 10+ 文件；按每天 10 句估算约 1–2 MB/天，长期累积）。
- `say` 以参数数组调用（无 shell 注入），但文本以 `-` 开头时可能被 `say` 当作选项解析（**未测试**，仅代码审查提示）。
- **建议**：空文本直接 400；合成后删除 aiff/定时清理 7 天前文件；对以 `-` 开头的文本前置 `--`。

### K-15 场景显示小问题
- 后端 key 为 `"Daily Life"`（含空格），`dialogue.js` 的 `SCENE_ICONS` 键写成 `DailyLife` → 「日常生活」图标退化为 💬（截图为证），其余 7 个正常。
- 对话进行中顶部场景标签显示英文 key（如 `👋 Greeting`），不显示中文名。
- **建议**：修正键名；用 `s.zh` 显示中文场景名。

### K-16 薄弱点标签提取粗糙
- `dialogue_service._extract_point()` 用 `[a-zA-Z ]{1,20}` 从中文纠错里抓第一个英文片段，`go home` 的说明「home 是副词…」被提取为 `home`；教练页显示「当前薄弱点：home（1次）」，看不出是什么知识点。
- **建议**：改用固定标签表（如 `介词/动名词/主谓一致`），或直接从纠错规则的 `error_type` 映射。

### K-17 知识库有 1 条重复句子
- `S090` 与 `S114` 英文同为 `Tell us the reason why you are here.`（中文 `告诉我们你在这里的原因。`）。其余 87 词、16 短语、15 语法、7 难点无重复；ID 全部唯一。
- **建议**：去重或保留备注为同义复习。

### K-18 知识库没有检索能力（无按关键词/章节查询）
- 接口层只有随机取题（`/api/question`）与统计（`/api/kb_stats`）；模块层只有 `get_word(id)` 与 `words_by_chapter(chapter)`。用户无法在页面上"查某个单词/短语/语法点"。
- **建议**：如需"查词"，增加 `/api/kb/search?q=`（按英文/中文模糊匹配 word/phrase/sentence/grammar）与一个查询页。

### K-19 学习记录没有修改/删除入口，删除也不级联
- 服务端与页面均无"编辑/删除记录"功能（CRUD 中的 U/D 只能直接改库）。
- 手工 `DELETE FROM practice_records` 后，`error_bank` 对应条目仍保留（无外键/触发器），实测二者数量从 13/13 变为 13/14，统计口径出现偏差。
- **建议**：加删除接口（带确认）+ 级联清理错题；或定义外键 `ON DELETE CASCADE`。

### K-20 登录会话只存内存
- 服务重启/崩溃后所有登录态失效需重新登录（W2 实测）；无法多进程/多实例部署；会话不能跨重启保持。
- **建议**：若需要，可落地为 SQLite 表 `sessions` 并定期清理过期项；单用户现阶段可接受。

### K-21 教练顾问只认固定关键词
- 「我今天该学什么」「我进步了吗」回答良好；输入「我最弱的是哪一项」「今天应该重点学什么」等未命中关键词的句子时返回通用帮助文案（C10-2 实测）；空输入同样。
- **建议**：扩充同义词/正则匹配，或在未命中时给出"你可以这样问"的引导并附带最薄弱项。

### K-22 教练页存在未转义的 HTML 拼接
- `coach.js` 用模板字符串直接 `innerHTML` 拼接 `review.content`（题库题干）、薄弱点 `w.point`、计划项 `t.name` 等，未做 `escapeHtml`（造句页与口语页已做）。
- 当前单用户场景下只有自己能看到，属"自伤型"；若将来支持多用户/导入外部数据则是存储型 XSS。
- **建议**：统一引入 `escapeHtml` 处理所有插值。

### K-23 首页「累计词汇 88」含义与直觉不符
- 该数字是知识库收录词数（固定 88），不是"已学词汇数"，新手会误以为已学 88 个词。
- **建议**：改为「题库词汇」或在说明中注明口径。

### K-24 录音按钮可点但没有实际作用
- ASR 未接入，但「🎙️ 录音」按钮仍会请求麦克风、录制、然后提示「语音识别暂未接入，请手动输入」。容易让用户以为录音失败。
- **建议**：未接入时按钮置灰并加"暂未开放"气泡，或隐藏。

### K-25 周报"学习时长(估算)"、plan 的时长口径没有解释
- `estimated_minutes` 为按题目数×固定分钟系数估算，界面未说明算法，用户可能当作真实时长。
- **建议**：hover 提示公式或改名"估算练习时长"。

### K-26 无持久化日志与审计
- 仅 `print`/traceback 到终端（重定向后才进文件），无访问日志、登录失败记录、异常落盘；验收中排障完全依赖终端输出。
- **建议**：加 `logging` 写 `logs/app.log`（滚动），至少记录：登录失败、接口 5xx、数据库异常。

---

## 未验证 / 未测试事项（不作为缺陷，但上线前应补测）

| 项目 | 状态 | 原因 |
|---|---|---|
| DeepSeek 真实对话、超时回退、用量计费 | 未测试 | 本机无 `DEEPSEEK_API_KEY`；仅验证本地模板路径 |
| `LLMScorer`（`LLM_API_URL`/`LLM_API_KEY`） | 未测试 | 未配置 |
| ASR 语音识别、听力训练模块 | 未接入 / 未开发 | 既定范围外 |
| 真实浏览器点击、输入、音频播放与自动播放限制、麦克风 | 未测试 | 仅无头浏览器截图，未驱动交互 |
| 移动端与 Safari/Firefox | 未测试 | 仅 Chrome 1280×900 桌面截图 |
| 公网 Cloudflare Tunnel、HTTPS、Secure Cookie 真实链路 | 未测试 | 本次不部署公网 |
| Cloudflare 下 `CF-Connecting-IP` 的可信性 | 未测试 | 无隧道环境 |
| 超过 10 并发的压力、长时间运行（>24h）、磁盘增长曲线 | 未测试 | 无压测/长稳测试 |
| 跨机器恢复 | 未测试 | 恢复测试为同机临时目录 |
| 定时备份 / launchd 自启 | 未测试 | 计划任务未安装 |
| 空密码启动时终端提示的自动化断言 | 无法判定 | 管道模式下输出被缓冲（代码确认有打印） |
