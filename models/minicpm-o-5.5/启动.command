#!/bin/bash
cd "$(dirname "$0")" || exit 1
./start.sh || { echo "启动未完成，请查看上方信息。";exit 1; }
if [ "${OMNI_NO_OPEN:-0}" != "1" ]; then
  /usr/bin/open "http://127.0.0.1:9529/"
fi
