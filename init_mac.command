#!/bin/zsh
set -euo pipefail

DIR="$(cd "$(dirname "$0")" && pwd)"
cd "$DIR"

mkdir -p logs

_dialog_ok() {
  local msg="$1"
  /usr/bin/osascript -e "display dialog \"${msg//\"/\\\"}\" buttons {\"OK\"} default button 1" >/dev/null 2>&1 || true
}

if ! command -v python3 >/dev/null 2>&1; then
  echo "未找到 python3，请先安装或在 PATH 中配置 python3。"
  _dialog_ok "未找到 python3，请先安装或在 PATH 中配置 python3。"
  exit 1
fi

if ! python3 -m pip --version >/dev/null 2>&1; then
  echo "未找到 pip，请先确保 python3 自带 pip（python3 -m ensurepip）。"
  _dialog_ok "未找到 pip，请先确保 python3 自带 pip（python3 -m ensurepip）。"
  exit 1
fi

echo "安装/更新依赖 requirements.txt..."
python3 -m pip install -r requirements.txt

echo "修复 .command 执行权限..."
chmod +x \
  init_mac.command \
  start_server.command \
  start_boss.command \
  start_leader.command \
  start_watchdog.command \
  stop_all.command 2>/dev/null || true

echo "完成：现在可以直接双击 .command 文件使用。"
_dialog_ok "完成：现在可以直接双击 start_boss.command / start_leader.command / start_watchdog.command 使用。"
