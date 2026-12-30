# Sentence Agent · 英语口语学习助手

一个在本地运行的英语学习应用，把「看懂」练成「能说出来」。支持造句训练、听力听写、情景对话、Coach 复盘和错题复习，并提供可直接双击启动的 macOS 应用。

## 功能

- **造句训练**：按选句引擎出题，支持一次作答 5 句，提交后统一判分与讲解。
- **听力听写**：语音播放与听写练习，学习记录自动入库。
- **情景对话 / Coach**：围绕真实场景练习表达，并获得针对性反馈。
- **错题复习**：错题以表格集中展示，可逐条或一键复习全部；已掌握或标记为「太简单」的句子不再出现。
- **学习统计**：记录练习次数、正确率、易错知识点与学习进度。
- **macOS 应用**：原生窗口启动，自动拉起和关闭本地服务，无需手动开浏览器。

## 快速开始

项目只依赖 Python 3 标准库，无需安装第三方 Python 包。

```bash
cd Sentence_Agent
python3 auth.py '<你的密码>'
cp .env.example .env
# 将上一步输出的哈希填入 .env 的 OWNER_PASSWORD_HASH，并加上单引号
./start.sh
```

然后访问 <http://127.0.0.1:8000>，默认用户名为 `admin`。

### 使用 macOS 应用

在项目根目录运行 `./mac_app/build_app.sh` 生成 `SentenceAgent.app`，之后直接双击即可。应用会复用同一套账号与学习数据。

详细说明见 [docs/MAC_APP.md](docs/MAC_APP.md)。

## 目录结构

```text
.
├── Sentence_Agent/   # Web 服务、选句引擎、题库与前端页面
├── English_Agent/    # 基础知识库
├── mac_app/          # macOS 原生应用源码与构建脚本
├── tests/            # 单元测试、回归测试与浏览器测试
└── docs/             # 设计、验收与使用文档
```

## 本地数据与隐私

以下内容仅保存在本机，已通过 `.gitignore` 排除，不会提交到 GitHub：

- `Sentence_Agent/.env`：账号密码哈希与可选的模型 API Key
- `Sentence_Agent/study.db`：学习记录与错题数据
- `Sentence_Agent/audio/`、`backups/`：语音缓存与数据库备份
- `SentenceAgent.app/`：本机构建产物

## 测试

```bash
python3 tests/unit_selector_v2.py
python3 tests/regression_v101.py
```

测试脚本都在 `tests/` 目录下，可按需单独运行。更多设计与验收资料见 [docs/](docs/)。
