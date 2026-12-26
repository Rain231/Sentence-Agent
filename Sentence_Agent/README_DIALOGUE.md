# 英语口语陪练 Agent V1.0

基于现有 English_Agent 项目开发的 AI 英语口语陪练功能。让初级水平的你，逐步能用英语进行日常交流。

> 本阶段只做口语陪练，语音识别（ASR）暂未接入，用文字输入英语对话；录音和语音播放功能已就绪。

## 一、快速启动

```bash
cd /Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent
python3 server.py          # 或 python3 server.py 8080
```

- **造句训练**：http://127.0.0.1:8000/
- **口语陪练**：http://127.0.0.1:8000/dialogue

> 零依赖启动：仅用 Python 标准库 + macOS 自带 `say` 命令。

## 二、功能说明

| 功能 | 说明 |
|---|---|
| 8 个对话场景 | 问候/机场/酒店/餐厅/购物/日常/工作/旅行，均有初级对话模式 |
| 文字对话 | 输入英语 → AI 理解 → 生成回复（当前主要交互方式） |
| 语音播放 | AI 回复自动用 macOS `say` 合成语音播放（Samantha 清晰美式女声） |
| 重复播放 | 🔊 按钮重播 AI 最后一句话 |
| 放慢语速 | 🐢 按钮用更慢语速重播 |
| 录音 | 🎙️ 按钮用浏览器 MediaRecorder 录音（ASR 未接入，录完需手动输入文字） |
| 实时纠错 | 你说错时，AI 用「Good try! You should say: …」简短纠正 + 一句中文点明 |
| 难度管理 | Level 1-5 自动调整：连续答对 3 次才升级，听不懂立即降级 |
| 学习报告 | 结束对话时生成本次报告（纠正、生词、建议） |
| 薄弱点同步 | 新发现的语法错误同步到薄弱点库，不覆盖原始知识库 |

## 三、API 配置（AI 对话用 DeepSeek）

AI 对话默认使用**本地模板话术库**（零配置即可运行、可测试）。要接入真实大模型：

```bash
export DEEPSEEK_API_KEY="你的Key"       # 在 https://platform.deepseek.com/api_keys 申请
export DEEPSEEK_MODEL="deepseek-flash"  # 可选，默认 deepseek-flash
```

设置后重启服务即可。未设置时自动回退本地模板，不影响使用。

### 语音合成（TTS）

使用 macOS 自带 `say` 命令，**免费、离线**，无需任何 Key。若在非 macOS 环境需替换为其他 TTS。

### 语音识别（ASR）

**当前未接入**（本阶段选择「暂不做真语音识别」）。已预留接口 `ASRProvider.recognize()`，后续可接入 Whisper / 讯飞 / 阿里云，只需实现该方法。

## 四、技术架构

```
Sentence_Agent/
├── voice_service.py     # 语音服务封装（TTS=macOS say；ASR=预留接口）
├── ai_service.py        # AI 对话封装（DeepSeek + 本地模板回退 + 成本统计）
├── dialogue_service.py  # 口语陪练逻辑（场景/难度/纠错/记录）
├── database.py          # SQLite（新增 dialogue_sessions/turns/weak_points 表）
├── server.py            # 主服务（新增 /dialogue 路由和口语 API）
├── static/
│   ├── dialogue.html/css/js  # 口语陪练页面
│   └── index.html ...         # 原有造句训练（保留，未破坏）
└── api_usage.json       # API 调用次数与成本记录（运行时生成）
```

### 关键设计

1. **语音识别、AI 对话、语音合成分别封装**：`voice_service.py`（TTS+ASR）、`ai_service.py`（对话）、`database.py`（记录），互不耦合。
2. **API Key 用环境变量管理**：`DEEPSEEK_API_KEY`，不写死。
3. **识别失败允许文字输入**：ASR 未接入时，录音后提示手动输入文字。
4. **播放失败允许看文字**：TTS 失败时显示错误并保留对话文本。
5. **记录 API 调用次数和成本**：`api_usage.json` 累计调用次数、token、估算费用。
6. **不未经确认用付费服务**：默认本地模板 + 免费 TTS，DeepSeek 需你自行设置 Key 才启用。
7. **保留造句训练**：原有功能完整保留，新增独立页面和路由，未破坏。

## 五、验收测试结果（2026-12-25）

| # | 验收项 | 结果 |
|---|---|---|
| 1 | 正常录制语音 | ✅ 浏览器 MediaRecorder 录音可用（ASR 未接入，录音后提示文字输入） |
| 2 | 准确识别简单英语 | ⚠️ ASR 暂未接入（按你选择），文字输入替代 |
| 3 | AI 理解回答 | ✅ 本地模板正确理解并轮换提问、纠错 |
| 4 | AI 语音回答 | ✅ macOS say 合成 WAV 音频，前端自动播放 |
| 5 | 重复播放和调语速 | ✅ 重复播放（rate 170）+ 放慢（rate 120） |
| 6 | 一次只问一个问题 | ✅ 每轮只返回一句提问 |
| 7 | 根据水平调整难度 | ✅ 连续 3 次答对升级、听不懂降级 |
| 8 | 保存对话记录 | ✅ SQLite 落盘，刷新后仍存在 |
| 9 | API 失败有备用方案 | ✅ DeepSeek 未配置/失败时回退本地模板；TTS 失败显示文字 |

### 实测片段

```
场景：机场  Level 1
开场：Welcome to the airport. Where are you flying to?

用户：I arrive the airport
纠错：Good try! You should say: I arrive at the airport.
中文：arrive 后面表示到达地点时，用 at 或 in。

用户连续答对 3 次 → 升级 Level 2
用户输入「听不懂」→ 立即降级 Level 1
```

## 六、API 费用估算

| 服务 | 计费方式 | 估算 |
|---|---|---|
| 语音合成（say） | 免费离线 | ¥0 |
| 语音识别（未接入） | — | ¥0 |
| AI 对话（DeepSeek flash，可选） | 约 ¥0.1/百万输入 token、¥1/百万输出 token | 每次对话约 500-2000 token，单次约 ¥0.001-0.002，每天练 10 次约 ¥0.01-0.02/天 |

> 本地模板模式完全免费。接入 DeepSeek 后成本极低（每天几分钱量级）。

## 七、下一阶段建议

1. **接入语音识别（ASR）**：实现真正的「说英语→识别→对话」闭环，推荐 Whisper API 或讯飞/阿里云（有免费额度）。
2. **接入 DeepSeek 真实对话**：设置 `DEEPSEEK_API_KEY` 后，AI 能根据上下文自由对话，突破本地模板的局限。
3. **语音合成音色优化**：`say` 支持多种音色，可换更自然的音色；或接云端 TTS 提升音质。
4. **口语专项纠错**：把口语陪练中发现的语法错误，自动同步到造句训练的错题库，形成「口语发现问题 → 造句强化」的闭环。
5. **学习曲线可视化**：展示每天的对话次数、纠正趋势、难度变化。
