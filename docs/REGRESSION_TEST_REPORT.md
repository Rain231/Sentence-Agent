# English Agent V1.0.1 回归测试报告（REGRESSION_TEST_REPORT）

> 测试日期：2026-12-25
> 被测版本：V1.0.1（修复前快照：`/tmp/ea_v100_src`）
> 结论：**四套脚本共 206 条通过记录，0 失败**
> （单元 58/58、数据库故障注入 7/7、端到端 HTTP 123/123、Chrome 真浏览器 18/18；端到端里的 `K02-FI` 是故障注入 7 条的汇总引用，不重复计数）。

---

## 1. 测试环境与隔离方式

| 项目 | 说明 |
|---|---|
| 操作系统 | macOS 15.7.9（Build 24G830） |
| Python | 3.14.7（仅标准库） |
| 浏览器 | Google Chrome 159.0.8154.113（`--headless=new --dump-dom`，独立临时 profile） |
| 被测代码 | 每次运行时复制 `Sentence_Agent`（排除 `study.db`、`audio/`、`__pycache__`、`api_usage.json`）与 `English_Agent/data` 到 `tempfile.mkdtemp(prefix="ea_v101_test_")` |
| 测试服务 | `python3 server.py <随机空闲端口>`，`OWNER_USERNAME=admin`、`OWNER_PASSWORD_HASH=<运行时生成>`、`FORCE_SECURE_COOKIE=0`、`DEEPSEEK_API_KEY=""`（强制本地模板） |
| 测试数据 | 临时副本里的全新空 `study.db`；**真实 `study.db` 与知识库从未被测试进程打开写入**（只做过只读 SHA256 / `mode=ro` 核对） |
| 清理 | 每个脚本结束 `terminate` 子进程并删除临时目录；日志与 JSON 结果保留在 `tests/results/` |
| 隔离探针 | K-02 故障注入再单独复制一份 `fault_only/Sentence_Agent`，与 HTTP 测试库互不影响 |

**复现命令**（在项目根目录 `/Users/admin/Documents/_rain/1-Projects/英语口语学习`）：

```bash
python3 tests/unit_rules_v101.py        # 单元回归：K-05 / K-06 / K-07
python3 tests/regression_v101.py        # 端到端 HTTP 回归（内部自动调用 db_fault_injection_v101.py）
python3 tests/browser_check_v101.py     # Chrome 真浏览器冒烟
```

---

## 2. 测试资产与结果

| 套件 | 脚本 | 检查对象 | 通过 / 总数 | 原始结果 |
|---|---|---|---|---|
| 单元回归 | `tests/unit_rules_v101.py` | 规则评分、本地纠错、模板轮换（不碰数据库） | **58 / 58** | `tests/results/unit_rules_v101.json` |
| K-02 故障注入 | `tests/db_fault_injection_v101.py` | 独立临时库的事务 / 回滚 / 并发 / 句柄 | **7 / 7** | `tests/results/db_fault_injection_v101.json`、`.log` |
| 端到端回归 | `tests/regression_v101.py` | 临时服务全部路由、业务流、并发、重启 | **123 / 123** | `tests/results/regression_v101.json`、`regression_v101_run.log`、`server_v101.log` |
| 真浏览器 | `tests/browser_check_v101.py` | Chrome 同源 fetch + Cookie + sessionStorage + 重启 | **18 / 18** | `tests/results/browser_check_v101.json` |
| 修复前基线 | 快照重跑（一次性） | V1.0 旧代码对照 | 全部复现（预期） | `tests/results/baseline_v100_repro.log` |

---

## 3. 授权要求的回归项 → 用例映射

