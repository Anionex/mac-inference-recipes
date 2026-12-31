#!/bin/bash
set -eu
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export PYTHONDONTWRITEBYTECODE=1
if [ ! -x .venv/bin/python ]; then
  echo "此目录的独立 Python 环境缺失，请在本目录运行./install.sh。"
  exit 1
fi
exec .venv/bin/python -I runtime/service.py "$@"
