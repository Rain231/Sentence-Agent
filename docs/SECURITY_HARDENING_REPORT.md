# English Agent V1.1 安全收尾报告（SECURITY_HARDENING_REPORT）

> 日期：2026-12-25
> 范围：**K-11 登录限流 IP 信任机制 → K-12 安全响应头 → K-14 TTS 临时文件清理**（仅此三项）
> 约束：不改现有登录流程与英语训练逻辑；不关闭 CSRF；不信任客户端任意传入的 `CF-Connecting-IP`；不删除正在使用的 TTS 文件；不公网部署；不新增付费服务；不用真实数据库做破坏性测试。
> 结论：三项全部完成并实测通过。新增两套 V1.1 测试 + 重跑四套 V1.0.1 回归，**共 289 条通过记录、0 失败**（去重后 288 条，见 §5 说明）；真实 `study.db`、6 个知识库 JSON 与真实 `audio/` 目录全程零改动。

---

## 1. 结果总览

| 编号 | 问题摘要 | 修复措施 | 涉及文件 | 验证证据 |
|---|---|---|---|---|
| K-11 | 无条件信任 `CF-Connecting-IP`，换头即可绕过限流；限流仅按 `IP\|用户名` 计数 | 新增 `resolve_client_ip()`：默认不信任任何代理头；仅 `TRUST_PROXY=1` 且直连对端 ∈ `TRUSTED_PROXIES` 时才采用合法 `CF-Connecting-IP`；不读 `X-Forwarded-For`。auth 增加「同 IP 跨用户名 20 次/5 分钟」全局限流 | `Sentence_Agent/server.py`、`auth.py`、`.env.example` | K11-U01~U19、K11-H01~H11 |
| K-12 | 缺 `X-Content-Type-Options` / `X-Frame-Options` / CSP / `Referrer-Policy` 等安全头 | 覆写 `end_headers()`，所有响应（JSON/HTML/静态/302/401/404/405/500）统一加安全头；CSP 仅允许同源脚本；HTTPS 模式下额外下发 HSTS；把 `dialogue.js` 里唯一一处内联 `onclick` 改为事件监听 | `server.py`、`static/dialogue.js` | K12-S01~S04、K12-H01~H12、CSP-B01~B13、K12-B01~B02 |
| K-14 | 每次 TTS 合成永久遗留 `.aiff` + `.wav`；未防护正在使用的文件；`say` 文本以 `-` 开头可能被当选项 | 合成读完立即删除中间文件；新增 `cleanup_audio()`（跳过在用文件/保留期内新文件/符号链接/非目标文件）+ 自动清理 + `--cleanup` CLI；`say` 加 `--` 分隔 | `Sentence_Agent/voice_service.py`、`.env.example` | K14-U01~U14、K14-H01~H04 |

**改动文件清单（全部为代码与文档；未改知识库、未改真实数据库）**

| 文件 | 改动性质 |
|---|---|
| `Sentence_Agent/server.py` | 导入 `ipaddress`；新增 `TRUST_PROXY` / `TRUSTED_PROXIES` / `CSP_POLICY` / `_normalize_ip()` / `resolve_client_ip()`；改写 `_get_client_ip()`；新增 `_security_headers()` 与 `end_headers()` |
| `Sentence_Agent/auth.py` | 新增 `_MAX_IP_FAILURES=20`、`_ip_fail_records`、`is_ip_rate_limited()`；`is_rate_limited / record_failure / clear_failures` 纳入 IP 全局计数；未改 `try_login` 流程与返回码 |
| `Sentence_Agent/voice_service.py` | 增加 `AUDIO_DIR` 可配置与活跃文件登记；`synthesize_to_base64()` 用 `try/finally` 读后即删；新增 `cleanup_audio()`、`_maybe_auto_cleanup()`、`--cleanup` CLI；`say` 命令加 `--` |
| `Sentence_Agent/static/dialogue.js` | 仅 2 处：学习报告「再来一段对话」按钮由内联 `onclick="location.reload()"` 改为 `id="restart-btn"` + `addEventListener`（CSP 合规）；训练逻辑未动 |
| `Sentence_Agent/.env.example` | 追加 `TRUST_PROXY`、`TRUSTED_PROXIES`、`TTS_KEEP_HOURS` 注释说明 |
| `tests/security_hardening_v11.py`、`tests/browser_check_v11.py` | 新增 V1.1 验证脚本（只在 `/tmp` 临时副本运行） |
| `tests/browser_check_v101.py` | 适配 CSP：临时测试页内联脚本改为同源外部 JS，并新增 2 条 CSP 无违规断言（18 → 20 条） |
| `docs/SECURITY_HARDENING_REPORT.md` 等 4 份文档 | 本次交付 |

