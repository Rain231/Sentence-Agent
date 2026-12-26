# English Agent V1.0.1 稳定性修复报告（FIX_REPORT_V1.0.1）

> 修复日期：2026-12-25
> 基线：V1.0 正式验收（`KNOWN_ISSUES.md`：P0 × 2、P1 × 8、P2 × 16）
> 修复顺序（严格按授权）：**K-01 → K-02 → K-03 / K-04 → K-05 / K-06 / K-07 → P1 体验问题**
> 约束：不关闭 CSRF；不把令牌暴露给不可信第三方；不靠调大超时掩盖锁库；不用真实数据库做破坏性测试；不清空学习记录；不覆盖原始知识库；不新增付费服务；不做公网部署。
> 结论：授权范围内的 **2 个 P0 + 8 个 P1 全部修复**，并顺带修复 5 项相邻 P2（K-13 退出登录、K-14 中 TTS 空文本、K-15 场景图标/中文名、K-16 薄弱点标签、K-22 教练页 HTML 转义）。四套测试脚本共 **206 条通过记录，0 失败**；真实 `study.db` 与知识库 JSON 的 SHA256 与备份完全一致，记录数仍为 0。

---

## 1. 结果总览

| 编号 | 级别 | 问题摘要 | 状态 | 主要验证证据 |
|---|---|---|---|---|
| K-01 | P0 | CSRF 令牌只存标签页内存：新标签页 / 刷新 / 重开浏览器后写操作全 403 且无法自救 | ✅ 已修复 | K01-01~K01-33（E2E）、K01-B01~K01-B11（Chrome 真浏览器） |
| K-02 | P0 | SQLite 写入异常后连接不关闭 → 写锁残留 → 之后所有写入 5 秒后失败 | ✅ 已修复 | 故障注入 F1~F7、K02-01~K02-04、修复前基线 5.21s 对比 |
| K-03 | P1 | 登录后落公开首页、没有进入学习区入口 | ✅ 已修复 | K03-01~K03-03、K01-B05、K03-B01 |
| K-04 | P1 | 未登录访问私人页面显示原始 JSON | ✅ 已修复 | K04-01~K04-05、K04-B01 |
| K-05 | P1 | 口语本地模板 Level 1 反复同一句 | ✅ 已修复 | K05-00~K05-K06-REPLY、K05-01~K05-03 |
| K-06 | P1 | 本地模板纠错仅 6 条固定短语 | ✅ 已修复 | K06-C01~K06-N03（21 项）、K06-HTTP-01 |
| K-07 | P1 | 规则评分漏判 / 误判 / 假词形建议（everies、dons） | ✅ 已修复 | K07 26 项、K07-HTTP-01/02、修复前基线对比 |
| K-08 | P1 | 空错题本点「错题复习」后输入框永久禁用 | ✅ 已修复 | K08-01（代码路径）+ 全部造句提交回归 |
| K-09 | P1 | 导出报告夹带原始 JSON | ✅ 已修复 | K09-01、K09-02（报告全文无 `{` `}`） |
| K-10 | P1 | 异常输入 500 / 泄露内部信息 / 连接断开 / 垃圾记录 / 参数越界 | ✅ 已修复 | K10-01~K10-24（38 项） |
| K-13 | P2（顺带） | 退出登录无 CSRF、未清 Cookie | ✅ 已修复 | K01-17~K01-22 |
| K-14 | P2（部分顺带） | TTS 空文本仍合成空音频（仅修此项；临时文件清理未做） | ◐ 部分 | K10-16a/b/c |
| K-15 | P2（顺带） | 「Daily Life」图标键写错、对话顶部只显示英文 key | ✅ 已修复 | 代码核对 + P1-04 |
| K-16 | P2（顺带） | 薄弱点标签抓英文片段（`home` / `es`） | ✅ 已修复 | P1-08 |
| K-22 | P2（顺带） | coach.js 未转义 HTML 拼接 | ✅ 已修复 | P1-06 |

**未动项**：K-11、K-12、K-14（临时文件清理部分）、K-17 ~ K-21、K-23 ~ K-26（均为 P2，见 §6）。**用户要求中不包含修改英语学习逻辑**，本次未改题型、题库、复习队列算法、周报口径与评分档位含义，只修缺陷与提示展示。

---

## 2. 测试证据总览

