# launchd 配置模板（macOS 服务自启/自动恢复）

> 用途：让英语学习服务在 Mac 开机后自动运行、异常退出后自动重启。
> 此文件为模板，实际启用时需替换其中的路径和密码哈希。

## 一、服务自启配置

创建文件 `~/Library/LaunchAgents/com.english-agent.server.plist`：

```xml
<?xml version="1.0" encoding="UTF-8"?>
<!DOCTYPE plist PUBLIC "-//Apple//DTD PLIST 1.0//EN" "http://www.apple.com/DTDs/PropertyList-1.0.dtd">
<plist version="1.0">
<dict>
    <key>Label</key>
    <string>com.english-agent.server</string>

    <key>ProgramArguments</key>
    <array>
        <string>/usr/bin/python3</string>
        <string>/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent/server.py</string>
        <string>8000</string>
    </array>

    <!-- 环境变量：所有者账号和密码哈希（密码哈希用 auth.py 生成） -->
    <key>EnvironmentVariables</key>
    <dict>
        <key>OWNER_USERNAME</key>
        <string>admin</string>
        <key>OWNER_PASSWORD_HASH</key>
        <string>替换为你的密码哈希</string>
        <key>FORCE_SECURE_COOKIE</key>
        <string>1</string>
    </dict>

    <!-- 异常退出自动重启 -->
    <key>KeepAlive</key>
    <true/>

    <!-- 开机自启 -->
    <key>RunAtLoad</key>
    <true/>

    <!-- 工作目录 -->
    <key>WorkingDirectory</key>
    <string>/Users/admin/Documents/_rain/1-Projects/英语口语学习/Sentence_Agent</string>

    <!-- 日志 -->
    <key>StandardOutPath</key>
    <string>/tmp/english-agent.log</string>
    <key>StandardErrorPath</key>
    <string>/tmp/english-agent.err.log</string>
</dict>
</plist>
```

## 二、加载/卸载命令

```bash
# 加载（启用自启）
launchctl load ~/Library/LaunchAgents/com.english-agent.server.plist

# 卸载（停止自启）
launchctl unload ~/Library/LaunchAgents/com.english-agent.server.plist

# 查看状态
launchctl list | grep english-agent
```

## 三、cloudflared 隧道自启（可选，同法）

创建 `~/Library/LaunchAgents/com.english-agent.tunnel.plist`，`ProgramArguments` 为：

```xml
<array>
    <string>/usr/local/bin/cloudflared</string>
    <string>tunnel</string>
    <string>--url</string>
    <string>http://127.0.0.1:8000</string>
</array>
```

同样设 `KeepAlive=true` 实现自动重连。

## 四、注意事项

- `KeepAlive=true` 会在服务退出后自动拉起，实现「异常退出恢复」。
- 密码哈希放在 plist 的 `EnvironmentVariables` 中，**不要提交到公开仓库**。
- 首次启用前先手动运行验证一次，确认服务能正常启动。