---

## 2. K-11 登录限流 IP 信任机制

### 2.1 修复前问题（来自 `KNOWN_ISSUES.md` L3/L4 实测）

- `_get_client_ip()` 直接返回请求头 `CF-Connecting-IP`。任何客户端每次换一个伪造值，就换了一个限流桶，5 次锁定形同虚设。
- 限流键只有 `IP|用户名`：换用户名逐个猜也能绕过，缺按 IP 的全局冷却。

### 2.2 修复后的判定规则（`server.py:108` `resolve_client_ip`）

| 条件 | 结果 |
|---|---|
| 默认（`TRUST_PROXY` 未设或 ≠ `1`） | **忽略 `CF-Connecting-IP`**，使用 TCP 直连对端地址 `client_address[0]` |
| `TRUST_PROXY=1`，但直连对端 ∉ `TRUSTED_PROXIES` | 仍然忽略该头（防伪造来源绕过） |
| `TRUST_PROXY=1` 且对端 ∈ `TRUSTED_PROXIES`（默认 `127.0.0.1,::1`，即本机 cloudflared） | 仅当 `CF-Connecting-IP` 是**单个合法 IP** 时采用；规范化 `::ffff:a.b.c.d` → `a.b.c.d` |
| 代理头非法（空、非 IP 文本、逗号多值、超长、空格） | 回落直连对端地址 |
| `X-Forwarded-For` 等其它头 | **一律不读取** |
| 对端为空/异常 | 记为 `"unknown"` |

> 设计取向：**宁可让本机直连的所有请求共享 `127.0.0.1` 这个桶，也不信任任何客户端能改的字符串**。只有明确部署在 Cloudflare Tunnel 后面、且 cloudflared 与本服务同机时，才在 `.env` 里设 `TRUST_PROXY=1`（`TRUSTED_PROXIES` 保持默认回环即可）。若未来反向代理在另一台机器，再显式配置其内网 IP，并保证源站端口不直接暴露公网。

### 2.3 限流规则（`auth.py:47` 起）

| 桶 | 阈值 | 窗口 | 说明 |
|---|---|---|---|
| `IP\|用户名` | 5 次失败 | 300 秒 | 原有规则保留（V1.0.1 回归 K01-32 仍通过） |
| 同 IP 跨用户名（新增） | 20 次失败 | 300 秒 | 防轮换用户名绕过；成功登录时一并清零该 IP 计数 |

- **未改登录逻辑**：`try_login()` 的检查顺序、密码校验、会话固定防护、返回文案全部不变；被限流时仍返回 HTTP `401` + 中文提示「尝试次数过多，请 5 分钟后再试」（沿用原有契约，避免破坏前端与既有回归）。
- 失败计数为进程内内存结构（原有设计），服务重启即清零；当前为单进程 `ThreadingHTTPServer`，多线程访问用同一把 `_lock` 保护。

### 2.4 实测结果（摘要，全部用例见 `tests/results/security_hardening_v11.json`）

