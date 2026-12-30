# Sentence Agent macOS App

项目根目录下的 `SentenceAgent.app` 是原生 macOS 窗口应用：

- 双击后自动启动本地服务并打开独立 WebKit 窗口。
- 复用现有登录、SQLite 数据、音频和全部训练功能。
- 如果 8000 端口已有健康服务，会直接连接，不会重复启动。
- 退出应用时只关闭由应用自己启动的服务；手动启动的服务不会被关闭。
- 服务日志：`~/Library/Logs/SentenceAgent/server.log`

## 重新构建

```bash
cd "/Users/admin/Documents/_rain/1-Projects/英语口语学习"
./mac_app/build_app.sh
```

应用需要与 `Sentence_Agent/` 保持在同一个项目根目录中。若把项目整体移动到新位置，应用仍可工作；如果只移动 `.app`，启动时会提示找不到 `Sentence_Agent/start.sh`。
