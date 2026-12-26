# Listening Agent 真人验收 · 第一阶段（启动准备）报告

> 阶段：第一阶段「启动准备」（原手册 P1 + P2 合并）
> 日期：2026-12-25
> 后续状态（2026-12-26）：本报告保留为历史记录；C3/C4 文案与 Git 基线已处理，P0–P10 流程已改为「启动 → 用几天 → 复盘」，详见 `LISTENING_ACCEPTANCE_GUIDE.md`。
> 执行范围：备份核验与新建、`.env` 配置方案、文档修正、C3/C4 登记、回滚条件与 `.gitignore` 检查
> 边界声明：**未启动 `start.sh`、未启动任何 HTTP 服务、未修改真实 `study.db`、未执行真实库迁移、未修改任何业务代码、未动 6 个原知识库、未扩题库、未开发 Dashboard、未接 ASR、未删除任何音频文件。**

---

## 1. 备份检查结果

### 1.1 指定备份 `backups/20261225_v11_listening_start/`

| 要求 | 实测 | 结论 |
|---|---|---|
| `study.db` 备份存在 | 存在，28672 字节 | 通过 |
| 6 个原知识库 JSON 备份存在 | `data/` 下 6 个：`dialogues` `difficult` `grammar` `phrases` `sentences` `vocabulary` | 通过 |
| `SHA256SUMS.txt` 存在 | 存在，588 字节，7 行 | 通过 |
| `backup_meta.json` 存在 | 存在，602 字节，含时间/哈希/各表条数/integrity | 通过 |
| 哈希可核验 | 在该目录执行 `shasum -a 256 -c SHA256SUMS.txt`，**7 项全部 OK** | 通过 |
| 与当前文件一致 | 备份 `study.db` 哈希 = 当前真实库 = `a900a8f8…38fd98`；6 个 JSON 哈希与当前 `English_Agent/data` 逐一相同 | 通过 |

### 1.2 新建启动前备份（不覆盖旧备份）

| 项目 | 内容 |
|---|---|
| 位置 | `backups/20261225_225404_v11_prelaunch/` |
| 内容 | `study.db`（28672B）、`data/`（**7** 个 JSON，含 `listening.json`）、`SHA256SUMS.txt`（8 行）、`backup_meta.json` |
| `study.db` SHA256 | `a900a8f8b9e76d5c8c0e95f86265a9c02bc05579e4445fd0eebcfa20128a8850` |
| `backup_meta.json` 关键字段 | 5 张旧表各 0 条、`sqlite_sequence` 5、`integrity: ok`、表清单仅 6 项（5 旧表 + `sqlite_sequence`）、知识库文件数 7 |
| 自校验 | 在该目录执行 `shasum -a 256 -c SHA256SUMS.txt`，**8 项全部 OK** |
| 说明 | 建好后曾出现 `study.db-shm/-wal` 旁文件，已移除，主库哈希与校验清单仍一致 |

> 与旧备份的关键差别：**只有这份新备份包含 `listening.json`**。其余 5 份旧备份（`204409`/`205621`/`210854`/`v11_start`/`v11_listening_start`）的 `data/` 里都没有 `listening.json`。

---

## 2. `.env` 配置准备情况（C5）

### 2.1 现状

- `Sentence_Agent/.env`：**不存在**（`ls` 返回 NO `.env`），确认属全新创建，不存在覆盖已有配置的问题。
- `Sentence_Agent/.env.example`：存在（1279 字节），含 `OWNER_USERNAME` / `OWNER_PASSWORD_HASH` / `FORCE_SECURE_COOKIE` / `TRUST_PROXY` / `TTS_KEEP_HOURS` 等注释项。
- `Sentence_Agent/start.sh`：`OWNER_PASSWORD_HASH` 为空即打印提示并 `exit 1`；最后一句固定 `exec python3 server.py 8000`。已确认可执行位 `-rwxr-xr-x`。