| 用例 | 场景 | 预期 | 实际 |
|---|---|---|---|
| K11-H01/H02 | 默认模式：5 次错误密码，每次换不同伪造 `CF-Connecting-IP` + `X-Forwarded-For`；第 6 次换新伪造头 + 正确密码 | 被限流（伪造头无效） | 401×5 → 401「尝试次数过多」✅ |
| K11-H03 | 第 7 次不带代理头 + 正确密码 | 同样被限流 | 401「尝试次数过多」✅ |
| K11-H05/H06 | 同 IP 轮换 20 个用户名（每次换伪造头）后，用 `admin` 正确密码 | 第 20 次后 IP 全局限流 | 前 20 次 401 → 第 21 次 401「尝试次数过多」✅ |
| K11-H07/H08 | `TRUST_PROXY=1` + 回环可信：同一 `CF-Connecting-IP` 失败 5 次后同头正确密码；换另一个合法头正确密码 | 同头被限流；换头 200 | 401×5 → 限流；新头 200 `ok:true` ✅ |
| K11-H09/H10 | `TRUST_PROXY=1` + 回环可信：连续提交非法头 `not-a-valid-ip` 失败 5 次后，不带头的正确密码；再换合法头 | 非法头回落对端桶 → 无头被限流；合法头仍 200 | 限流；200 ✅ |
| K11-H11 | `TRUST_PROXY=1` 但 `TRUSTED_PROXIES=10.0.0.1`（对端 `127.0.0.1` 不可信）：5 次失败（头 A）后换头 B 正确密码 | 忽略代理头，按对端桶限流 | 限流 ✅ |
| K11-U01~U19 | 纯函数：默认关闭信任、不可信对端、回环可信、IPv4 映射、非法/多值/超长/空头、auth 5 次/20 次/清零边界 | 全部符合规则 | 19/19 ✅ |

---

## 3. K-12 安全响应头

### 3.1 统一下发的响应头（`server.py:314` `_security_headers` + `server.py:329` `end_headers`）

| 响应头 | 值 | 作用 |
|---|---|---|
| `X-Content-Type-Options` | `nosniff` | 禁止浏览器 MIME 猜测 |
| `X-Frame-Options` | `DENY` | 禁止被第三方页面 iframe 嵌套（防点击劫持） |
| `Referrer-Policy` | `no-referrer` | 不向第三方泄露来源地址 |
| `Content-Security-Policy` | 见 §3.2 | 限制资源加载来源，禁止内联脚本 |
| `Permissions-Policy` | `camera=(), microphone=(self), geolocation=(), payment=(), usb=()` | 仅允许同源使用麦克风（口语录音需要），其余敏感权限关闭 |
| `Cross-Origin-Opener-Policy` | `same-origin` | 隔离跨源窗口引用 |
| `Cross-Origin-Resource-Policy` | `same-origin` | 禁止跨源嵌入本站资源 |
| `Strict-Transport-Security` | `max-age=31536000` | **仅当 `FORCE_SECURE_COOKIE=1`（HTTPS 部署）时下发**；本地 http 不下发，避免把自己锁在 https |

覆盖范围：所有响应都经过 `end_headers()`，实测 200 JSON / 200 HTML（首页、登录页）/ 200 静态 CSS / 200 静态 JS / 401 未登录 / 302 登录跳转 / 404 / 405 均带全套安全头。

### 3.2 CSP 指令与依据

```
default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline';
img-src 'self' data:; media-src 'self' data: blob:; connect-src 'self';
font-src 'self' data:; object-src 'none'; base-uri 'self';
form-action 'self'; frame-ancestors 'none'
```

