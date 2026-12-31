#!/bin/bash
set -euo pipefail
cd "$(dirname "$0")"
[[ "$(uname -sm)" == 'Darwin arm64' ]] || { echo "Use a native arm64 terminal on Apple Silicon."; exit 1; }
for tool in git uv cmake ninja clang node npm curl; do
  command -v "$tool" >/dev/null || { echo "Missing prerequisite: $tool"; exit 1; }
done
node -e 'if (Number(process.versions.node.split(".")[0]) < 24) process.exit(1)' || { echo "Node.js 24+ required"; exit 1; }
bash restore.sh
py=.venv/bin/python
"$py" prepare_sources.py
export npm_config_cache="${npm_config_cache:-$PWD/.runtime/npm-cache}"
"$py" benchmarks/guard.py --out .runtime/build-pressure.jsonl --timeout 1800 -- bash build.sh
"$py" benchmarks/guard.py --out .runtime/build-pressure.jsonl --timeout 900 -- bash web/build.sh
"$py" fetch_models.py --source "${MODEL_SOURCE:-huggingface}"
echo "Installation complete. Run ./start.sh"
