# 备份与恢复操作指南（BACKUP_RESTORE_GUIDE）

> 适用版本：English Agent V1.0
> 本文档中的"本次实测"记录来自 2026-12-25 的交付验收测试，命令与输出均为实际执行结果。

---

## 一、备份包含什么

`python3 backup.py` 会创建 `英语口语学习/backups/<YYYYMMDD_HHMMSS>/`，内含：

| 内容 | 说明 |
|---|---|
| `study.db` | 学习记录数据库（练习记录、错题本、口语会话、对话轮次、薄弱点 5 张表） |
| `data/`（6 个 JSON） | 知识库副本：vocabulary / sentences / phrases / grammar / difficult / dialogues |
| `backup_meta.json` | 备份时间与是否包含 db / kb 的标记 |

**不会备份**：`.env`（密码哈希等配置）、`Sentence_Agent/audio/`（TTS 音频）、`api_usage.json`（API 用量）、`static/`、`docs/`。这些文件损坏时可从代码仓库副本恢复，无需进备份。

**保留策略**：最多保留最近 30 份，超出后自动删除最旧的（本次实测：33 份 + 1 次新备份 → 删除最旧 4 份 → 剩 30 份）。

---

## 二、常用命令

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent"

python3 backup.py                       # 立即备份一份，输出备份目录路径
python3 backup.py --list                # 列出所有备份（含 db/kb 标记）
python3 backup.py --restore 20261225_205621   # 恢复到指定备份（传目录名）
```

Windows/Linux 不适用（本脚本虽可运行，但整套服务依赖 macOS 的 `say`）。

**建议**：备份前先停掉服务（`Ctrl+C` 或结束 `server.py` 进程），避免拷贝 `study.db` 时正好有写入导致文件处于中间状态。单人使用时风险很低，但正式做法是"停服 → 备份 → 启动"。

### 定时备份建议（当前**未配置、未测试**）

`launchd` 每天 23:30 执行一次的示例（`~/Library/LaunchAgents/com.englishagent.backup.plist`）：

```xml
<key>ProgramArguments</key>
<array>
  <string>/bin/bash</string>
  <string>-lc</string>
  <string>cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent" &amp;&amp; /usr/bin/python3 backup.py &gt;&gt; /tmp/ea_backup.log 2&gt;&amp;1</string>
</array>
<key>StartCalendarInterval</key>
<dict><key>Hour</key><integer>23</integer><key>Minute</key><integer>30</integer></dict>
```

`launchctl load` 后才会生效——本次验收**未安装、未测试**该定时任务。

---

## 三、恢复步骤（标准流程）

> ⚠️ 恢复会**覆盖**当前 `Sentence_Agent/study.db` 和整个 `English_Agent/data/` 目录。恢复前建议先把当前状态再备份一份（`python3 backup.py`），以便反悔。

1. **停止服务**
   - 终端前台：`Ctrl+C`
   - 后台 / launchd：结束占用 8000 端口的进程，例如 `lsof -ti :8000 | xargs kill`
2. **确认目标备份存在**
   ```bash
   python3 backup.py --list
   ```
3. **执行恢复**（在 `Sentence_Agent/` 目录下）
   ```bash
   python3 backup.py --restore <备份目录名，如 20261225_205621>
   ```
   预期输出：
   ```
   已恢复数据库 → …/Sentence_Agent/study.db
   已恢复知识库 → …/English_Agent/data
   恢复完成（来自备份 20261225_205621）。
   ```
4. **校验恢复结果**
   ```bash
   # 数据库完整性
   sqlite3 study.db "PRAGMA integrity_check; SELECT COUNT(*) FROM practice_records;"
   # 与备份文件比对（应为相同哈希）
   shasum -a 256 study.db ../backups/<备份名>/study.db
   # 知识库数量
   python3 -c "from knowledge_base import KnowledgeBase; print(KnowledgeBase().stats())"
   ```
   预期：`ok`；练习条数与备份时一致；两个 sha256 相同；知识库 88 词 / 168 句 / 15 语法 / 16 短语 / 7 难点。
5. **重新启动并验证**
   ```bash
   ./start.sh
   ```
   浏览器访问 `http://localhost:8000` → 登录 → 确认「学习统计」次数与恢复后的库一致，能正常取题并提交。