| 指令 | 取值 | 依据（对现有代码逐一扫描后确定） |
|---|---|---|
| `script-src` | `'self'` | 全部真实 HTML **无内联 `<script>`**，脚本均为 `/static/*.js`；真实 JS 无 `eval` / `new Function`；`dialogue.js` 唯一一处动态生成的内联 `onclick` 已改为事件监听（`dialogue.js:324,350`） |
| `style-src` | `'self' 'unsafe-inline'` | 页面模板与 JS 动态 HTML 中使用 `style="…"` 内联样式属性（如 `display:none`），必须放行内联样式；**脚本未放行内联** |
| `img-src` | `'self' data:` | 无外链图片；允许 data URI 备用 |
| `media-src` | `'self' data: blob:` | `dialogue.js` 播放 `POST /api/dialogue/tts` 返回的 `data:audio/wav;base64,…` |
| `connect-src` | `'self'` | 全部 `fetch` 为同源 `/api/...` |
| `font-src` | `'self' data:` | 无外部字体 / CDN |
| `object-src` / `base-uri` / `form-action` / `frame-ancestors` | 严格锁定 | 防插件、防 base 标签劫持、防表单外发、防嵌套 |
| `Permissions-Policy` | `microphone=(self)` | `dialogue.js:274` 使用 `getUserMedia({audio:true})` 录音，必须允许同源麦克风 |

### 3.3 实测结果

| 用例 | 内容 | 结果 |
|---|---|---|
| K12-S01~S04 | 静态扫描真实 `static/`：7 个 HTML 无内联 `<script>`、无内联 `on*=` 属性；全部 JS 无 `eval`/`new Function`、无 `onclick=` 字符串 | 4/4 ✅ |
| K12-H01~H10 | 9 类响应头全覆盖检查 + 本地 http 无 HSTS + CSP 无 `script-src 'unsafe-inline'`、无 `*` 通配 | ✅ |
| K12-H11~H12 | `FORCE_SECURE_COOKIE=1` 时下发 HSTS；登录 Cookie 同时带 `Secure; HttpOnly; SameSite=Lax` | ✅ |
| CSP-B03~B06（真实 Chrome） | 临时测试页：内联 `<script>` 被拦截且未执行（违规 `script-src-elem`）；内联 `onclick` 被拦截且未执行（违规 `script-src-attr`）；同源外部脚本、内联 `style` 属性、同源 `fetch` 正常；违规**仅**来自脚本策略 | ✅ |
| CSP-B01~B02、B07~B13（真实 Chrome） | 未登录 `/`、`/login?expired=1`；登录后的 `/`、`/app`、`/dialogue`、`/coach`；以及同一 profile 重启 Chrome 再开 `/app`、`/coach`：`securitypolicyviolation` 均为空，页面功能元素正常 | ✅ 13/13 |
| K12-B01~B02（`browser_check_v101` 适配版） | 原 V1.0.1 浏览器流程（新标签页、刷新、浏览器重启）在 CSP 下全部正常且无违规 | ✅ |

> 兼容性说明：`browser_check_v101.py` 的临时测试页原先内联 `<script>`，在 CSP 下会被拦截，这是 CSP 生效的正常表现。已把测试脚本改为同源外部 JS（仅改测试页，未放宽线上 CSP）。

---

## 4. K-14 TTS 临时文件清理

### 4.1 修复前问题

1. `synthesize_to_base64()` 每次生成 `tts_xxx.aiff` 与 `tts_xxx.wav` 两个文件后**从不删除**，长期累积。
2. 无「正在使用」保护，如果直接按时间清理可能删掉正在读取的文件。
3. `say` 以参数数组调用（无 shell 注入），但文本以 `-` 开头时可能被 `say` 当成选项。
4. 本机真实 `Sentence_Agent/audio/` 目前留有 V1.0.1 验收时产生的 **10 个旧文件（5 组 aiff+wav，共 588,384 字节）**——属于旧测试产物，**本次按数据保护要求未动真实目录**（见 §4.4 清理方法）。

### 4.2 修复后机制（`voice_service.py`）