| # | 授权要求的测试项 | 对应实际用例（均实际执行） | 结果 |
|---|---|---|---|
| 1 | 登录、退出、重新登录 | `K01-00/01/02`（登录）、`K01-17~22`（退出 + 清 Cookie + 旧会话失效）、`K01-23/24`（重新登录并提交成功）、`K01-32`（限流）、`K01-B01~B03` | ✅ |
| 2 | 新开标签页 | `K01-03`（无 token 403 明确提示）、`K01-04`（取回同一 token）、`K01-05`（带 token 提交 200）、`K01-B01~B03`（Chrome） | ✅ |
| 3 | 刷新页面 | `K01-06`（同 Cookie 同 token 再提交 200）、`K01-B04`（从 sessionStorage 读回 token 提交 200） | ✅ |
| 4 | 浏览器重启后的会话行为 | `K01-07~10`（仅持久 Cookie：`/app` 200 → 取 token → 提交 200）、`K01-B05~B08`（Chrome 重启后首页「进入学习区」、`/app` `/dialogue` `/coach` 直达）、`K01-B09~B11`（重启后新标签页无 token 403 → 取 token → 200）、`K01-25~31`（服务重启后旧 Cookie 失效并提示过期、重新登录恢复） | ✅ |
| 5 | CSRF 攻击拦截 | `K01-03`（无 token 403）、`K01-11`（错 token 403）、`K01-12`（他人 token 403）、`K01-18`（无 CSRF 退出 403 且会话仍有效）、`K01-17`（GET 退出 405）、`K01-B01/B10`（真浏览器无 token 403） | ✅ |
| 6 | 非法字段提交 | `K10-01~K10-24` 共 38 条：非法/空/非 UTF-8 JSON、>1MB 413、`mode=None/hack`、数字 answer、空 answer、缺 question、`independent="yes"`、超长字段、`session_id="abc"`、`error_id="1 OR 1=1"`、level=99、minutes=-5、tts 空文本/越界，全部 400/404/413 且记录数不变 | ✅ |
| 7 | 数据库异常后再次写入 | `F1`（异常后立即写入 0.001s）、`F2`（25 轮交替 0.029s）、`F3/F4`（回滚）、`F5`（并发 80 条 locked=0）、`F6`（句柄 0）、`F7`（integrity ok）、`K02-01`（HTTP 500 后立即 200，0.001s）、`K02-02`（6×5 并发 30/30） | ✅ |
| 8 | 造句记录保存 | `D-01`（正确判对入库）、`D-02`（total +3 / error_bank +2 / correct +1）、`K01-05/24/31`、`J-01`（临时库 `practice_records=40` 与 `/api/stats` 一致、integrity ok） | ✅ |
| 9 | 错题记录保存 | `K07-HTTP-01/02`（错句入错题本）、`D-03`（2 条字段完整）、`D-04`（复习出题带 error_id）、`D-05~D-07`（review_count 0→1→2 持久化）、`J-02`（error_bank=2、max_review=2） | ✅ |
| 10 | 口语对话 | `K05-01`（开始）、`K06-HTTP-01`（8 轮 5 例纠错全对）、`K05-02`（前 8 句不重复、无连续重复）、`K05-03`（回绕不重复）、`F-01`（结束报告 total_turns=10 / corrections=5 / not_understood=1）、`F-02`（ended=1）、`J-03`（对话 10 轮落库） | ✅ |
| 11 | 学习报告 | `G-01~G-06`（summary / abilities / review / weekly / plan 20 与 30 分钟 / advice）、`K09-01`（导出 747 字纯文字无 JSON）、`K09-02`（完成题目/正确率/周环比/口语训练文字行） | ✅ |
| 12 | 未登录访问私人 API | `K04-04`（16 个 GET API 全部 401 JSON：`error=unauthorized`、`redirect=/login`、有 `message`）、`K04-05`（POST submit 401）、`K04-01~03`（私人页 302）、`K04-B01`（Chrome 落登录页）、`PUB-01~03`（公开接口正常且无泄露） | ✅ |

---

## 4. 关键实际输出摘录

### 4.1 K-02 故障注入（独立临时库）

| 用例 | 实际输出（来自 `db_fault_injection_v101.json`） |
|---|---|
| F1 异常后立即正常写入 | `raised=True(IntegrityError, 0.001s), normal_ok=True (0.001s)` |
| F2 25 轮交替 | `ok=25/25, 新增记录=25, 总耗时=0.029s` |
| F3 with 内抛错回滚 | `propagated=True, 记录数 26->26` |
| F4 两 INSERT 第二条失败 | `failed=True, practice 26->26, error_bank 0->0` |
| F5 并发 8 线程×10 + 并发异常 | `ok=80, locked=0, 新增=80, 耗时=0.033s, errors=[]` |
| F6 残留句柄 | `lsof 句柄数=0; 残留 WAL 文件=[]` |
| F7 integrity_check | `integrity=ok, practice_records=106, error_bank=0, base=0` |

### 4.2 端到端关键输出