6. 如有异常：换用更早的备份重试，或从**恢复前**额外做的那份备份回滚。

---

## 四、本次验收的实际执行记录

### 4.1 真实备份

| 项目 | 实测值 |
|---|---|
| 执行时间 | 2026-12-25 20:56:21 |
| 命令 | `python3 backup.py` |
| 耗时 | 0.07 秒（`real 0.07`） |
| 输出 | `备份完成 → …/backups/20261225_205621` |
| 体积 | 136 KB |
| 内容 | `study.db`、`backup_meta.json`、`data/` 下 6 个 JSON |
| 源/备 sha256 | study.db `33f766e3…fd98` 双方一致；5 个知识库 JSON 全部一致 |
| 备份库校验 | `PRAGMA integrity_check = ok`，practice_records = 0，error_bank = 0（当时真实库为空） |
| `--list` | 显示 2 份：`20261225_205621`、`20261225_204409` |

### 4.2 临时环境恢复实测

为避免影响真实数据，恢复测试在 `/tmp/ea_restore_test`（真实项目的完整副本）中进行：

1. 在副本里通过界面/接口"学了新内容"：6 条练习记录 + 1 段酒店场景对话（2 轮），副本库变为 `practice_records=6, error_bank=0, dialogue_sessions=1, dialogue_turns=2, weak_points=1`。
2. 把真实备份 `20261225_205621` 复制到副本的 `backups/`，停服务后执行 `python3 backup.py --restore 20261225_205621` → **耗时 54 ms**，输出「已恢复数据库 / 已恢复知识库 / 恢复完成」。
3. 校验：数据库回到 `0/0/0/0/0`，`integrity_check=ok`；`study.db` 与备份 sha256 相同；5 个知识库 JSON 与备份 sha256 全部一致；`KnowledgeBase().stats()` 仍为 88/168/15/16/7。
4. 重新启动副本服务：`/api/health` 200（知识库 88 词）；登录正常；`/api/stats` 显示 `total=0`（与新库一致）；可正常取题并提交，新记录写入成功；学习教练计划接口正常（20 分钟）。
5. 结论：**恢复功能可用，备份内容完整、恢复后系统立即可用**。

### 4.3 备份文件不可被公开访问（实测）

在副本服务运行（含 `backups/` 目录）的情况下逐条请求：

| 请求路径 | 返回 |
|---|---|
| `/backups/` | 404 |
| `/backups/20261225_205621/study.db` | 404 |
| `/backups/20261225_205621/backup_meta.json` | 404 |
| `/static/../backups/20261225_205621/study.db` | 403 |
| `/static/..%2f..%2fbackups/20261225_205621/study.db` | 404 |
| `/static/../Sentence_Agent/study.db` | 403 |
| 已登录后再访问 `/backups/` | 404 |

原因：`backups/` 位于项目根目录，不在 `static/` 下；服务端没有为它注册任何路由，且 `/static/` 有 `realpath` 越界检查。**注意**：这只说明"本机 HTTP 服务不提供访问"，不代表磁盘本身安全——备份文件未加密，任何能登录这台 Mac 的人都能读取，建议把定期备份再拷一份到移动硬盘或加密网盘。

---

## 五、已知限制

1. **不自动加密**：备份是明文 SQLite + JSON。
2. **不异地**：只在本机 `backups/` 目录，磁盘坏了备份一起没。
3. **不增量**：每份都是全量拷贝（目前体量很小，136 KB/份，30 份约 4 MB，暂时不是问题）。
4. **恢复范围固定**：同时覆盖数据库与知识库；不能只恢复其中一个（确需单独恢复时手工拷贝 `backups/<ts>/study.db` 或 `backups/<ts>/data/` 即可）。
5. **多进程/服务运行中恢复不安全**：恢复前必须先停服务，否则可能被旧连接覆盖或读到半截文件。
6. **保留 30 份是硬编码**（`backup.py` 中 `KEEP = 30`），如需调整要改代码。
7. **`.env`、音频、用量记录不在备份内**：丢失后需重新配置/重新生成。