| 机制 | 实现 | 位置 |
|---|---|---|
| 读完即删 | `synthesize_to_base64()` 用 `try/finally`：音频读入内存/编码为 base64 后立即删除本次 `.aiff` 与 `.wav`，并解除活跃标记；即使删除失败，超期后仍由兜底清理 | `voice_service.py:182` |
| 在用保护 | 模块级 `_audio_lock` + `_active_files`（realpath 集合）：生成与读取期间登记为 active，清理时一律跳过 | `voice_service.py:146` |
| 兜底清理 `cleanup_audio(max_age_hours)` | 只处理 `audio/` 下 `tts_*.aiff` / `tts_*.wav` 的**普通文件**；不跟随符号链接（目录内 realpath 校验）；跳过 active；跳过修改时间在保留期内的新文件；单文件失败只计 `errors` 不影响其它；返回 `{deleted, freed_bytes, skipped, errors}` | `voice_service.py:74` |
| 自动清理 | 每次合成前最多每 `TTS_CLEANUP_INTERVAL`（默认 600 秒）触发一次清理，异常静默不影响合成 | `voice_service.py:123` |
| 手动 CLI | `python3 voice_service.py --cleanup [保留小时数]` 输出 JSON 统计 | `voice_service.py:248` |
| `say` 参数加固 | 命令改为 `say -v Samantha -r <rate> -o <path> -- <text>`；文本以 `-` 开头也按文本朗读（`say --` 已实机验证可用） | `voice_service.py:146` |
| 空文本 | 接口层 `POST /api/dialogue/tts` 已返回 400「文本不能为空」；`TTSProvider` 内部再兜底返回 `(None, "文本不能为空")`，不发空文件 | `server.py:721`、`voice_service.py:146` |

**可配置项（`.env.example` 已加注释）**

| 变量 | 默认 | 说明 |
|---|---|---|
| `TTS_KEEP_HOURS` | `24` | 临时文件保留小时数（只清理超过此时间且未被使用的文件） |
| `TTS_CLEANUP_INTERVAL` | `600` | 合成前自动清理的最小间隔（秒） |
| `TTS_AUDIO_DIR` | `Sentence_Agent/audio` | 音频目录（测试时指向临时目录，生产不需要设置） |

### 4.3 实测结果

| 用例 | 内容 | 结果 |
|---|---|---|
| K14-U01~U08 | 48h/30h 旧 aiff+wav 被删且字节统计正确（5000）；新文件保留；active 旧文件保留并计 skipped；`notes.txt`/`tts_keep.mp3`/`other_old.aiff`/`xtts_old.aiff` 不碰；符号链接不跟随不删除；`tts_dir.aiff` 目录不删；重复清理幂等；解除 active 后可清理 | 8/8 ✅ |
| K14-U09~U10 | 空文本返回错误且零文件；文本 `-v this is text not an option` 正常合成且无残留 | ✅ |
| K14-U11~U12 | 真实 `say`+`afconvert` 合成返回 `data:audio/wav;base64,…`（约 10 万字符）后临时目录零残留；`synthesize()` 生成的文件可被 `cleanup(0)` 清理 | ✅ |
| K14-U13（并发） | 后台线程正在 `_synthesize_raw` 持有一个长句；期间执行 `cleanup_audio(-1)`（保留期为负，任何非 active 文件都会被删）→ 在用文件未被删、读到的字节完整、线程结束后目录全空 | ✅ |
| K14-U14 | CLI `--cleanup 24` 输出 `{"deleted": 1, …}`：旧文件删、新文件留 | ✅ |
| K14-H01~H04（HTTP） | 临时实例：空文本 400；正常语速 200 返回 `data:audio/...` 且临时副本 `audio/` 零残留；慢速 `rate=120` 同；`rate=1000` 400 不触发合成 | ✅ |

### 4.4 真实目录遗留文件说明

- 真实 `Sentence_Agent/audio/` 中 10 个 V1.0.1 验收遗留文件（`tts_*.aiff` / `tts_*.wav`，共 588,384 字节）在本次修复中**未被删除**，以保持「真实数据零改动」。
- 需要立即清掉时，在 `Sentence_Agent/` 下执行：`python3 voice_service.py --cleanup 0`（只匹配 `tts_*.aiff|wav` 普通文件，输出删除/释放统计）。
- 不执行的话，等这些文件超过 24 小时后的首次语音合成会自动触发清理（K-14 的 `_maybe_auto_cleanup`）。

---

## 5. 测试与回归总览（全部为实际执行结果）