| 用例 | 实际输出摘要 |
|---|---|
| `K01-01` 登录 Set-Cookie | `session=…; HttpOnly; Path=/; Max-Age=604800; SameSite=Lax`，`csrf_token` 43 字符，与 Cookie 不同值 |
| `K02-01` 500 之后立即提交 | `status=200 elapsed=0.001s total=8`（500 响应体仅为 `{"error":"服务器内部错误，请稍后重试"}`，不含堆栈） |
| `K02-02` 并发提交 | `ok=30/30 耗时=0.02s bad=[]` |
| `K02-03/04` 服务端句柄 | `handles=0` / `handles=0` |
| `K09-01` 导出报告 | `len=747 no_json=True has_parts=True` |
| `G-05` 默认计划 | `total=20 sum=20`；`K10-24` 30 分钟 → `total=30 sum=30` |
| `J-01` 临时库最终核对 | `integrity=ok counts={'practice_records': 40, 'error_bank': 2, 'dialogue_sessions': 1, 'dialogue_turns': 10, 'weak_points': 5} expected=40` |

### 4.3 真浏览器（Chrome 159）关键输出

- 第 1 次启动（登录 → 清 sessionStorage 模拟新标签页 → 取 token → 提交 → 模拟刷新）：
  `{"anon_stats_status": 401, "bad_login_status": 401, "login_status": 200, "login_ok": true, "cookie_visible_to_js": false, "newtab_no_token_status": 403, "newtab_no_token_error": "安全校验失败（CSRF 令牌无效或已过期），请刷新页面后重试", "csrf_status": 200, "csrf_len": 43, "newtab_token_submit_status": 200, "newtab_token_submit_correct": true, "refresh_token_submit_status": 200}`
- 第 2 次启动（同一 Chrome profile = 浏览器重启，进程已退出再拉起）：`/` 首页出现「进入学习区」；`/app`、`/dialogue`、`/coach` 均直接进入训练页（未被踢回登录页）。
- 第 3 次启动（重启后的新标签页）：`{"sessionstorage_token_after_restart": null, "status_after_restart": true, "restart_no_token_status": 403, "restart_csrf_len": 43, "restart_token_submit_status": 200, "restart_token_submit_correct": true}`
- 全新 profile（未登录）：`/login?expired=1` 页面出现「登录已过期」文案；`/app` 落到登录表单；`/` 不显示「进入学习区」。

### 4.4 修复前基线复现（`baseline_v100_repro.log` 实际内容）

```
[K-07] 'She drinking milk every morning.' -> correct=True  explanation='很好，基本正确！可以再注意一下表达的自然度。'
[K-07] 'I likes apples.'                    -> correct=True
[K-07] 'She drinks milks every morning.'    -> correct=True
[K-07] 'She every morning drinks milk.'     -> correct=False error_types=['主谓一致'] explanation='「she every」：…如 everies。'
[K-07] "He don't like apples."              -> correct=False error_types=['主谓一致'] explanation='「he don」：…如 dons。'
[K-06] 'I goes to school yesterday' -> correction='' ；'She drinking milk' -> correction=''
[K-02] ① 非法写入抛出: IntegrityError: NOT NULL constraint failed: practice_records.mode
[K-02] ② 紧随其后的正常写入失败: OperationalError: database is locked，耗时 5.21s
```

修复后同一组输入的结果见 `unit_rules_v101.json`（K07 26 项、K06 21 项全部通过）与 `db_fault_injection_v101.json`（F1 0.001s）。

---

## 5. 测试局限（如实声明）

1. **未测外部大模型路径**：本机无 `DEEPSEEK_API_KEY`，`_call_deepseek`、`LLMScorer` 未实际调用；所有口语与评分测试走本地规则/模板路径。
2. **未测 ASR 与语音播放**：`voice_service` 的 TTS 合成与录音未驱动（tts 只测了参数校验路径）；`say` 真实出声未验证。
3. **浏览器验证方式**：Chrome headless `--dump-dom` + 临时测试页同源 fetch（通过临时副本的 `/about`、`/method` 公开路由承载，真实项目文件未改），不是人工图形界面点击；未测 Safari / Firefox / 移动端。
4. **并发规模**：HTTP 并发 6 线程 × 5 条、DB 层 8 线程 × 10 条；未做更大规模压测与 24 小时长稳。
5. **公网链路**：未部署 Cloudflare Tunnel，HTTPS + `FORCE_SECURE_COOKIE=1` 的真实链路未测。
6. **服务重启后会话失效** 属既定设计（会话存内存，K-20 未修），只验证了"失效时提示明确、可重新登录、可回跳原页面"。