### 2.2 密码机制（代码核对，未改）

| 项目 | 事实 |
|---|---|
| 生成工具 | `Sentence_Agent/auth.py`，`python3 auth.py '<密码>'` 输出 `export OWNER_PASSWORD_HASH='salt$hash'` |
| 算法 | PBKDF2-HMAC-SHA256，随机 16 字节 salt，**200000** 次迭代 |
| 明文处理 | 不落盘、不写代码、不写日志；仅由用户在自己终端输入 |
| 校验 | `verify_password()` 用 `secrets.compare_digest` 常量时间比较 |
| 读取方式 | `start.sh` 用 `set -a; source .env; set +a` 注入环境变量 |

### 2.3 已实测的一个坑（重要）

`.env` 里 `OWNER_PASSWORD_HASH=` 的值**必须加单引号**。实测（`/tmp` 临时文件，非真实 `.env`）：

| 写法 | 读到的值 |
|---|---|
| `OWNER_PASSWORD_HASH=abc123$4f5e6d7c8b9a` | `abc123f5e6d7c8b9a`（`$4f5e…` 被 shell 当变量吃掉） |
| `OWNER_PASSWORD_HASH='abc123$4f5e6d7c8b9a'` | `abc123$4f5e6d7c8b9a`（正确） |

不加引号的后果：服务能启动，但**登录永远失败**。

### 2.4 交付给用户的操作步骤

已写入 `docs/LISTENING_QUICK_START.md` 第 2 节，三步：

1. `python3 auth.py '<密码>'` 生成哈希
2. `printf` 写入 `.env`（哈希加单引号）+ `chmod 600`
3. 用一段只打印「用户名 / 是否已配置 / 哈希长度」的校验命令确认，**不打印任何密钥**

### 2.5 安全边界

- 未代用户生成任何密码，未设置任何默认密码。
- 本报告、聊天记录、日志中均无明文密码或哈希值。
- `.env` 已被 `Sentence_Agent/.gitignore` 第 2 行排除。
- `FORCE_SECURE_COOKIE=0`（本地 http 必须为 0，否则浏览器不回传 Cookie，登录必失败）。

---

## 3. Python 版本核对结果（C1）

| 项目 | 结果 |
|---|---|
| `which -a python3` | 仅 `/usr/bin/python3`（无 Homebrew / 其它解释器） |
| `python3 -V` | **Python 3.9.6** |
| 尝试过的其它候选 | `python3.9` 至 `python3.14`、`/opt/homebrew/bin/python3`、`/usr/local/bin/python3` 均不存在 |
| 原文档记载 | `LISTENING_AGENT_TEST_REPORT.md` 第 2 节写 `3.14.7` |
| 处理 | 已改为 **3.9.6**，并注明「原文误写 3.14.7，2026-12-25 第一阶段核对修正」 |

> 未验证项：历史测试当时究竟跑在哪个解释器，无法回溯证明；但本机只有 3.9.6，6 个核心 py 文件在当前 3.9.6 下 `py_compile` 全部通过。

---

## 4. 文档修正情况

