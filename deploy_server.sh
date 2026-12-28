#!/usr/bin/env bash
set -euo pipefail

echo "=========================================="
echo "  课程 DDL 提醒助手 - 云服务器一键部署"
echo "=========================================="

if ! command -v docker >/dev/null 2>&1; then
  echo "[错误] 未检测到 Docker，请先安装 Docker："
  echo "  curl -fsSL https://get.docker.com | sh"
  exit 1
fi

read -r -p "请输入操作台对外端口 [默认 18765，避免与 3000 等已有服务冲突]: " HOST_PORT
HOST_PORT="${HOST_PORT:-18765}"

read -r -p "请设置网页操作台访问密码 [强烈建议填写，回车则不设密码]: " ACCESS_PWD

cat > .env <<EOF
DDL_HOST_PORT=${HOST_PORT}
DDL_ACCESS_PASSWORD=${ACCESS_PWD}
EOF

mkdir -p data/profiles

echo ">>> 正在构建并后台启动容器（首次构建需下载 Chromium，约 1~3 分钟）..."
docker compose up -d --build

echo ""
echo "✅ 部署完成！"
echo "1. 请在云服务器控制台安全组放行 TCP 端口: ${HOST_PORT}"
echo "2. 浏览器访问操作台: http://<你的服务器IP>:${HOST_PORT}"
if [ -n "${ACCESS_PWD}" ]; then
  echo "3. 登录弹框用户名填 admin，密码为你刚才设置的密码"
fi
echo "4. 首次同步登录态：在本地电脑登录后，将本地 data/profiles/*_state.json 通过网页【导入会话】按钮上传即可。"
