# English Agent V1.0.1 数据完整性报告（DATA_INTEGRITY_REPORT）

> 核对日期：2026-12-25
> 结论：**修复前后真实数据零改动**。`study.db` 与 6 个知识库 JSON 的 SHA256 与修复前备份逐一相同、逐字节 `cmp` 一致；真实库 `PRAGMA integrity_check = ok`，五张业务表记录数均为 0，文件大小 28672 字节、mtime 仍为备份前（20:45:45）。全部测试只在 `/tmp`（系统临时目录）的独立副本中运行，未对真实库做任何写入或破坏性测试。

---

## 1. 修复前备份（硬性要求，已完成）

| 项目 | 内容 |
|---|---|
| 备份命令 | `cd Sentence_Agent && python3 backup.py`（项目自带备份脚本） |
| 备份时间 | 2026-12-25 21:08:54（`backups/20261225_210854/backup_meta.json`：`{"time": "2026-12-25T21:08:54", "db": true, "kb": true}`） |
| 备份目录 | `backups/20261225_210854/` |
| 校验清单 | `backups/20261225_210854/SHA256SUMS.txt`（同目录内 `shasum -a 256 -c` 全部 OK，见 §1.2） |
| 历史备份 | `backups/20261225_204409/`、`backups/20261225_205621/` 保持原样未动 |

### 1.1 备份文件清单与 SHA256

| 备份文件 | 大小（字节） | SHA256 |
|---|---|---|
| `backups/20261225_210854/study.db` | 28672 | `33f766e342e14d4d4363876f2da8f25220be64f0e44965d79026a93a9b38fd98` |
| `backups/20261225_210854/data/dialogues.json` | 14228 | `cdb061f20580d7e19faac251c8e67500e194745bf2dbf492997b2a054e3c8df5` |
| `backups/20261225_210854/data/difficult.json` | 3864 | `0c56302133ff48769da2a154559d88c26c70f27eece0b98f8cc719ed3d0e580b` |
| `backups/20261225_210854/data/grammar.json` | 6499 | `47a11c21960affb3c8b1d9ba16dbf27f6f7047ac41ab94a0411e0e88aa211d02` |
| `backups/20261225_210854/data/phrases.json` | 4000 | `daeacd84c4f636ae89a023667e4cf9a5c6e3859e43f06b8b52745e745bf78e01` |
| `backups/20261225_210854/data/sentences.json` | 48133 | `6e7561c161ba5aa392de0125526956bb72bd9f076aaa1790928e40fc51848e83` |
| `backups/20261225_210854/data/vocabulary.json` | 22906 | `d7a6d8bebf22dff87653431623e6431ffabf991bdc75685c45a7dd67572cfe07` |
| `backups/20261225_210854/backup_meta.json` | 63 | `99430bbcb607f44e0ff48f70903f1e7975bd7815b7a786a7947148c381a0b83d` |
| `backups/20261225_210854/SHA256SUMS.txt` | 687 | （清单文件本身不列入清单） |

### 1.2 备份目录自校验（实际输出）

```
$ cd backups/20261225_210854 && shasum -a 256 -c SHA256SUMS.txt
./backup_meta.json: OK
./data/dialogues.json: OK
./data/difficult.json: OK
./data/grammar.json: OK
./data/phrases.json: OK
./data/sentences.json: OK
./data/vocabulary.json: OK
./study.db: OK
```

---

## 2. 修复完成后真实数据核对（实际命令与实际输出）

### 2.1 真实源文件 SHA256（修复后）

```
$ shasum -a 256 Sentence_Agent/study.db English_Agent/data/*.json
33f766e342e14d4d4363876f2da8f25220be64f0e44965d79026a93a9b38fd98  Sentence_Agent/study.db
cdb061f20580d7e19faac251c8e67500e194745bf2dbf492997b2a054e3c8df5  English_Agent/data/dialogues.json
0c56302133ff48769da2a154559d88c26c70f27eece0b98f8cc719ed3d0e580b  English_Agent/data/difficult.json
47a11c21960affb3c8b1d9ba16dbf27f6f7047ac41ab94a0411e0e88aa211d02  English_Agent/data/grammar.json
daeacd84c4f636ae89a023667e4cf9a5c6e3859e43f06b8b52745e745bf78e01  English_Agent/data/phrases.json
6e7561c161ba5aa392de0125526956bb72bd9f076aaa1790928e40fc51848e83  English_Agent/data/sentences.json
d7a6d8bebf22dff87653431623e6431ffabf991bdc75685c45a7dd67572cfe07  English_Agent/data/vocabulary.json
```

与 §1.1 备份哈希逐一比对：**7/7 完全一致**。

### 2.2 逐字节比对备份

```
$ cmp -s Sentence_Agent/study.db backups/20261225_210854/study.db && echo 一致   → study.db 与备份一致
$ for f in English_Agent/data/*.json; do cmp -s "$f" "backups/20261225_210854/data/$(basename $f)" ...
dialogues.json 与备份一致
difficult.json 与备份一致
grammar.json 与备份一致
phrases.json 与备份一致
sentences.json 与备份一致
vocabulary.json 与备份一致
```

### 2.3 真实库只读核对（`mode=ro`，不会创建 -wal/-shm，也不会改 mtime）

```
$ sqlite3 "file:Sentence_Agent/study.db?mode=ro" "PRAGMA integrity_check; SELECT … COUNT(*) …"
ok
practice_records|0
error_bank|0
dialogue_sessions|0
dialogue_turns|0
weak_points|0
sqlite_sequence|5
```