| 测试套件 | 脚本 | 对象 | 结果 | 原始记录 |
|---|---|---|---|---|
| 单元回归（规则 / 纠错 / 模板） | `tests/unit_rules_v101.py` | 纯逻辑，不碰数据库 | **58 / 58** | `tests/results/unit_rules_v101.json` |
| K-02 数据库故障注入 | `tests/db_fault_injection_v101.py` | 独立临时副本库 | **7 / 7** | `tests/results/db_fault_injection_v101.json` |
| 端到端回归（HTTP） | `tests/regression_v101.py` | 临时副本 + 临时服务（随机端口） | **123 / 123** | `tests/results/regression_v101.json`、`regression_v101_run.log` |
| 真实浏览器（Chrome headless） | `tests/browser_check_v101.py` | 临时副本 + Chrome 159 独立 profile | **18 / 18** | `tests/results/browser_check_v101.json` |
| 修复前基线对照 | `/tmp/ea_v100_src` 快照重跑 | 旧代码 | 全部复现 | `tests/results/baseline_v100_repro.log` |

> 说明：端到端 123 条里的 `K02-FI` 一条是对故障注入 7 条的汇总引用，不重复计数；四套脚本原始记录总数为 206，全部为实际执行输出，没有任何一条按"代码存在"推断通过。

**修复前 → 修复后关键对比（同一探针，实际输出）**

| 场景 | V1.0 修复前 | V1.0.1 修复后 |
|---|---|---|
| `db.add_record(mode=None, …)` 异常后紧跟正常写入 | `OperationalError: database is locked`，耗时 **5.21 s** | 异常抛出 0.001 s → 正常写入成功 0.001 s |
| 25 轮「异常 + 正常」交替写入 | 第 2 次起全部锁死 | 25/25 成功，总耗时 0.029 s |
| `She drinking milk every morning.` | `correct=True`（"很好，基本正确"） | `correct=False`，命中「be 动词」 |
| `I likes apples.` | `correct=True` | `correct=False`，命中「主谓一致」 |
| `She drinks milks every morning.` | `correct=True` | `correct=False`，命中「可数/不可数」 |
| `She every morning drinks milk.` | 报「主谓一致」，建议不存在的词形 `everies` | `correct=False`，无假词形、无错误类型 |
| `He don't like apples.` | 建议不存在的词形 `dons` | `correct=False`，提示应为 `doesn't like` |
| 本地纠错 `I goes to school yesterday` | `correction=''` | `I went to school yesterday.` + 中文说明 |
| 本地纠错 `She drinking milk` | `correction=''` | `She is drinking milk.` + 中文说明 |
| 新标签页无 CSRF token 提交 | 403，前端渲染成空白「❌ 需要改进」，`/login` 已登录又被弹回 `/`，无法自救 | 403 明确提示 → 自动 `GET /api/auth/csrf` → 重试成功；`/login` 已登录直接进 `/app` |
| 未登录访问 `/app` | 浏览器显示原始 JSON 401 | 302 `/login?next=%2Fapp`，登录后回到 `/app` |

---

## 3. 逐项修复说明

### 3.1 K-01（P0）CSRF 令牌跨标签页 / 刷新 / 浏览器重启

**根因**：V1.0 只在登录成功时把 `csrf_token` 写入 `sessionStorage`（每个标签页独立、关闭即丢），服务端没有"凭有效会话重新取回令牌"的接口；且 `login.js` 检测到已登录就跳 `/`，`app.js` 不判断 HTTP 状态码，导致 403 被渲染成空白反馈卡，用户只能清 Cookie。

**修复方案（保留 CSRF 保护，不降级为不校验、不放宽为任意来源）**

1. 服务端 `server.py`
   - 新增 `GET /api/auth/csrf`：必须已登录（未登录 401），返回当前会话绑定的 `csrf_token`，响应带 `Cache-Control: no-store`。令牌仍从 `sessionStorage`/请求头走，**不下发非 HttpOnly Cookie、不写进 HTML、不进公开接口**。
   - `POST /api/auth/logout` 改为需要登录 + CSRF，成功后销毁会话并下发 `Set-Cookie: session=; HttpOnly; Path=/; Max-Age=0; SameSite=Lax`；`GET /api/auth/logout` 返回 405。
   - `_check_csrf` 优先读请求头 `X-CSRF-Token`，其次读 JSON 体 `csrf_token`（兼容旧页面）；`validate_csrf` 对非字符串 / 空值做健壮判断，避免异常类型进入比较。
   - 所有 JSON 响应统一 `Cache-Control: no-store`。