---

## 附录 A：全量用例明细（由测试结果 JSON 自动生成）

### A.1 单元回归（`tests/unit_rules_v101.py`，58/58）

| 用例ID | 检查内容 | 结果 |
|---|---|---|
| `K07-P01` | 正确句应判对：She drinks milk every morning. | ✅ 通过 |
| `K07-P02` | 正确句应判对：I have a few apples. | ✅ 通过 |
| `K07-P03` | 正确句应判对：I want something to drink. | ✅ 通过 |
| `K07-P04` | 正确句应判对：Let us go to school. | ✅ 通过 |
| `K07-P05` | 正确句应判对：She can drink milk. | ✅ 通过 |
| `K07-P06` | 正确句应判对：He is like his father. | ✅ 通过 |
| `K07-P07` | 正确句应判对：I like apples. | ✅ 通过 |
| `K07-P08` | 正确句应判对：She likes milk. | ✅ 通过 |
| `K07-P09` | 正确句应判对：They have a little water. | ✅ 通过 |
| `K07-P10` | 正确句应判对：He drinks milk every morning. | ✅ 通过 |
| `K07-P11` | 正确句应判对：She is drinking milk now. | ✅ 通过 |
| `K07-P12` | 正确句应判对：I go to school every day. | ✅ 通过 |
| `K07-P13` | 正确句应判对：He doesn't like apples. | ✅ 通过 |
| `K07-N01` | 错句应判错：She drinking milk every morning. | ✅ 通过 |
| `K07-N02` | 错句应判错：I likes apples. | ✅ 通过 |
| `K07-N03` | 错句应判错：She drinks milks every morning. | ✅ 通过 |
| `K07-N04` | 错句应判错：He don't like apples. | ✅ 通过 |
| `K07-N05` | 错句应判错：He go to school every day. | ✅ 通过 |
| `K07-N06` | 错句应判错：I am agree. | ✅ 通过 |
| `K07-N07` | 错句应判错：I very like apples. | ✅ 通过 |
| `K07-N08` | 错句应判错：She is drink milk. | ✅ 通过 |
| `K07-N09` | 错句应判错：I want eating apples. | ✅ 通过 |
| `K07-N10` | 错句应判错：I goes to school yesterday. | ✅ 通过 |
| `K07-N11` | 错句应判错：She is drinking milk every morning. | ✅ 通过 |
| `K07-N12` | 语序错句应判错且不产生假词形 | ✅ 通过 |
| `K07-E01` | 完全一致判对 | ✅ 通过 |
| `K06-C01` | 纠错：I goes to school yesterday | ✅ 通过 |
| `K06-C01-idem` | 二次纠错应无改动：I went to school yesterday. | ✅ 通过 |
| `K06-C02` | 纠错：She drinking milk | ✅ 通过 |
| `K06-C02-idem` | 二次纠错应无改动：She is drinking milk. | ✅ 通过 |
| `K06-C03` | 纠错：I go to home now | ✅ 通过 |
| `K06-C03-idem` | 二次纠错应无改动：I go home now. | ✅ 通过 |
| `K06-C04` | 纠错：He don't like apples | ✅ 通过 |
| `K06-C04-idem` | 二次纠错应无改动：He doesn't like apples. | ✅ 通过 |
| `K06-C05` | 纠错：She drinks milks every morning | ✅ 通过 |
| `K06-C05-idem` | 二次纠错应无改动：She drinks milk every morning. | ✅ 通过 |
| `K06-C06` | 纠错：I am agree | ✅ 通过 |
| `K06-C06-idem` | 二次纠错应无改动：I agree. | ✅ 通过 |
| `K06-C07` | 纠错：I very like apples | ✅ 通过 |
| `K06-C07-idem` | 二次纠错应无改动：I like apples very much. | ✅ 通过 |
| `K06-C08` | 纠错：She is drink milk. | ✅ 通过 |
| `K06-C08-idem` | 二次纠错应无改动：She is drinking milk. | ✅ 通过 |
| `K06-C09` | 纠错：I want eating apples. | ✅ 通过 |
| `K06-C09-idem` | 二次纠错应无改动：I want to eat apples. | ✅ 通过 |
| `K06-N01` | 无把握不纠错：She every morning drinks milk | ✅ 通过 |
| `K06-N02` | 无把握不纠错：I like apples. | ✅ 通过 |
| `K06-N03` | 无把握不纠错：She drinks milk every morning. | ✅ 通过 |
| `K05-00` | 模板场景数为 8（期望 8） | ✅ 通过 |
| `K05-Greeting` | 场景 Greeting 模板结构+轮换 | ✅ 通过 |
| `K05-Airport` | 场景 Airport 模板结构+轮换 | ✅ 通过 |
| `K05-Hotel` | 场景 Hotel 模板结构+轮换 | ✅ 通过 |
| `K05-Restaurant` | 场景 Restaurant 模板结构+轮换 | ✅ 通过 |
| `K05-Shopping` | 场景 Shopping 模板结构+轮换 | ✅ 通过 |
| `K05-Daily Life` | 场景 Daily Life 模板结构+轮换 | ✅ 通过 |
| `K05-Work` | 场景 Work 模板结构+轮换 | ✅ 通过 |
| `K05-Travel` | 场景 Travel 模板结构+轮换 | ✅ 通过 |
| `K05-OPEN` | 开场白后的第一句不与开场白重复 | ✅ 通过 |
| `K05-K06-REPLY` | _local_reply 复用本地纠错且结构不变 | ✅ 通过 |