| 套件 | 脚本 | 对象 | 结果 | 原始记录 |
|---|---|---|---|---|
| V1.1 安全收尾验证（新增） | `tests/security_hardening_v11.py` | 临时副本 + 临时服务（随机端口）+ 模块级单测 | **67 / 67** | `tests/results/security_hardening_v11.json`、`.log` |
| V1.1 CSP 浏览器验证（新增） | `tests/browser_check_v11.py` | 临时副本 + Chrome 159 headless 独立 profile | **14 / 14** | `tests/results/browser_check_v11.json`、`.log` |
| V1.0.1 规则单元回归（重跑） | `tests/unit_rules_v101.py` | 纯逻辑，不碰数据库 | **58 / 58** | `tests/results/unit_rules_v101.json`、`unit_rules_v101_v11rerun.log` |
| V1.0.1 数据库故障注入（重跑） | `tests/db_fault_injection_v101.py` | 独立临时副本库 | **7 / 7** | `tests/results/db_fault_injection_v101.json` |
| V1.0.1 端到端回归（重跑） | `tests/regression_v101.py` | 临时副本 + 临时服务 | **123 / 123** | `tests/results/regression_v101.json`、`regression_v101_v11rerun.log` |
| V1.0.1 浏览器回归（适配 CSP 后重跑） | `tests/browser_check_v101.py` | 临时副本 + Chrome 159 | **20 / 20**（原 18 + 新增 2 条 CSP 无违规） | `tests/results/browser_check_v101.json`、`browser_check_v101_v11rerun.log` |

- 合计通过记录 **289 条**（58+7+123+20+67+14）；其中 `regression_v101` 的 `K02-FI` 一条是对故障注入 7 条的汇总引用，**去重后 288 条**，全部为脚本实际断言输出，没有用「代码存在」代替测试。
- V1.0.1 原始结果在重跑前已备份至 `tests/results/v101_baseline/`（`unit_rules_v101.json`、`db_fault_injection_v101.json`、`regression_v101.json`、`browser_check_v101.json`，分别为 58/7/123/18）。
- 所有测试均在 `/tmp/ea_v11_*` 临时副本 + 随机端口 + 临时生成的随机密码下运行，脚本结束时自动清理临时目录；测试前断言临时路径不在项目目录内；`security_hardening_v11.py` 首尾比对真实 `study.db` 与知识库 SHA256，确认全程零改动（DATA-01）。

**回归测试覆盖的用户要求项对照**

| 要求项 | 覆盖位置 | 结果 |
|---|---|---|
| 登录、退出、重新登录 | `regression_v101` K01 系列 | ✅ |
| 新开标签页、刷新页面 | `browser_check_v101` K01-B01~B04、K12-B01 | ✅ |
| 浏览器重启后的会话行为 | `browser_check_v101` K01-B05~B11、K12-B02；`browser_check_v11` CSP-B12/B13 | ✅ |
| CSRF 攻击拦截 | `regression_v101` K01 系列 | ✅ |
| 非法字段提交 | `regression_v101` K10 系列 | ✅ |
| 数据库异常后再次写入 | `db_fault_injection_v101` F1~F7 | ✅ |
| 造句记录保存、错题记录保存、口语对话、学习报告 | `regression_v101` 对应章节 | ✅ |
| 未登录访问私人 API / 私人页面 | `regression_v101` K04 系列 | ✅ |

---

## 6. 数据保护核对

| 项目 | 改代码前（`backups/20261225_v11_start` 基线） | 全部测试完成后（21:52） | 结论 |
|---|---|---|---|
| `Sentence_Agent/study.db` SHA256 | `33f766e342e14d4d4363876f2da8f25220be64f0e44965d79026a93a9b38fd98` | 同左 | 未变 ✅ |
| `study.db` 大小 / mtime | 28,672 字节 / 2026-12-25 20:45:45 | 同左 | 未变 ✅ |
| 五张表记录数 | `practice_records=0`、`error_bank=0`、`dialogue_sessions=0`、`dialogue_turns=0`、`weak_points=0`（`sqlite_sequence=5`） | 同左 | 未变 ✅ |
| `PRAGMA integrity_check` | `ok` | `ok` | ✅ |
| 6 个知识库 JSON SHA256 | 与下方备份清单一致 | 同左 | 未改 ✅ |
| 真实 `Sentence_Agent/audio/` | 10 个旧临时文件（588,384 字节） | 同左 | 未动 ✅ |