2. 前端 `static/auth_helper.js`
   - `fetchCsrfToken(force)`：调用 `GET /api/auth/csrf`（同源 `credentials: same-origin`），存入 `sessionStorage`，并发调用合并为一个请求。
   - 包装 `window.fetch`：对除登录外的所有 `/api/` POST 自动确保 token 并注入 `X-CSRF-Token`；收到 403 时强制重取 token 并重试一次；收到 401（且不是 login/status）时清本地 token 并跳 `/login?next=<当前路径+查询>&expired=1`；取 token 失败或响应异常抛出中文错误，不静默吞掉。
   - 退出链接改为 `POST /api/auth/logout`，失败 `alert` 明确提示。
3. 前端 `static/login.js`
   - 读取 `?next=`：只接受站内相对路径（拒绝 `//` 开头、拒绝 `/login` 开头，防止开放重定向），默认 `/app`。
   - 读取 `?expired=1`：在登录页 `#error` 显示「登录已过期或服务已重启，请重新登录。」
   - 打开 `/login` 时先 `GET /api/auth/status`，已登录则 `location.replace(next)`，不再死循环回首页；登录成功写入 `sessionStorage.csrf_token` 后直接 `location.replace(next)`。
4. 会话生命周期
   - Cookie（HttpOnly、7 天、SameSite=Lax）是浏览器重启后仍持有的持久凭据；会话在服务端内存（单用户设计，K-20 未改）。服务重启或会话确实过期时：页面请求 302 `/login?next=…&expired=1`，API 返回 401 JSON → 前端跳登录页并显示"已过期"文案 → 重新登录（会话固定防护：每次登录生成全新 sid 与 token）。

**实测（摘录）**

| 场景 | 结果 |
|---|---|
| 登录响应 | 200，`csrf_token` 43 字符，`Set-Cookie: session=…; HttpOnly; Path=/; Max-Age=604800; SameSite=Lax`，token ≠ cookie |
| 新标签页（有 Cookie 无 token）提交 | 403「安全校验失败（CSRF 令牌无效或已过期），请刷新页面后重试」 |
| 新标签页 `GET /api/auth/csrf` | 200，取回同一 token，`Cache-Control: no-store` |
| 新标签页带 `X-CSRF-Token` 提交 | 200，判对并入库 |
| 刷新页面（同 Cookie 同 token）再提交 | 200 |
| 浏览器重启（仅持久 Cookie，`sessionStorage` 为空） | `/app` 200 → `/api/auth/status` 已登录 → `GET /api/auth/csrf` 200 → 提交 200（HTTP 模拟 + Chrome 真浏览器双验证） |
| 错误 token / 其他会话 token | 403；用其他会话的 token 也被拒绝（会话绑定） |
| 无 CSRF 的 POST logout | 403，会话仍有效；带 CSRF 退出 → 200 + `Max-Age=0` 清 Cookie |
| 退出后旧 Cookie 访问 `/app` | 302 `/login?next=%2Fapp&expired=1`，`/api/auth/csrf` 401 |
| 服务重启后旧 Cookie | `/app` → 302 `/login?next=%2Fapp&expired=1`；`/api/stats` 401；`/api/auth/csrf` 401；`/api/auth/status` authenticated=False |
| 令牌泄露检查 | 公开 API（`/api/public/progress`、`/api/auth/status`）与 `/`、`/login` HTML 均不含 token 或 `csrf_token` 字样；登录响应只有 `Set-Cookie: session`（HttpOnly，JS 读不到） |
| 登录限流 | 同一用户名连续失败 5 次，第 6 次被拒并提示「尝试次数过多，请 5 分钟后再试」 |

---

### 3.2 K-02（P0）SQLite 异常写入导致连接未关闭、数据库锁死

**根因**：`database.py` 的每个函数各自 `conn = get_db()` 后直接 `conn.execute(...)` + `conn.commit()`，没有 `try/finally`；任何一次 `execute` 抛错（例如 `mode=None` 触发 `NOT NULL constraint failed`）都会跳过 `close()`，留下一个带未回滚写事务的连接 → SQLite 写锁被长期占用 → 后续所有写入等待约 5 秒后 `database is locked`（修复前实测 5.21 s）。

**修复方案（可靠事务管理，非调大超时）**

- `database.py` 新增 `@contextmanager connection()`：
  ```python
  conn = sqlite3.connect(_DB_PATH, timeout=10)
  conn.row_factory = sqlite3.Row
  try:
      conn.execute("PRAGMA busy_timeout = 5000")
      _ensure_schema(conn)
      yield conn
      conn.commit()          # 正常结束才提交
  except BaseException:
      conn.rollback()        # 任何异常（含 KeyboardInterrupt 等）先回滚
      raise
  finally:
      conn.close()           # 无论成败必定关闭连接
  ```