### A.2 数据库故障注入（`tests/db_fault_injection_v101.py`，7/7）

| 用例ID | 检查内容 | 结果 |
|---|---|---|
| `F1` | 异常写入(mode=None)抛错后立即正常写入成功 | ✅ 通过 |
| `F2` | 25 轮异常+正常交替写入全部成功 | ✅ 通过 |
| `F3` | with connection(): 写入后抛异常自动回滚 | ✅ 通过 |
| `F4` | 同一事务两条 INSERT 第二条失败 → 第一条一起回滚 | ✅ 通过 |
| `F5` | 并发写入 8 线程×10 条 + 并发异常注入 | ✅ 通过 |
| `F6` | 无残留 study.db 打开句柄 | ✅ 通过 |
| `F7` | PRAGMA integrity_check = ok | ✅ 通过 |

### A.3 端到端 HTTP 回归（`tests/regression_v101.py`，123/123）

| 用例ID | 检查内容 | 结果 |
|---|---|---|
| `K02-FI` | 数据库故障注入 7 项全部通过 | ✅ 通过 |
| `K03-01` | 公开首页 GET / → 200 | ✅ 通过 |
| `K03-02` | 登录页 GET /login → 200 且引用 login.js | ✅ 通过 |
| `K04-01` | 未登录访问 /app → 302 /login?next=%2Fapp（无 expired） | ✅ 通过 |
| `K04-02` | 未登录访问 /dialogue → 302 /login?next=%2Fdialogue | ✅ 通过 |
| `K04-03` | 未登录访问 /coach → 302 /login?next=%2Fcoach | ✅ 通过 |
| `K04-04` | 未登录访问 16 个私人 GET API → 全部 401 JSON | ✅ 通过 |
| `K04-05` | 未登录 POST /api/submit → 401 | ✅ 通过 |
| `PUB-01` | 公开 /api/health → 200 | ✅ 通过 |
| `PUB-02` | 公开 /api/public/progress → 200 且不含 csrf/题目原文 | ✅ 通过 |
| `PUB-03` | 未登录 /api/auth/status → authenticated=False，无 csrf | ✅ 通过 |
| `K01-00` | 错误密码登录 → 401 明确提示 | ✅ 通过 |
| `K01-01` | 正确登录 → 200 + csrf_token + 安全 Set-Cookie | ✅ 通过 |
| `K01-02` | CSRF token 与 session cookie 不同值、响应 no-store | ✅ 通过 |
| `K01-03` | 新标签页无 token 提交 → 403 明确错误（不是静默失败） | ✅ 通过 |
| `K01-04` | 新标签页 GET /api/auth/csrf → 取回同一 token，no-store | ✅ 通过 |
| `K01-05` | 新标签页带 X-CSRF-Token 提交造句 → 200 判对并入库 | ✅ 通过 |
| `K01-06` | 刷新页面（同 Cookie 同 token）再次提交 → 200 | ✅ 通过 |
| `K01-07` | 浏览器重启：仅凭持久 Cookie 访问 /app → 200 | ✅ 通过 |
| `K01-08` | 浏览器重启：/api/auth/status → authenticated=True | ✅ 通过 |
| `K01-09` | 浏览器重启：GET /api/auth/csrf → 200 重新拿到 token | ✅ 通过 |
| `K01-10` | 浏览器重启：带 token 提交造句 → 200 | ✅ 通过 |
| `K01-11` | 错误 CSRF token → 403 | ✅ 通过 |
| `K01-12` | 用其他会话的 CSRF token → 403（会话绑定） | ✅ 通过 |
| `K01-13` | JSON 体 csrf_token（无头部）→ 200（兼容路径） | ✅ 通过 |
| `K01-14` | 公开 API 不泄露 CSRF token / 会话信息 | ✅ 通过 |
| `K01-15` | 公开页面 HTML 不内嵌 CSRF token | ✅ 通过 |
| `K01-16` | 未登录 GET /api/auth/csrf → 401 | ✅ 通过 |
| `P1-01` | login.js：读取 next/expired、已登录跳转、写 token 后跳目标页 | ✅ 通过 |
| `P1-02` | login.js：登录过期文案明确 | ✅ 通过 |
| `P1-03` | auth_helper.js：统一注入 CSRF、403 重取重试、401 跳登录、POST 退出 | ✅ 通过 |
| `K03-03` | public_home.js：已登录时首页按钮改为「进入学习区」→ /app | ✅ 通过 |
| `K08-01` | app.js：切题恢复输入框、提交失败显示明确错误且不丢答案 | ✅ 通过 |
| `P1-04` | dialogue.js：全局错误条、本地模板提示、失败回填输入框 | ✅ 通过 |
| `P1-05` | dialogue.html 含 #global-error 与 #mode-note 元素 | ✅ 通过 |
| `P1-06` | coach.js：加载失败提示、导出失败提示、HTML 转义、提问失败提示 | ✅ 通过 |
| `P1-07` | coach.html 含 #export-status 元素 | ✅ 通过 |
| `D-01` | 正确造句提交 → 200 / correct=True / mastery=已掌握 | ✅ 通过 |
| `K07-HTTP-01` | 错句提交 → 200 / correct=False / 命中 be 动词 规则 | ✅ 通过 |
| `K07-HTTP-02` | I goes to school yesterday → 判错且指出主谓一致+过去式 | ✅ 通过 |
| `D-02` | 学习统计：total +3，error_bank +2，正确率同步 | ✅ 通过 |
| `D-03` | 错题列表返回 2 条，字段完整（question/reference/error_reason/review_count） | ✅ 通过 |
| `D-04` | 错题复习出题 GET /api/question?mode=review → 带 error_id | ✅ 通过 |
| `D-05` | mark_reviewed 正常 → 200 ok，review_count 变 1 | ✅ 通过 |
| `D-06` | 复习计数持久化 review_count == 1 | ✅ 通过 |
| `D-07` | 再次复习 → review_count == 2 | ✅ 通过 |
| `D-08` | 不存在的 error_id → 404 明确提示 | ✅ 通过 |
| `K10-01` | 非法 JSON → 400「请求格式错误」 | ✅ 通过 |
| `K10-02` | 空请求体 → 400 字段校验提示（不写垃圾记录） | ✅ 通过 |
| `K10-03` | 非 UTF-8 请求体 → 400 | ✅ 通过 |
| `K10-04` | submit mode=None → 400 | ✅ 通过 |
| `K10-05` | submit mode=hack → 400 | ✅ 通过 |
| `K10-06` | submit answer=123(数字) → 400 | ✅ 通过 |
| `K10-07` | submit answer 全空格 → 400 | ✅ 通过 |
| `K10-08` | submit question 缺失 → 400 | ✅ 通过 |
| `K10-09` | submit independent='yes'(非布尔) → 400 | ✅ 通过 |
| `K10-10` | submit reference 超长(3000字) → 400 | ✅ 通过 |
| `K10-11` | submit answer 超长(3000字) → 400 | ✅ 通过 |
| `K10-12` | 请求体 >1MB → 413 | ✅ 通过 |
| `K10-13a` | dialogue/start 未知场景 → 400 | ✅ 通过 |
| `K10-13b` | dialogue/start level=99 → 400 | ✅ 通过 |
| `K10-13c` | dialogue/start level='x' → 400 | ✅ 通过 |
| `K10-14a` | dialogue/message session_id='abc' → 400 | ✅ 通过 |
| `K10-14b` | dialogue/message 会话不存在 → 404 | ✅ 通过 |
| `K10-14c` | dialogue/message 空文本 → 400 | ✅ 通过 |
| `K10-14d` | dialogue/message text=数字 → 400 | ✅ 通过 |
| `K10-14e` | dialogue/message signals 非对象 → 400 | ✅ 通过 |
| `K10-15` | dialogue/end 不存在会话 → 404 | ✅ 通过 |
| `K10-16a` | tts 空文本 → 400（不再调用合成） | ✅ 通过 |
| `K10-16b` | tts 文本超长 → 400 | ✅ 通过 |
| `K10-16c` | tts rate 越界 → 400 | ✅ 通过 |
| `K10-17-负数` | plan minutes=-5 → 400 | ✅ 通过 |
| `K10-17-非数字` | plan minutes=abc → 400 | ✅ 通过 |
| `K10-17-过大` | plan minutes=999 → 400 | ✅ 通过 |
| `K10-17-过小` | plan minutes=1 → 400 | ✅ 通过 |
| `K10-18a` | mark_reviewed error_id='1 OR 1=1' → 400（不是 500/断连） | ✅ 通过 |
| `K10-18b` | mark_reviewed error_id=0 → 400 | ✅ 通过 |
| `K10-19a` | coach/advice question 非字符串 → 400 | ✅ 通过 |
| `K10-19b` | coach/advice 问题超长 → 400 | ✅ 通过 |
| `K10-20a` | 未知 GET API → 404 JSON | ✅ 通过 |
| `K10-20b` | 未知 POST API（带 CSRF）→ 404 JSON | ✅ 通过 |
| `K10-21` | 全部非法输入之后：练习记录数不变、无垃圾数据 | ✅ 通过 |
| `K10-22` | 内部异常 → 500 统一文案，不泄露堆栈/异常类名 | ✅ 通过 |
| `K02-01` | 500 异常后立即正常提交 → 200 且 <1 秒（连接已回滚关闭，不锁库） | ✅ 通过 |
| `K10-23` | 异常堆栈只写服务端日志，不出现在响应中 | ✅ 通过 |
| `K05-01` | 开始口语对话 → 200 / session_id / 开场白 / 本地模板 used_llm=False | ✅ 通过 |
| `K06-HTTP-01` | 8 轮口语消息中纠错 5 例全部正确，正确句/听不懂不误纠 | ✅ 通过 |
| `K05-02` | 9 句 AI 提问（开场+8轮）前 8 句互不重复、全程无连续重复 | ✅ 通过 |
| `K05-03` | 轮换回绕后仍不连续重复上一句 | ✅ 通过 |
| `P1-08` | 薄弱点标签干净（来自纠错说明映射，不是乱码片段） | ✅ 通过 |
| `F-01` | 结束对话生成报告 → 200：total_turns/correction_count/suggestion | ✅ 通过 |
| `F-02` | 会话已标记结束 ended=1 并保存建议 | ✅ 通过 |
| `G-01` | /api/coach/summary → 200 JSON | ✅ 通过 |
| `G-02` | /api/coach/abilities → 200 JSON | ✅ 通过 |
| `G-03` | /api/coach/review → 200 JSON | ✅ 通过 |
| `G-04` | /api/coach/weekly → 200 JSON | ✅ 通过 |
| `G-05` | 默认计划 20 分钟且各任务分钟之和 == total_minutes | ✅ 通过 |
| `K10-24` | plan?minutes=30 → 200 且 total_minutes == 30 | ✅ 通过 |
| `K09-01` | 导出报告为纯文字 Markdown（无原始 JSON/花括号），结构完整 | ✅ 通过 |
| `K09-02` | 导出报告含「本周报告」文字行与环比（完成题目/正确率/口语次数） | ✅ 通过 |
| `G-06` | AI 顾问提问 → 200 且给文字回答 | ✅ 通过 |
| `K02-02` | 6 线程×5 并发提交全部 200，记录数准确，无锁超时 | ✅ 通过 |
| `K02-03` | 服务端空闲时 lsof 无残留 study.db 打开句柄 | ✅ 通过 |
| `K01-17` | GET /api/auth/logout → 405（退出必须 POST + CSRF） | ✅ 通过 |
| `K01-18` | 无 CSRF 的 POST logout → 403，会话仍有效 | ✅ 通过 |
| `K01-19` | 带 CSRF 退出 → 200 + 清除 Cookie（Max-Age=0） | ✅ 通过 |
| `K01-20` | 退出后旧 Cookie 访问 /app → 302 登录页并提示过期 | ✅ 通过 |
| `K01-21` | 退出后旧 Cookie 取 token → 401 | ✅ 通过 |
| `K01-22` | 退出后 /api/auth/status → authenticated=False | ✅ 通过 |
| `K01-23` | 退出后重新登录 → 200 且拿到新会话与新 token | ✅ 通过 |
| `K01-24` | 重新登录后提交造句 → 200 | ✅ 通过 |
| `K01-25` | 服务重启后 /api/health → 200 | ✅ 通过 |
| `K01-26` | 重启后旧 Cookie 访问 /app → 302 /login?next=%2Fapp&expired=1 | ✅ 通过 |
| `K01-27` | 重启后旧 Cookie 调私人 API → 401 JSON | ✅ 通过 |
| `K01-28` | 重启后旧 Cookie 取 token → 401 | ✅ 通过 |
| `K01-29` | 重启后 /api/auth/status → authenticated=False | ✅ 通过 |
| `K01-30` | 重启后重新登录 → /app 200 | ✅ 通过 |
| `K01-31` | 重启后重新登录 → 提交造句 200 | ✅ 通过 |
| `K01-32` | 登录限流：同一用户名连续失败 5 次后第 6 次被拒绝并提示稍后再试 | ✅ 通过 |
| `K02-04` | 全部测试结束时服务端 lsof 无残留 study.db 打开句柄 | ✅ 通过 |
| `J-01` | 临时库 integrity_check=ok，practice_records 计数与服务端统计一致 | ✅ 通过 |
| `J-02` | 临时库：error_bank=2 且 review_count 最大为 2（复习记录保留） | ✅ 通过 |
| `J-03` | 临时库：口语 1 次会话 / 10 轮对话 / 薄弱点 >=4 类 | ✅ 通过 |

