#!/usr/bin/env bash
set -euo pipefail
cd "/Users/remark/Documents/游戏王"
nohup python3 -u scripts/ygopro2_autosave.py --debug --activate >>/tmp/ygopro2-autosave.log 2>&1 &
echo "started: $!"
echo "log: /tmp/ygopro2-autosave.log"