- `_SCHEMA_LOCK` + `_schema_ready`：表结构每个进程只初始化一次，不再每个连接跑一遍 DDL；初始化时尝试开启 WAL（失败不阻塞启动）。
- 所有读写函数（`add_record` / `get_records` / `get_error_bank` / `mark_reviewed` / `get_stats` / `_get_mode_from_records` / `create_session` / `add_turn` / `end_session` / `get_session` / `list_sessions` / `add_weak_point` / `get_weak_points` / `get_dialogue_stats` / 新增 `update_session_level`）全部改用 `with connection() as conn:`。
- `add_record` 的两条 INSERT（练习记录 + 答错时的错题库）合并到同一个事务：要么都成功，要么整体回滚，不会出现"有练习记录没错题"或相反。
- `mark_reviewed`、`end_session` 返回 `rowcount > 0`（布尔），便于接口对"不存在的 id"返回 404。
- 其他模块的裸连接一并收口：`selector.py`（`_recent_error_questions` / `_recent_error_types`）、`coach_data.py`（3 处统计查询）、`coach_service.py`（复习队列 2 处、错误分布、区间报告）、`server.py`（`_count_learning_days`）全部改为 `with db.connection() as conn:`。`get_db()` 仅保留兼容，内部不再使用。
- `timeout=10s` / `busy_timeout=5000ms` 只是并发下的常规等待上限，**修复不依赖它**：故障注入中异常后第一次正常写入耗时 0.001 s，与原 5.21 s 锁等待有本质区别；且没有通过放大超时来"等锁释放"。

**故障注入实测（独立临时库，`tests/db_fault_injection_v101.py`）**

| 用例 | 内容 | 结果 |
|---|---|---|
| F1 | `add_record(mode=None, …)` 抛 `IntegrityError`（0.001 s）后立即正常写入 | 成功（0.001 s） |
| F2 | 连续 25 轮「异常写入 + 正常写入」交替 | 25/25 成功，25 条记录全部落库，总耗时 0.029 s |
| F3 | `with connection():` 内 INSERT 后主动抛 `RuntimeError` | 异常向外传播，记录数 26 → 26（已回滚） |
| F4 | 同一事务两条 INSERT，第二条违反 NOT NULL | 第一条一起回滚，`practice_records` 与 `error_bank` 计数均不变 |
| F5 | 8 线程 × 10 条正常写入 + 其中 1 线程并发注入异常 | 80/80 成功，`locked=0`，新增 80 条，耗时 0.033 s |
| F6 | 结束后 `lsof -p <pid>` 查 `study.db` 句柄 | 0 个；无残留 `-wal` / `-shm` 文件 |
| F7 | `PRAGMA integrity_check` | `ok`，`practice_records=106`、`error_bank=0` |

**HTTP 层验证**：`K02-01` 用无法被 SQLite 编码的代理字符触发服务端内部异常 → 返回 500 通用文案后，**立即**正常提交 200、耗时 0.001 s，记录数 +1；`K02-02` 6 线程 × 5 并发提交 30/30 成功（0.02 s，无 `database is locked`）；`K02-03` / `K02-04` 服务端空闲时 `lsof` 的 `study.db` 句柄数均为 0。

---

### 3.3 K-03 / K-04 登录入口与未登录页面

- **K-03**：`static/login.js` 登录成功不再跳 `/`，改为跳 `next`（默认 `/app`）；`static/public_home.js` 启动时调用 `/api/auth/status`，已登录则把首页 `.login-btn` 文案改为「进入学习区」、链接改为 `/app`。真浏览器实测：重启后打开 `/` 按钮已变「进入学习区」→ `/app`。
- **K-04**：`server.py` 新增 `_require_page_auth(path)`：未登录访问 `/app`、`/dialogue`、`/coach` 返回 `302 Location: /login?next=<urlencode(path)>`；带着已失效的旧 Cookie 时追加 `&expired=1`，登录页据此显示「登录已过期或服务已重启，请重新登录。」；**API 保持 401 JSON**（`error: unauthorized`、`message`、`redirect: /login`），不影响脚本/接口行为。`login.js` 的 `next` 仅接受站内相对路径，登录后回到用户原来要去的页面。

---

### 3.4 K-05 / K-06 / K-07 口语模板、本地纠错与规则评分

