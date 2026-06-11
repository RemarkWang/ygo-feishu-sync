#!/usr/bin/env bash
set -euo pipefail

python3 - <<'PY'
import os, json, csv, tempfile, subprocess, hashlib
from pathlib import Path

REPLAY_DIR = Path('/Users/remark/Library/Application Support/MyCardLibrary/ygopro/replay/游戏王agent')
WORK_DIR = Path('/Users/remark/Documents/游戏王')
EXPORT_SCRIPT = WORK_DIR / 'scripts/export_ygo_matches_v2.py'

STATE_FILE = WORK_DIR / '.incremental_state.json'
OUT_JSON = WORK_DIR / '数据集/对局_全量历史.json'
OUT_CSV = WORK_DIR / '数据集/对局_全量历史.csv'

WORK_DIR.mkdir(parents=True, exist_ok=True)
OUT_JSON.parent.mkdir(parents=True, exist_ok=True)

state = {'seen': []}
if STATE_FILE.exists():
    try:
        state = json.load(open(STATE_FILE, 'r', encoding='utf-8'))
    except Exception:
        pass
seen = set(state.get('seen', []))

def fp(p: Path):
    st = p.stat()
    raw = f"{p}|{st.st_size}|{int(st.st_mtime)}"
    return hashlib.sha1(raw.encode('utf-8')).hexdigest()

all_files = sorted(REPLAY_DIR.glob('*.yrp'))
new_files = [p for p in all_files if fp(p) not in seen]

rows = []
new_seen = set(seen)

for p in new_files:
    tmp = tempfile.NamedTemporaryFile(delete=False, suffix='.json')
    tmp.close()
    subprocess.run([
        'python3', str(EXPORT_SCRIPT),
        '--file', str(p),
        '--out-json', tmp.name,
        '--out-csv', '/tmp/_tmp.csv'
    ], check=False)
    try:
        part = json.load(open(tmp.name, 'r', encoding='utf-8'))
        if isinstance(part, list):
            rows.extend(part)
    except Exception:
        pass
    os.unlink(tmp.name)
    new_seen.add(fp(p))

json.dump(rows, open(OUT_JSON, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

if rows:
    keys = sorted({k for r in rows for k in r.keys()})
    with open(OUT_CSV, 'w', encoding='utf-8-sig', newline='') as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        w.writerows(rows)
else:
    open(OUT_CSV, 'w', encoding='utf-8-sig').close()

json.dump({'seen': sorted(new_seen)}, open(STATE_FILE, 'w', encoding='utf-8'), ensure_ascii=False, indent=2)

print(f'Total files: {len(all_files)}')
print(f'New files  : {len(new_files)}')
print(f'Export rows: {len(rows)}')
print(f'JSON: {OUT_JSON}')
print(f'CSV : {OUT_CSV}')
print(f'STATE: {STATE_FILE}')
PY