| 文档 | 改动 | 状态 |
|---|---|---|
| `docs/LISTENING_AGENT_TEST_REPORT.md` 第 2 节 | Python 版本 3.14.7 改为 **3.9.6**（含修正说明） | 已改 |
| `docs/LISTENING_AGENT_USER_MANUAL.md` 2.1 | 新增「启动前置条件」段：`.env` 缺失会 `exit 1`、端口固定 8000、仅监听 `127.0.0.1`；新增「首次启动会发生什么」5 条（幂等加 2 表 / 哈希变化属预期 / 库已是 WAL 不会再切模式 / `-wal` `-shm` 旁文件说明 / 启动前快照位置） | 已改 |
| `docs/LISTENING_AGENT_USER_MANUAL.md` 3.1 | 「点换一组新题可以重新抽一组」改为：页面**没有**该独立按钮，改点题型标签即可换题 | 已改（C2） |
| `docs/LISTENING_AGENT_USER_MANUAL.md` 3.5 | 「可以点再来一轮或换一组新题」改为：第 5 句提交后原「下一句」按钮文案变为「本轮完成 · 换一组新题」 | 已改（C2） |
| `docs/LISTENING_AGENT_DESIGN.md` 流程第 8 条 | 「换一组新题重新组卷」按真实 UI 重写 | 已改（C2） |
| `docs/LISTENING_ACCEPTANCE_GUIDE.md` | 头部状态更新；第 9 节标注 C1/C5 已修、C3/C4 保留；**新增 13 启动前检查清单（12 项）、14 数据库变化说明（含 `/tmp` 副本迁移实测）、15 备份恢复方法、16 服务停止方法、17 待处理问题清单** | 已改 |
| `docs/LISTENING_QUICK_START.md` | **新建**：目录、`.env` 三步配置（含单引号坑）、启动与成功判据、浏览器访问与登录、停止服务、失败排查表 | 新建 |

**未修改任何业务代码**：6 个核心 py 文件的 mtime 仍为 22:12–22:22（即开发阶段最后一次修改时间），本阶段没有写入。

---

## 5. 数据库变化说明（仅 `/tmp` 副本实测，真实库未参与）

在 `/tmp/ea_mig_sim/study.db`（真实库的副本）上模拟首次建表：

| 项目 | 迁移前 | 迁移后 |
|---|---|---|
| 表 | 5 旧表 + `sqlite_sequence` | 5 旧表 + **`listening_records`** + **`listening_mistakes`** + `sqlite_sequence` |
| 5 张旧表记录数 | 0/0/0/0/0 | **0/0/0/0/0（不变）** |
| `sqlite_sequence` 行数 | 5 | **5（不变）** |
| `journal_mode` | wal | wal |
| `integrity_check` | ok | **ok** |
| SHA256 | `a900a8f8b9e76d5c…` | `494388af009f31d5…`（**预期变化**） |

补充实测：`CREATE TABLE ... AUTOINCREMENT` 本身**不会**写入 `sqlite_sequence` 行（空表插入前为 0 行），所以加表不会让 `sqlite_sequence` 从 5 变 7。

结论：**首次启动的哈希变化 = 多了两张空表，不是数据丢失**。真实库**当前已经是 WAL 模式**，首次启动不会因模式切换而改哈希。

---

## 6. C3 / C4 登记状态

| 编号 | 内容 | 状态 |
|---|---|---|
| C3 | `coach_service.py:160` 每日计划听力项仍写「打开听力训练（待开发，当前建议听 AI 口语回答做跟读）」；`coach_service.py:178` 写「听 AI 回答后复述」 | **保留待处理**，仅登记于 `LISTENING_ACCEPTANCE_GUIDE.md` 第 17 节，**未改 Coach 代码** |
| C4 | `listening_service.py` review 分支提示固定「待复习错题不足 5 句」，与请求 `count` 无关 | **保留待处理**，已登记，**未改听力业务逻辑** |

---

## 7. 回滚条件检查

### 7.1 现有备份是否足以支持恢复

| 备份 | `study.db` | 知识库 JSON | 含 `listening.json` | 校验清单 |
|---|---|---|---|---|
| `20261225_204409` | 有 | 6 | 无 | 无 |
| `20261225_205621` | 有 | 6 | 无 | 无 |
| `20261225_210854` | 有 | 6 | 无 | 有 |
| `20261225_v11_start` | 有 | 6 | 无 | 有 |
| `20261225_v11_listening_start` | 有 | 6 | 无 | 有 |
| **`20261225_225404_v11_prelaunch`（新）** | 有 | **7** | **有** | 有 |

- **数据库回滚**：任一份备份都够用（当前真实库与它们逻辑等价，5 表 0 条）。
- **知识库回滚**：只有**新备份**能完整回到「当前状态」（含 `listening.json`）。用旧备份回滚会缺少 `listening.json`。

