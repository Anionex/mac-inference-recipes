#!/bin/bash
# Recreate the Python environment explicitly. Start/stop never install or download.
set -euo pipefail
cd "$(dirname "$0")"
export PATH="$HOME/.local/bin:/opt/homebrew/bin:/usr/local/bin:/usr/bin:/bin:/usr/sbin:/sbin:$PATH"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.runtime/uv-cache}"
command -v uv >/dev/null
if [ ! -x .venv/bin/python ]; then uv venv --python 3.12 .venv; fi
uv --no-config pip install --default-index https://pypi.org/simple --python .venv/bin/python -r runtime/requirements.lock
.venv/bin/python -c 'import aiohttp, psutil'
