#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
export UV_CACHE_DIR="${UV_CACHE_DIR:-$PWD/.runtime/uv-cache}"
uv --no-config pip install --default-index https://pypi.org/simple --python .venv/bin/python -r benchmarks/requirements.lock
.venv/bin/python benchmarks/prepare.py
exec .venv/bin/python benchmarks/run.py "$@"