### 7.2 发现的两个回滚风险（已登记，不擅自改代码）

| 编号 | 风险 | 说明 |
|---|---|---|
| R1 | `backup.py --restore` 会 `shutil.rmtree(English_Agent/data)` 再 `copytree` | 从**旧备份**恢复会让 `listening.json` 消失，听力页随即报「题库为空或读取失败」。**恢复请优先手工 `cp`**（步骤见验收指南 15.2），或只用新备份走 `backup.py` |
| R2 | `backup.py` 不处理 `study.db-wal` / `study.db-shm` | 恢复数据库时需手工 `rm -f` 旁文件，避免回放旧日志 |

### 7.3 `.gitignore` 检查

| 项 | 现状 | 结论 |
|---|---|---|
| `.env` | `Sentence_Agent/.gitignore` 第 2 行 | 已排除 |
| `study.db` | 第 3 行，另有 `*.db` | 已排除 |
| `audio/` | 第 6 行 | 已排除 |
| `backups/` | 第 4 行 | 已排除 |
| `api_usage.json` | 第 5 行 | 已排除 |
| `__pycache__/` `*.pyc` | 第 9–10 行 | 已排除 |
| **`*.db-wal` / `*.db-shm`** | **未覆盖** | 登记 N2，纳管时补 |
| **根目录 `.gitignore`** | **不存在**（`.gitignore` 只在 `Sentence_Agent/` 内） | 登记 N1；若在项目根 `git init`，根级 `backups/`、`English_Agent/` 不受该文件约束 |
| git 仓库 | **不是** git 仓库 | 按授权本阶段未 `git init`、未推送任何代码 |

---

## 8. 真实数据是否发生变化

| 项目 | 阶段前 | 阶段后 | 结论 |
|---|---|---|---|
| `study.db` 主文件 SHA256 | `a900a8f8…38fd98` | `a900a8f8…38fd98` | **未变** |
| `study.db` 大小 / mtime | 28672B / 22:06 | 28672B / 22:06 | 未变 |
| 表清单 | 5 旧表 + `sqlite_sequence` | 同 | **无听力表**，未迁移 |
| 5 张旧表记录数 | 0/0/0/0/0 | 0/0/0/0/0 | 未变 |
| `integrity_check` | ok | ok | 未变 |
| `journal_mode` | wal | wal | 未变 |
| 6 个原知识库 JSON | 6 个哈希 | 6 个哈希逐一相同 | **未变** |
| `listening.json` | `5629a201…` | 同 | 未变 |
| `audio/` | 10 个 `tts_*`，无 `listening/` | 同 | 未变 |
| `.env` | 不存在 | 不存在 | 待用户创建 |

**需要如实披露的一处操作**：核对过程中曾对 `study.db-shm`（32768B）/ `study.db-wal`（0B）执行过一次 `rm -f`。执行前确认无任何进程持有句柄、且 WAL 为 0 字节（无未提交/未回放事务）；主库哈希在操作前后完全一致。随后用只读 `sqlite3` 做完整性检查时，SQLite 又自动重建了这两个旁文件（当前 `-shm` 32768B、`-wal` 0B）。**学习数据未受影响。**

---

## 9. 是否启动过服务 / 是否修改过业务代码

| 问题 | 回答 |
|---|---|
| 是否运行 `start.sh` | **否** |
| 是否启动 `python3 server.py` | **否**（核对时 `ps` 无 `server.py` 进程，8000 端口无监听） |
| 是否启动 Cloudflare Tunnel | **否**（`cloudflared` 未安装） |
| 是否修改真实 `study.db` | **否**（未写入、未迁移；仅只读查询与副本实验） |
| 是否执行业务代码修改 | **否**（6 个核心 py 文件 mtime 未变） |
| 是否修改 6 个原知识库 JSON | **否** |
| 是否扩题库 / 做 Dashboard / 接 ASR / 修其它 P2 | **否** |
| 是否删除音频文件 | **否**（`audio/` 仍 10 个文件） |
| 是否新写文件 | 仅文档：新建 `LISTENING_QUICK_START.md`、本报告；修改 3 份既有文档 |