**本次新增备份**：`backups/20261225_v11_start/`（在改代码前生成）

| 备份文件 | SHA256 |
|---|---|
| `study.db` | `33f766e342e14d4d4363876f2da8f25220be64f0e44965d79026a93a9b38fd98` |
| `data/vocabulary.json` | `d7a6d8bebf22dff87653431623e6431ffabf991bdc75685c45a7dd67572cfe07` |
| `data/sentences.json` | `6e7561c161ba5aa392de0125526956bb72bd9f076aaa1790928e40fc51848e83` |
| `data/phrases.json` | `daeacd84c4f636ae89a023667e4cf9a5c6e3859e43f06b8b52745e745bf78e01` |
| `data/grammar.json` | `47a11c21960affb3c8b1d9ba16dbf27f6f7047ac41ab94a0411e0e88aa211d02` |
| `data/dialogues.json` | `cdb061f20580d7e19faac251c8e67500e194745bf2dbf492997b2a054e3c8df5` |
| `data/difficult.json` | `0c56302133ff48769da2a154559d88c26c70f27eece0b98f8cc719ed3d0e580b` |

> 目录内另有 `SHA256SUMS.txt` 与 `backup_meta.json`（含时间、大小、各表记录数、完整性结果）。此前 V1.0.1 的备份 `backups/20261225_204409`、`20261225_205621`、`20261225_210854` 均保留未动。

---

## 7. 边界、残余风险与说明

1. **未改变的功能**：登录/退出/会话/CSRF 流程、造句训练、口语陪练、学习教练、规则评分、周报与导出均未改逻辑；`dialogue.js` 只改了「再来一段对话」按钮的事件绑定方式。
2. **K-11 残余风险（如实说明）**：
   - 失败计数在内存中，服务重启清零、多进程不共享（与原有设计一致；当前单进程部署可接受）。
   - `TRUST_PROXY=1` 只应在本机 cloudflared 后面开启；若直连端口直接暴露公网且开启该开关，伪造头仍会生效——因此默认关闭，`TRUSTED_PROXIES` 默认仅回环。
   - 被限流时返回 401 而非 429，是沿用既有登录契约（V1.0.1 回归明确断言该行为），本次未改。
3. **K-12 已知放宽**：`style-src` 保留 `'unsafe-inline'`（页面模板大量内联 `style` 属性）；`script-src` 严格为 `'self'`，这是防 XSS 的关键项。若未来把内联样式迁到 CSS 类，可进一步去掉 `'unsafe-inline'`（列入 V1.1 路线图可选项，非本次范围）。
4. **K-14 行为变化**：`synthesize_to_base64()` 不再保留临时文件（这正是修复目标）；若有外部脚本依赖 `audio/` 里的文件路径，需要改为使用 `synthesize()` 返回值并在用完后自行删除或等待清理。当前项目内只有 `dialogue_service.py:286` 调用 `synthesize_to_base64()`，无其他调用方。
5. **未做**：公网部署、Cloudflare 配置、域名、付费服务、Listening 模块开发、仪表盘开发（后两者仅设计文档，见同目录另两份文档）。
6. `docs/KNOWN_ISSUES.md` 中 K-11 / K-12 / K-14 已在本报告出具后标记为「V1.1 已修复」，其余条目（K-17 ~ K-26 等 P2）保持原状态。

---

**结论**：V1.1 安全收尾三项（K-11、K-12、K-14）全部完成，独立测试环境实测通过，V1.0.1 全部回归无退化，真实数据零改动。按用户要求**在此暂停**，等待确认后再决定是否进入听力模块 / 仪表盘开发。