**K-05 模板反复同一句**
- `ai_service.py`：`_SCENE_PROMPTS` 重写为 8 个场景 × 8 句（每场景 Level 1 × 5 句、Level 2 × 2 句、Level 3 × 1 句），覆盖 Greeting / Airport / Hotel / Restaurant / Shopping / Daily Life / Work / Travel。
- 新增 `_pick_prompt(scene, level, history)`：优先选同级未问过 → 同级的问完取更高难度未问过 → 全部问过则按用户轮次取模轮换，并避开上一句 AI 发言，保证不连续重复。
- `dialogue_service.py` 修复历史构建：此前用 `ai_question`（上一轮旧问题）拼历史，导致模板"看不到自己刚说过的话"；现在取 `ai_reply or ai_question`，开场白（无用户发言）单独作为 `{"user": "", "ai": 开场白}` 参与去重；`last_ai` 同样取 `ai_reply or ai_question`。
- 实测：8 个场景各模拟 12 轮——前 8 句互不重复、全程 0 次连续重复；HTTP 对话开场 + 8 轮，9 句 AI 提问前 8 句互不重复、无连续重复，轮换回绕后也不与上一句相同。

**K-06 本地纠错只覆盖 6 条**
- `ai_client.py` 新增共享函数 `suggest_correction(text) -> (corrected, zh)`：只做**有把握**的规则修正，循环最多 6 轮直到不改为止，再统一首字母大写与句末标点；未发生改动返回 `("", "")`（无把握不乱改）。规则包括：
  - 固定短语：`go to home→go home`、`arrive to→arrive at/in`、`I am agree→I agree`、`I very like X→I like X very much`、`more better→better`、`let sb to do→let sb do` 等；
  - `he/she/it + don't→doesn't`；`he/she/it + 动词原形→第三人称单数`（基于常用动词词典，不造变形）；
  - `I/you/we/they + 动词第三人称→原形`（含 `I goes→I go`）；
  - 不可数名词复数（`milks→milk` 等）；
  - `主语 + -ing` 缺 be → 补 `is/are`；`be + 动词原形→be + -ing`（静态动词除外）；
  - `want + V-ing→want to do`；`a few + 不可数→a little` / `a little + 可数复数→a few`；
  - 句中有 `yesterday / last night / … ago` 等过去时间标志时，把常用动词改为过去式（`go→went` 等，不规则动词查表）。
- `ai_service._local_reply` 删除原 `_COMMON_FIXES`，改为调用 `suggest_correction(user_text)`，返回结构（`reply_en / correction / correction_zh / new_words / suggested_level / used_llm`）保持不变。
- 前端：本地模板模式（`used_llm === false`）时在对话顶部显示提示条「当前为本地模板模式：纠错只覆盖常见语法点，不是完整检查」。
- 顺带 K-16：`dialogue_service._extract_point` 由"正则抓英文片段"改为按纠错说明映射固定标签（be 动词 / 主谓一致 / 可数-不可数 / want 用法 / let 用法 / 时态 / 介词 / 副词语序 / 动词形式 / 表达），薄弱点列表不再出现 `home`、`es` 之类碎片。
- 实测：9 组典型错句全部改对且说明非空、无「。；」重复标点；对正确句和语序怪句（`She every morning drinks milk`）不误改；修正后再送入纠错不再改动（幂等）；HTTP 对话 8 轮中 5 例纠错全部正确，正确句和「听不懂」不误纠。

**K-07 规则评分漏判 / 误判 / 假词形**
- `ai_client.py` `RuleBasedScorer` 重写 `_raw_rule_hits`（7 类规则）：固定错误正则（`I am agree`、`be` 搭配、`how much`、`go to home`、`let … to` 等，去掉已过时的 `a few`/`want` 误报正则）、助动词后接非原形、第三人称单数主语 + 原形 / `don't` / `-ing`、非第三人称主语 + 第三人称动词、`be` + 动词原形（排除 `like/want/have` 等静态动词）、不可数名词复数、`a few` + 不可数 / `a little` + 可数复数、`want` + V-ing。
- 判定顺序调整：**命中规则一律判错**，不再被高相似度掩盖；规则检查已覆盖的句子不再重复做缺词检查；缺词检查（相似度 < 0.85 才做）会附带「漏词」错误类型；无规则错误时相似度 ≥ 0.92 判正确、≥ 0.75 判「表达不地道」（如 `She is drinking milk every morning.`）、否则「整体差异较大」。
- 消除假词形：主谓一致规则只基于动词词典/词尾变化表，不再对 `every` 这类词造 `everies`；`He don't like` 直接提示 `doesn't like`。
- 实测：13 个正确句（含 `He is like his father.`、`Let us go to school.`、`I have a few apples.`、`They have a little water.`、`She can drink milk.` 等易误伤句）全部判对；12 个错句全部判错，错误类型正确；旧的 5 个验收反例全部反转（见 §2 对比表）；`I very like apples.` 判错并标「漏词」。