### A.4 Chrome 真浏览器检查（`tests/browser_check_v101.py`，18/18）

| 用例ID | 检查内容 | 结果 |
|---|---|---|
| `B-00` | Chrome headless 运行测试页并回传结果 | ✅ 通过 |
| `B-01` | 匿名调 /api/stats → 401 | ✅ 通过 |
| `B-02` | 错误密码登录 → 401 | ✅ 通过 |
| `B-03` | 真实浏览器登录 → 200 且 HttpOnly Cookie 对 JS 不可见 | ✅ 通过 |
| `K01-B01` | 新标签页（无 token）提交 → 403 并返回中文 CSRF 错误提示 | ✅ 通过 |
| `K01-B02` | 新标签页 GET /api/auth/csrf → 200 取回 token | ✅ 通过 |
| `K01-B03` | 新标签页带 X-CSRF-Token 提交 → 200 判对 | ✅ 通过 |
| `K01-B04` | 刷新页面（从 sessionStorage 读回 token）再次提交 → 200 | ✅ 通过 |
| `K01-B05` | 浏览器重启后（同 profile）访问首页 → 按钮已变为「进入学习区」→ /app | ✅ 通过 |
| `K01-B06` | 浏览器重启后访问 /app → 直接进入造句训练页（未被踢回登录页） | ✅ 通过 |
| `K01-B07` | 浏览器重启后访问 /dialogue → 进入口语陪练页 | ✅ 通过 |
| `K01-B08` | 浏览器重启后访问 /coach → 进入学习教练页 | ✅ 通过 |
| `K01-B09` | 重启后新标签页 sessionStorage 无 token，但仍为已登录状态 | ✅ 通过 |
| `K01-B10` | 重启后新标签页无 token 提交 → 403（不静默失败） | ✅ 通过 |
| `K01-B11` | 重启后新标签页取 token → 带 token 提交 → 200 判对 | ✅ 通过 |
| `P1-B01` | 登录页 ?expired=1 显示「登录已过期」明确提示 | ✅ 通过 |
| `K04-B01` | 全新浏览器（无 Cookie）访问 /app → 自动落到登录页 | ✅ 通过 |
| `K03-B01` | 未登录访问首页 → 显示登录入口（不是「进入学习区」） | ✅ 通过 |
