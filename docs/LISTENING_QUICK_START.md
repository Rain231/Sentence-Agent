# 听力训练极简启动说明（LISTENING_QUICK_START）

> 用途：第一次在本机启动 English Agent 并进入听力训练
> 核对日期：2026-12-25（端口、路径、参数全部取自 `start.sh` / `server.py` / `auth.py` 实际代码）
> 功能细节看 `LISTENING_AGENT_USER_MANUAL.md`；数据库变化与恢复方法看 `LISTENING_ACCEPTANCE_GUIDE.md` §13–§16

---

## 1. 项目目录

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
```

所有命令都必须在这个目录下执行（`start.sh` 会自己 `cd` 到脚本所在目录，但 `.env` 也只在这里才会被读取）。

---

## 2. 启动前置条件：先配 `.env`（当前**没有**这个文件）

### 为什么必须先配

`start.sh` 第 19–29 行的逻辑是：`OWNER_PASSWORD_HASH` 为空 → 打印提示 → `exit 1`，**服务不会启动**。
本机当前 `Sentence_Agent/.env` 不存在，所以直接 `./start.sh` 一定会退出。

### 由你自己在终端执行（不要把密码发给任何人、不要贴进聊天）

**第 1 步：生成密码哈希**（项目自带工具，PBKDF2-HMAC-SHA256 / 20 万次迭代，格式 `salt$hash`）

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
python3 auth.py '你的密码'
```

输出形如：

```
请将以下内容设置为环境变量 OWNER_PASSWORD_HASH：
export OWNER_PASSWORD_HASH='3f2a...9c$8d1e...4b'
```

> 小提示：命令里带明文密码，会进 shell 历史。可以在 `~/.zshrc` 里设 `HISTCONTROL=ignorespace`，执行时前面加一个空格；或事后 `history -d` 删掉那一条。

**第 2 步：写入 `.env`（哈希必须用单引号括起来）**

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
printf "OWNER_USERNAME=admin\nOWNER_PASSWORD_HASH='把上一步的哈希粘贴到这里'\nFORCE_SECURE_COOKIE=0\n" > .env
chmod 600 .env
```

> **单引号不能省。** 哈希里含 `$`，不加引号时 shell 会把 `$4f5e...` 当变量展开吃掉。
> 本机实测：不加引号读到 `abc123f5e6d7c8b9a`，加引号读到 `abc123$4f5e6d7c8b9a`。

**第 3 步：验证配置（不打印任何密钥）**

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
(set -a; . ./.env; set +a; python3 -c "
import os, auth
print('用户名：', auth.OWNER_USERNAME)
print('密码哈希已配置：', auth.is_configured())
print('哈希长度：', len(os.environ.get('OWNER_PASSWORD_HASH','')))
")
```

期望 `密码哈希已配置：True`，哈希长度约 100 左右（16 字节 salt 的十六进制 + `$` + PBKDF2 输出十六进制）。

### 其它说明

- `.env` 已被 `Sentence_Agent/.gitignore` 排除（第 2 行 `.env`），不会进版本库。
- 本阶段**没有**覆盖任何已有配置：核对时 `.env` 不存在，属全新创建。
- 本地 http 必须保持 `FORCE_SECURE_COOKIE=0`（设成 1 浏览器不回传 Cookie，登录会一直失败）。
- 参考模板是同目录的 `.env.example`。

---

## 3. 启动

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
./start.sh
```

端口：`start.sh` 最后一句固定 `exec python3 server.py 8000`，即 **8000**，只监听 `127.0.0.1`（仅本机可访问）。
（`server.py` 本身支持 `python3 server.py 8080` 换端口，但走 `start.sh` 就是 8000。）

### 怎么判断启动成功

终端应出现：

```
✅ 英语学习 Agent 已启动：http://127.0.0.1:8000
   知识库统计：{'vocabulary': 88, ...}
   AI 对话：未配置 DEEPSEEK_API_KEY，使用本地模板
   语音合成：macOS say 可用
   身份认证：已启用（所有者账号 admin，单用户模式）
   按 Ctrl+C 停止