---

### 3.5 P1 体验问题：登录入口 / 未登录页面 / 重复模板 / 评分误判 / 错误提示与异常展示

前四项分别对应 K-03、K-04、K-05、K-07（见上）。本节说明其余体验修复：

**K-08 空错题本禁用输入框**
- `static/app.js`：`loadQuestion()` 与 `renderReviewQuestion()` 开头恢复 `#answer.disabled = false`、`#submit-btn.disabled = false`；空错题文案补充「切回『今日训练』等标签即可继续练习」。

**K-09 导出报告夹 JSON**
- `coach_service.export_report()` 重写：周报段落改为文字行（`- 完成题目：N 题`、`- 造句正确率：X%`、`- 口语训练：N 次（M 轮）`、`- 估算练习时长：N 分钟（按每题约 1 分钟、每轮约 0.5 分钟估算）`），周环比改为 `周环比：完成题目 同比…｜正确率…｜口语次数…｜估算时长…`；四项能力明细改为 `_ability_text()` 一行中文，不再出现 `json.dumps`；下周重点由 key 映射为中文。实测导出报告 747 字，全文不含 `{`、`}`、`"practice_count"`、`见明细`。

**K-10 异常输入（38 条校验用例全部通过）**
- `server.py` 新增统一 `ApiError` 与校验工具（`_require_dict` / `_get_str` / `_to_int`）：
  - 请求体：空体 → `{}`；非 JSON → 400「请求格式错误：请求体不是合法的 JSON」；非 UTF-8 → 400；>1 MB → 413；JSON 顶层非对象 → 400。
  - `/api/submit`：`mode` 必须在 `{sentence, word, translation, grammar, review}`（`review` 归一为 `sentence`）；`question` 必填且 ≤1000；`reference` ≤2000；`answer` 必填（去空格非空）≤2000；`word` ≤100；`chapter` ≤200；`independent` 必须布尔；所有字段类型错误 → 400 且**不写任何记录**。
  - `/api/mark_reviewed`：`error_id` 必须为正整数（`"1 OR 1=1"`、0、布尔、None → 400），未命中 → 404。
  - `/api/dialogue/start`：`scene` 必须属于 `SCENES`；`level` 为 1–5 整数。`/api/dialogue/message`：`session_id` 正整数，`text` 非空字符串 ≤2000，`signals` 必须对象，会话不存在 → 404。`/api/dialogue/end`：会话不存在 → 404。
  - `/api/dialogue/tts`：空文本 / 超 500 字 → 400；`rate` 限 80–300（**在合成之前拦住**，K-14 空文本部分顺带修复）。
  - `/api/coach/plan`：`minutes` 必须是 5–240 的整数，否则 400；`/api/coach/advice`：`question` 必须为字符串且 ≤2000。
  - 未知 `/api/...` → 404 JSON。
  - 未捕获异常：堆栈只 `traceback.print_exc()` 到服务端日志，响应统一 `500 {"error": "服务器内部错误，请稍后重试"}`（实测响应不含 `Traceback`、不含异常类名；日志里有）。
- 实测：所有非法输入均返回 400/404/413 且练习记录数、错题数保持不变；`session_id: "abc"`、数字 `answer`、`error_id: "1 OR 1=1"` 不再 500 / 断连。

**其他体验与错误提示**
- `dialogue.js` + `dialogue.html`：新增 `#global-error` 全局错误条（开始对话 / 发送 / 结束失败都有明确文案）；发送失败把文本放回输入框；新增 `#mode-note` 本地模板提示；场景名显示中文并修正 `Daily Life` 图标 🏠（K-15）；`buildReport` 用中文场景名并转义。
- `coach.js` + `coach.html`：今日计划 / 能力概览 / 薄弱点 / 待复习 / 周报加载失败分别显示 `⚠️ 加载失败：原因`；AI 顾问「思考中…」失败时替换为「⚠️ 提问失败：原因」；导出失败在 `#export-status` 显示红字原因、成功显示绿字提示；全部动态内容经 `escapeHtml`（K-22）。
- `app.js`：统一 `api()` 封装——网络错误、非 2xx、非 JSON 都转成 `{error}`；提交失败显示「⚠️ 提交失败 + 原因 + 你的回答还保留在输入框里…」并恢复按钮，不再误渲染为「❌ 需要改进」；错题复习答对后 `mark_reviewed` 失败时在反馈卡追加提示；`loadStats` / `loadReview` 出现 `error` 时显示 `⚠️` 文案。
- `static/style.css`（`dialogue.html` 也引用它）新增配套样式：`.feedback.error-state`、`.global-error`、`.mode-note`、`.load-error`、`.export-status`；`dialogue.css` 未改。