| 核对项 | 修复前基线（备份时） | 修复后 | 结论 |
|---|---|---|---|
| `study.db` SHA256 | `33f766…fd98` | `33f766e342e14d4d4363876f2da8f25220be64f0e44965d79026a93a9b38fd98` | 一致 |
| 文件大小 | 28672 字节 | 28672 字节 | 一致 |
| 文件修改时间 | 2026-12-25 20:45:45 | 2026-12-25 20:45:45（未变） | 一致 |
| `PRAGMA integrity_check` | ok | ok | 一致 |
| `practice_records` | 0 | 0 | 一致 |
| `error_bank` | 0 | 0 | 一致 |
| `dialogue_sessions` | 0 | 0 | 一致 |
| `dialogue_turns` | 0 | 0 | 一致 |
| `weak_points` | 0 | 0 | 一致 |
| 知识库 6 个 JSON | 见 §1.1 | 哈希与备份一致，`cmp` 一致 | 未被覆盖 |
| 真实目录残留 `study.db-wal` / `study.db-shm` | 无 | 无 | 未被打开写入 |
| `Sentence_Agent/api_usage.json` | 不存在 | 不存在 | 未产生真实调用记录 |

> 真实 `study.db` 从未启动过服务、从未被任何测试进程以读写方式打开；修复完成后只做了 `shasum`、`cmp` 与 `sqlite3 mode=ro` 三类只读操作。

---

## 3. 测试数据隔离（如何保证不碰真实数据）

| 保护措施 | 具体实现 / 证据 |
|---|---|
| 所有运行测试用独立临时副本 | `tests/regression_v101.py`、`tests/browser_check_v101.py` 每次运行把 `Sentence_Agent`（显式排除 `study.db`、`study.db-*`、`audio`、`__pycache__`、`api_usage.json`）与 `English_Agent/data` 复制到 `tempfile.mkdtemp(prefix="ea_v101_test_")`；测试库是该临时目录里新建的空库（本次运行路径形如 `/var/folders/…/T/ea_v101_test_jc5wdxuf/Sentence_Agent/study.db`） |
| 故障注入用第二份独立副本 | `tests/regression_v101.py` 另建 `temp_dir/fault_only/Sentence_Agent`，把路径作为参数传给 `tests/db_fault_injection_v101.py`；脚本开头做硬校验：库路径必须以传入的临时目录开头，且 **不得等于真实库路径**，否则直接退出（代码内 `assert`） |
| 基线复现用 `/tmp` 快照 + 探针副本 | 修复前快照 `/tmp/ea_v100_src` 为只读素材；K-02 修复前复现用 `/tmp/ea_v100_k02_probe` 副本（已删除），耗时 5.21 s 的锁死发生在探针库里 |
| 测试服务用临时随机密码 | 测试实例的 `OWNER_PASSWORD_HASH` 是运行时用 `auth.generate_password_hash()` 现算的临时密码（`FORCE_SECURE_COOKIE=0`），不读取真实 `.env`（项目根目录当前也没有 `.env`） |
| 强制本地模板 | 测试环境 `DEEPSEEK_API_KEY=""`，不会把临时对话发往外部服务，也不会生成 `api_usage.json` |
| 测试结束清理 | 子进程 `terminate` → 超时 `kill`；临时目录 `shutil.rmtree` 删除（日志与结果 JSON 先复制到 `tests/results/` 保留） |
| 真实知识库不被覆盖 | 代码中所有知识库读取为只读；`English_Agent/data/*.json` 没有写入路径；测试只操作临时副本里的 data 副本（浏览器检查在临时副本中改写了其 `public_about.html`/`public_method.html`，真实 `Sentence_Agent/static/` 未动） |

### 3.1 临时库最终状态（来自 `regression_v101.json` 的实际输出）

```
J-01 临时库 integrity_check=ok counts={'practice_records': 40, 'error_bank': 2, 'dialogue_sessions': 1, 'dialogue_turns': 10, 'weak_points': 5} expected=40
J-02 临时库：error_bank=2 且 review_count 最大为 2（复习记录保留）
J-03 临时库：口语 1 次会话 / 10 轮对话 / 薄弱点 >=4 类
```

这些记录全部只存在于已被删除的临时副本里；真实库记录数仍为 §2.3 的 0。

---

## 4. 备份恢复可用性说明

- 备份由项目自带 `backup.py` 生成，目录结构与 `BACKUP_RESTORE_GUIDE.md` 约定一致：`study.db` → `Sentence_Agent/study.db`；`data/*.json` → `English_Agent/data/`。
- 恢复前请停服；恢复后可用以下命令复核（与本次相同的核对口径）：

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习"
shasum -a 256 Sentence_Agent/study.db English_Agent/data/*.json
sqlite3 "file:Sentence_Agent/study.db?mode=ro" "PRAGMA integrity_check; SELECT COUNT(*) FROM practice_records;"
```

- 修复前后备份未被修改（`shasum -a 256 -c SHA256SUMS.txt` 再次校验全部 OK）。

---

## 5. 结论

| 硬性要求 | 结果 |
|---|---|
| 先备份 `study.db` 和知识库 JSON | ✅ `backups/20261225_210854/`（21:08:54，早于全部代码修改与测试） |
| 记录备份文件 SHA256 | ✅ `SHA256SUMS.txt` + 本报告 §1.1 |
| 不允许清空真实学习记录 | ✅ 记录数修复前后均为 0（原有即为空库），哈希未变 |
| 不允许覆盖原始知识库 | ✅ 6 个 JSON 哈希与备份一致、`cmp` 一致 |
| 不允许用真实数据库做破坏性测试 | ✅ 全部测试在临时副本；故障注入脚本内置"拒绝真实路径"断言 |
| 完成后核对真实数据库 SHA256 及记录数量 | ✅ §2.1~§2.3 |