#!/bin/bash
set -euo pipefail
here="$(cd "$(dirname "$0")" && pwd)"
cd "$here/../src/demo/app/playground"
if [[ ! -x node_modules/.bin/vite || ! -x node_modules/.bin/tsc || "${1:-}" == "--clean" ]]; then
  npm ci --no-audit --no-fund --prefer-offline
fi
export VITE_CLIENT_TRACE_UPLOAD=0 VITE_PLAYGROUND_DEFAULT_API=/ VITE_PLAYGROUND_ALLOW_FC=1 VITE_MCP_ENABLED=0
npm run build
node "$here/examples.mjs"
node "$here/pack.mjs"