---

## 4. 改动文件清单

> 对比基准：修复前源码快照 `/tmp/ea_v100_src`（与 V1.0 交付一致）。

| 文件 | 变更行数* | 改动摘要 | 关联编号 |
|---|---|---|---|
| `Sentence_Agent/auth.py` | 28 | `validate_csrf` 健壮化；新增 `get_csrf_token`、`build_logout_cookie_header` | K-01 |
| `Sentence_Agent/database.py` | 334 | 重写：`connection()` 上下文管理器、单次 schema 初始化、WAL、全部函数事务化、`update_session_level`、双 INSERT 同事务 | K-02 |
| `Sentence_Agent/server.py` | 548 | 重写路由：`/api/auth/csrf`、POST logout、页面 302、401 JSON、参数校验、`ApiError`、500 脱敏、`no-store` | K-01/03/04/10/13/14 |
| `Sentence_Agent/selector.py` | 22 | 裸连接改 `with db.connection()` | K-02 |
| `Sentence_Agent/coach_data.py` | 29 | 同上（3 处统计查询） | K-02 |
| `Sentence_Agent/coach_service.py` | 119 | 裸连接收口；`export_report` 纯文字化、`_ability_text` | K-02 / K-09 |
| `Sentence_Agent/dialogue_service.py` | 47 | 历史构建修正、`last_ai`、空输入守卫、`update_session_level`、`_extract_point` 标签映射 | K-05 / K-16 |
| `Sentence_Agent/ai_client.py` | 530 | 规则评分重写（7 类规则、命中必判错、词典化变形）；新增 `suggest_correction` | K-06 / K-07 |
| `Sentence_Agent/ai_service.py` | 109 | 8 场景 × 8 句模板、`_pick_prompt`、本地回复接入 `suggest_correction` | K-05 / K-06 |
| `Sentence_Agent/static/auth_helper.js` | 155 | 重写：CSRF 自动获取/注入/403 重试/401 跳登录/POST 退出 | K-01 |
| `Sentence_Agent/static/login.js` | 49 | 重写：`next` / `expired=1`、已登录直达、登录后跳 `/app` | K-01 / K-03 |
| `Sentence_Agent/static/public_home.js` | 18 | 已登录首页按钮改「进入学习区」→ `/app` | K-03 |
| `Sentence_Agent/static/app.js` | 65 | `api()` 封装、失败提示保留答案、`disabled=false` 恢复、空错题文案 | K-08 / P1 |
| `Sentence_Agent/static/dialogue.js` | 95 | 重写：全局错误条、失败回填、`mode-note`、中文场景名/图标 | K-06 / P1 / K-15 |
| `Sentence_Agent/static/dialogue.html` | 6 | 新增 `#global-error`、`#mode-note` | P1 |
| `Sentence_Agent/static/coach.js` | 202 | 重写：错误提示、`escapeHtml`、导出状态、提问失败提示 | P1 / K-22 |
| `Sentence_Agent/static/coach.html` | 1 | 新增 `#export-status` | P1 |
| `Sentence_Agent/static/style.css` | 17 | 错误态 / 提示条 / 导出状态样式 | P1 |
| `tests/*`（4 个脚本）+ `tests/results/*` | 新增 | 单元、故障注入、E2E、真浏览器脚本与原始结果 | 全部 |

\* 变更行数 = 与快照 `diff` 的 `<>` 行数，仅反映改动规模，不代表质量。

**未改动**：`English_Agent/data/*.json`（6 个知识库文件）、`Sentence_Agent/backup.py`、`start.sh`、`.env.example`、公开页 HTML（`public_*.html`）、`login.html`、`index.html`、`dialogue.css`（`dialogue.js` 用到的类名在 `style.css` 新增样式）、`voice_service.py`、`knowledge_base.py`。

---

## 5. 约束对照（用户明确要求的安全红线）

