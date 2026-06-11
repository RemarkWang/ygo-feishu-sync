# ygo-feishu-sync

> An incremental, dedup-aware sync pipeline from local YGOPro replay files into Feishu Bitable — built to replace manual data entry for thousands of match records.

The data-ingestion layer that powers a personal Yu-Gi-Oh! analytics workflow. Three stages:

1. **Capture** — `ygopro2_autosave.py` watches YGOPro2's UI and auto-saves spectator replays the moment a match ends.
2. **Parse + Export** — `export_ygo_matches*.py` walks the replay directory, decodes binary replays via the engine layer, and emits structured JSON/CSV.
3. **Push** — `push_to_feishu_bitable*.py` batches records into Feishu Bitable with deduplication against existing rows.

Glued together by `export_incremental.sh`, which tracks state to ingest only new replays since the last run.

## What's interesting here

This isn't a generic Feishu Bitable client — it's a real production pipeline that solves a real workflow problem:

- **Incremental sync, not full re-import.** State is tracked in `.incremental_state.json`; only unseen replay hashes are processed.
- **Deduplication against remote.** `push_to_feishu_bitable_cn_dedup.py` lists existing records and matches by `match_id` so re-runs never create duplicates, even if local state is reset.
- **Bilingual field mapping.** Chinese field names in Bitable (`对局ID`, `先手玩家`, etc.) are mapped from English keys via `CN_FIELD_MAP` — clean separation of code vs schema.
- **GUI automation that survives app updates.** `ygopro2_autosave.py` uses macOS Accessibility APIs (CGPoint, ctypes) rather than fragile pixel-matching, so it keeps working when YGOPro2 UI shifts.
- **Iterated three times in public.** Three versions of both the exporter and pusher are kept side-by-side, showing the evolution of requirements.

## Repository layout

```
ygo-feishu-sync/
│
├── Capture
│   ├── ygopro2_autosave.py            macOS GUI automation to auto-save replays
│   ├── start_ygopro2_autosave.sh
│   └── stop_ygopro2_autosave.sh
│
├── Parse + Export                     YGOPro replay (.yrp) → JSON/CSV
│   ├── export_ygo_matches.py          v1 — basic deck + turn-order detection
│   ├── export_ygo_matches_v2.py       v2 — improved field coverage
│   └── export_ygo_required_fields.py  v3 — minimal field set with archetype tagging
│
├── Push                                JSON → Feishu Bitable
│   ├── push_to_feishu_bitable.py            v1 — English field names
│   ├── push_to_feishu_bitable_cn.py         v2 — Chinese field names
│   └── push_to_feishu_bitable_cn_dedup.py   v3 — adds dedup against existing rows ⭐
│
└── Orchestration
    └── export_incremental.sh           Tracks state, runs only on new replays
```

## Quick start

### 1. Get Feishu API credentials

You need a Feishu app with **Bitable read+write** scope:

1. Go to https://open.feishu.cn (CN) or https://open.larksuite.com (intl)
2. Create a custom app → grab `app_id` and `app_secret`
3. Open the target Bitable spreadsheet — its URL contains `apps/<base_token>/`
4. Open the table → URL has `tables/<table_id>?`

### 2. Export replays

```bash
# Walk the replay dir and emit a single export JSON
python3 export_ygo_required_fields.py \
  --replay-dir "~/Library/Application Support/MyCardLibrary/ygopro/replay/games" \
  --out-json matches_export.json
```

### 3. Push to Feishu (with dedup)

```bash
python3 push_to_feishu_bitable_cn_dedup.py \
  --input-json matches_export.json \
  --app-id   "cli_xxxxxxxxxxxxxxxx" \
  --app-secret "xxxxxxxxxxxxxxxxxxxxxx" \
  --base-token "bascnxxxxxxxxxxxxxxxx" \
  --table-id   "tblxxxxxxxxxxxxxxxx"
```

### 4. Incremental pipeline

```bash
# After step 1-3 work end-to-end, schedule this:
./export_incremental.sh
```

It tracks which replay hashes have been seen in `.incremental_state.json` and only processes new ones.

## Dependencies

This repo is **pure Python stdlib + bash** — no `pip install` required.

Runtime expectations:

| Dependency | Where it comes from |
|---|---|
| YGOPro replay parsers (`yrp_parser.py` etc.) | [RemarkWang/yrp-parser](https://github.com/RemarkWang/yrp-parser) — symlink or copy into `~/` |
| YGOPro engine for winner determination | Same as yrp-parser dependencies |
| Replay files | YGOPro / YGOPro2 stores them locally |
| Feishu Bitable | A spreadsheet you own with the app's scope granted |

Several scripts hard-code paths like `~/yrp_parser.py` and `~/Documents/游戏王/...` reflecting my local layout. Adjust the path constants near the top of each script for your environment.

## Security notes

- **All API credentials are passed via CLI arguments, never read from files.** No `config.json` with embedded secrets, no `.env` parsing.
- The example placeholders in usage docs (`cli_xxx`, `bascnxxx`) are not real tokens.
- `.gitignore` excludes any exported JSON/CSV files so your personal match history doesn't accidentally get committed.

## Related repositories

- [RemarkWang/yrp-parser](https://github.com/RemarkWang/yrp-parser) — Replay-format parsers (upstream of the Parse stage here)
- [RemarkWang/yugioh-kt-copilot](https://github.com/RemarkWang/yugioh-kt-copilot) — KT Copilot (downstream consumer of the data this pipeline produces)

## License

[MIT](LICENSE) — Tairan Wang, 2026.