---

## 10. 当前问题清单及处理建议

| # | 问题 | 级别 | 建议 | 本阶段状态 |
|---|---|---|---|---|
| C1 | 测试报告 Python 版本写错（3.14.7 vs 实际 3.9.6） | 低 | 以本机 3.9.6 为准 | 已修文档 |
| C2 | 手册/设计文档描述「再来一轮 / 换一组新题」两个按钮，实际 UI 无此按钮 | 低 | 按真实 UI 改文案，不改代码 | 已修文档 |
| C3 | Coach 每日计划听力提示「待开发」 | 低至中（会误导） | 待授权后改 `coach_service.py` 两处文案 | 已登记 |
| C4 | review 补齐提示固定「不足 5 句」 | 极低 | 待授权后按 `count` 动态拼文案 | 已登记 |
| C5 | `.env` 缺失导致 `start.sh` 直接退出 | 中（挡启动） | 用户自行按 `LISTENING_QUICK_START.md` 第 2 节创建；**注意哈希加单引号** | 文档已补，`.env` 待用户创建 |
| R1 | `backup.py --restore` 从旧备份恢复会删掉 `listening.json` | 中 | 恢复优先手工 `cp`；或只用新备份走脚本 | 已登记 |
| R2 | `backup.py` 不清理 `-wal` / `-shm` | 低 | 恢复时手工 `rm -f` | 已登记 |
| N1 | 根目录无 `.gitignore`（现有只在 `Sentence_Agent/`） | 中（未来纳管） | `git init` 前在根目录补一份 | 未做（按授权不 git init） |
| N2 | `.gitignore` 未覆盖 `*.db-wal` / `*.db-shm` | 低 | 纳管时一并补 | 已登记 |
| N3 | 真实目录存在 `-wal` / `-shm` 旁文件 | 信息 | 正常 WAL 工作文件，运行中勿删 | 无需处理 |

---

## 11. 未验证清单（如实标注）

| 项目 | 原因 |
|---|---|
| 真实库首次加表后的实际哈希 | **未启动服务**，真实库仍是 5 表；迁移结论来自 `/tmp` 副本模拟 |
| 登录是否真的能成功 | `.env` 尚未创建，未做任何登录尝试 |
| 真实浏览器完整听写流程 | 未启动服务 |
| 音频实际听感、常速/慢速主观感受 | 需真人听 |
| `say` 在本机首次合成耗时 | 未触发 |
| Coach 页面听力条目的视觉呈现 | 未启动 |
| 移动端 / Safari / Firefox | 未在范围 |
| 公网部署 / Tunnel | 按授权不做 |

---

## 12. 本阶段交付物

1. `docs/LISTENING_ACCEPTANCE_PREPARATION_REPORT.md`（本文件）
2. `docs/LISTENING_QUICK_START.md`（新建，含 `.env` 三步配置与失败排查）
3. `docs/LISTENING_ACCEPTANCE_GUIDE.md`（新增 13–17 节，标注 C1/C2/C5 已修、C3/C4 保留）
4. `backups/20261225_225404_v11_prelaunch/`（启动前快照，8 项校验全 OK）

---

## 13. 下一步（等待用户决定）

1. 用户在本机终端按 `LISTENING_QUICK_START.md` 第 2 节创建 `.env`（哈希加单引号），然后告诉我「配好了」。
2. 我复核 `.env` 是否被正确读取（只输出「用户名 / 已配置 / 哈希长度」，不打印密钥）。
3. 用户明确确认后，才进入首次启动与真实库初始化（届时 `study.db` 哈希会变，属预期）。
