#!/usr/bin/env bash
set -euo pipefail
pkill -f "scripts/ygopro2_autosave.py" || true
rm -f /tmp/ygopro2_autosave.lock || true
echo "stopped"