```

四条一起看：URL 行、`语音合成：macOS say 可用`、`身份认证：已启用`、`按 Ctrl+C 停止`。
若出现「⚠️ 身份认证：未配置密码！」说明 `.env` 没被读到（多半不在 `Sentence_Agent/` 下，或哈希引号丢了）。

### 首次启动的数据库变化（预期，不是故障）

1. 幂等新增两张空表 `listening_records`、`listening_mistakes`。
2. `study.db` 文件 SHA256 会变（schema 变了），旧 5 张表数据与 `sqlite_sequence` 不变。
3. 目录里出现 `study.db-wal` / `study.db-shm` 旁文件 —— WAL 正常工作文件，**服务运行中不要删**。
4. 启动前快照已在 `backups/20261225_225404_v11_prelaunch/`。

（这套迁移已在 `/tmp` 副本上实测，详见 `LISTENING_ACCEPTANCE_GUIDE.md` §14。）

---

## 4. 浏览器访问与登录

1. 打开 **http://localhost:8000**（等同 `http://127.0.0.1:8000`）。未登录看到的是**公开首页**，不是训练界面。
2. 点登录入口，或直接打开 **http://localhost:8000/login**。
3. 用户名 `admin`（除非在 `.env` 改了 `OWNER_USERNAME`），密码是你第 2 步设的那个。
4. 登录成功后自动跳到 **http://localhost:8000/app**（造句训练）。
5. 顶部导航点 **「🎧 听力训练」**，或直接打开 **http://localhost:8000/listening**。

其它私人页：`/app` 造句、`/dialogue` 口语、`/coach` 学习教练。

- 未登录访问 `/listening` 会 302 到 `/login?next=%2Flistening`，登录后回到听力页。
- 四个私人页都可以直接输地址访问。

---

## 5. 停止服务

- 前台运行：在启动它的终端按 **Ctrl + C**，会打印「已停止。」
- 终端已关闭但端口还占着：

```bash
lsof -nP -iTCP:8000 -sTCP:LISTEN      # 看 PID
kill <PID>
```

- 正常停止后 `study.db-wal` / `study.db-shm` 会自行消失或变空；**只在确认无进程占用时才手动删**。

---

## 6. 启动失败怎么排查

`start.sh` 最后一句是 `exec python3 server.py 8000`，服务日志**直接打在当前终端**（HTTP 访问日志在代码里被静默，但异常会 `traceback` 打印）。想留档：

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"
./start.sh 2>&1 | tee /tmp/ea_server.log
```

另一个终端 `tail -f /tmp/ea_server.log` 看。

| 现象 | 原因 | 处理 |
|---|---|---|
| 打印「⚠️ 尚未配置密码」并退出 | `.env` 不存在 / 不在 `Sentence_Agent/` 下 / `OWNER_PASSWORD_HASH` 为空 | 回到第 2 节重配 |
| 能启动但登录一直「用户名或密码错误」 | 哈希里的 `$` 被 shell 吃掉（没加单引号） | 重写 `.env`，哈希加单引号 |
| `Address already in use` / 启动即退出 | 8000 被占用 | `lsof -nP -iTCP:8000 -sTCP:LISTEN` 后 `kill`，或 `python3 server.py 8080` |
| `permission denied: ./start.sh` | 丢执行位 | `chmod +x start.sh` |
| 页面能开但播放没声音 | `say` / `afconvert` 不可用或系统静音 | 终端验证 `say -v Samantha "test"` |
| 登录后又跳回登录页 | `FORCE_SECURE_COOKIE=1` 或浏览器禁 Cookie | 本地必须 `FORCE_SECURE_COOKIE=0`，放开 Cookie |

---

## 7. 验收节奏：启动 → 用几天 → 复盘

不再按 P0–P10 每个阶段确认一次；只需要按下面的节奏走完一轮：

1. **启动**：配 `.env`（哈希加单引号）→ `./start.sh` → 看到 4 行成功提示 → 打开 `localhost:8000/login`。
2. **用 7 天**：真实使用 `/listening` 听写几轮，并穿插 `/app` 造句、`/dialogue` 对话、`/coach` 看计划与报告。无需照功能表逐项打勾。
3. **复盘**：重点记录语音是否自然、30 句难度是否合适、判分是否服人、是否愿意继续用。真实数据积累前不先做 Dashboard、扩题或接 ASR。