| 要求 | 落实情况 |
|---|---|
| 不要为方便关闭 CSRF | 所有非登录 POST 仍强制校验；无 token / 错 token / 跨会话 token / body 伪造均 403（K01-03/11/12，K01-B01/B10） |
| 不把令牌暴露给不可信第三方 | 令牌只在登录响应 JSON（同源脚本可读）和 `GET /api/auth/csrf`（需有效 HttpOnly 会话 Cookie，`no-store`）返回；不写 Cookie、不写 HTML、不进公开接口；`/api/auth/status`、`/api/public/progress`、`/`、`/login` 均不含 token（K01-14/15） |
| 不允许静默失败 | 前端所有失败路径（CSRF 失败、登录过期、网络错误、导出失败、AI 提问失败、对话失败）均有中文提示；`api()` 统一转 `{error}` |
| 不靠调大超时掩盖锁库 | 根治是"异常必回滚 + 连接必关闭"；故障注入异常后首写 0.001 s 成功（原 5.21 s 锁死） |
| 不改变原有英语学习逻辑 | 题型、题库、出题抽取、复习队列结构、周报字段、掌握度三档含义均未改；K-07 仅修正与规则本身矛盾的误判，未改动 `LLMScorer` 与 `DeepSeek` 调用路径 |
| 不新增付费服务 / 不部署公网 | 零新增第三方依赖（仍只用 Python 标准库），未启动隧道、未改 `start.sh` / `.env.example`、未安装任何软件 |
| 完成后暂停 | 服务未在 8000 端口启动，未做任何公网发布动作 |

---

## 6. 未修复项与已知限制

**未在本次范围内（P2，保持原状，后续可单独排期）**

| 编号 | 内容 | 说明 |
|---|---|---|
| K-11 | 登录限流可被伪造 `CF-Connecting-IP` 绕过 | 单机直连暂不受影响；公网部署前需加"仅信任 Cloudflare 头"开关 |
| K-12 | 缺 `X-Content-Type-Options` / `X-Frame-Options` / CSP 等响应头 | 未改 |
| K-14 | 仅修 TTS 空文本 400；`audio/` 临时文件不清理仍在 | 会继续累积（约 1–2 MB/天） |
| K-17 | 知识库 S090 与 S114 重复句子 | 按"不覆盖原始知识库"要求未动 |
| K-18 | 知识库无检索能力 | 功能建议，未做 |
| K-19 | 学习记录无修改/删除入口、删除不级联 | 未做 |
| K-20 | 登录会话只存内存，服务重启需重新登录 | 设计如此；现已配合 `expired=1` 明确提示并保留 `next` 回跳 |
| K-21 | 教练顾问只认固定关键词 | 未改 |
| K-23 | 首页「累计词汇 88」口径易误解 | 未改 |
| K-24 | 录音按钮无实际 ASR 功能 | 未改 |
| K-25 | 「学习时长(估算)」口径解释 | 导出报告已写估算口径；页面未改 |
| K-26 | 无持久化日志 / 审计 | 未做（异常堆栈仍只到终端/stderr） |

**已知限制 / 未验证项**

- **会话持久化**：会话与 CSRF token 存在服务进程内存。服务重启后所有旧 Cookie 失效 → 浏览器会被引导到 `/login?next=…&expired=1` 并明确提示（已实测 K01-26~K01-29），重新登录即可；不是静默失败。
- **`GET /api/auth/csrf` 的信任边界**：它依赖同源策略 + HttpOnly Cookie（`SameSite=Lax`），跨站页面无法读取响应；如果未来把站点放在不可信的同源子路径或允许 CORS，需要重新评估。
- **未实测路径**：DeepSeek 真实对话（本机无 Key，本地模板路径已全测）、`LLMScorer`、ASR、macOS `say` 实际出声、Safari / Firefox / 移动端、Cloudflare Tunnel + HTTPS + `FORCE_SECURE_COOKIE=1`、超过 6 线程的压测与 24h 长稳。
- **浏览器验证方式**：Chrome 159 headless（`--dump-dom` + 独立 profile 多次启动）驱动同源 fetch 完成登录、新标签页、刷新、重启、过期提示；未做人工图形界面点击、未测试音频自动播放限制。

---

## 7. 回滚方式

本次改动不涉及数据库结构变更（表结构、字段完全未动），回滚只需还原代码：

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
# 1) 停止服务（若正在运行）
# 2) 用修复前快照还原（或从 git/备份还原）
cp -R /tmp/ea_v100_src/Sentence_Agent/* .        # 仅代码，不含 study.db；/tmp 快照可能已清理，请以实际为准
```

真实数据备份与恢复流程见 `BACKUP_RESTORE_GUIDE.md`；本次备份位于 `backups/20261225_210854/`（含 `SHA256SUMS.txt`），校验与一致性核对见 `DATA_INTEGRITY_REPORT.md`。