#!/bin/bash
# 英语学习 Agent 启动脚本
# 用法：./start.sh
# 从本机环境变量或 .env 文件读取配置

set -e
cd "$(dirname "$0")"

# 若存在 .env 文件则加载（.env 应被 git 忽略，不提交）
if [ -f ".env" ]; then
  set -a
  source .env
  set +a
fi

# 检查是否已配置密码哈希
if [ -z "$OWNER_PASSWORD_HASH" ]; then
  echo "⚠️  尚未配置密码。请先运行："
  echo "    python3 auth.py <你的密码>"
  echo "  然后将输出的哈希写入 .env 文件（参考 .env.example）："
  echo "    OWNER_USERNAME=admin"
  echo "    OWNER_PASSWORD_HASH=<哈希>"
  echo "    FORCE_SECURE_COOKIE=0   # 本地 http 用 0；公网 HTTPS 用 1"
  echo ""
  echo "  也可以临时用环境变量启动："
  echo "    OWNER_PASSWORD_HASH='...' python3 server.py"
  exit 1
fi

echo "✅ 启动英语学习 Agent..."
exec python3 server.py 8000
