#!/usr/bin/env python3
"""
Push exported YGO match JSON into Feishu Bitable.

Usage:
  python3 scripts/push_to_feishu_bitable.py \
    --input-json matches_export.json \
    --app-id cli_xxx --app-secret xxx \
    --base-token bascnxxx --table-id tblxxx
"""

import argparse
import json
import time
import urllib.request
from typing import Dict, List

TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
BATCH_CREATE_URL = "https://open.feishu.cn/open-apis/bitable/v1/apps/{base_token}/tables/{table_id}/records/batch_create"


def http_post(url: str, payload: dict, headers: dict = None) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if headers:
        for k, v in headers.items():
            req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=30) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_tenant_token(app_id: str, app_secret: str) -> str:
    payload = {"app_id": app_id, "app_secret": app_secret}
    data = http_post(TOKEN_URL, payload)
    if data.get("code") != 0:
        raise RuntimeError(f"Get token failed: {data}")
    return data["tenant_access_token"]


def to_fields(record: dict) -> Dict:
    # Keep only fields we want in Bitable row.
    return {
        "match_id": record.get("match_id", ""),
        "replay_file": record.get("replay_file", ""),
        "played_at": record.get("played_at", ""),
        "player0_name": record.get("player0_name", ""),
        "player1_name": record.get("player1_name", ""),
        "first_player_name": record.get("first_player_name", ""),
        "second_player_name": record.get("second_player_name", ""),
        "player0_deck_name": record.get("player0_deck_name", "未识别"),
        "player1_deck_name": record.get("player1_deck_name", "未识别"),
        "player0_opening_hand": record.get("player0_opening_hand", ""),
        "player1_opening_hand": record.get("player1_opening_hand", ""),
        "player0_main_count": record.get("player0_main_count", 0),
        "player0_extra_count": record.get("player0_extra_count", 0),
        "player1_main_count": record.get("player1_main_count", 0),
        "player1_extra_count": record.get("player1_extra_count", 0),
        "winner": record.get("winner", ""),
        "win_reason": record.get("win_reason", ""),
        "final_lp_p0": record.get("final_lp_p0", ""),
        "final_lp_p1": record.get("final_lp_p1", ""),
        "player0_main_cards": record.get("player0_main_cards", ""),
        "player1_main_cards": record.get("player1_main_cards", ""),
        "player0_extra_cards": record.get("player0_extra_cards", ""),
        "player1_extra_cards": record.get("player1_extra_cards", ""),
    }


def chunks(lst: List, n: int):
    for i in range(0, len(lst), n):
        yield lst[i : i + n]


def push_records(base_token: str, table_id: str, token: str, records: List[dict], batch_size: int = 100):
    url = BATCH_CREATE_URL.format(base_token=base_token, table_id=table_id)
    headers = {"Authorization": f"Bearer {token}"}

    ok = 0
    failed = 0

    for part in chunks(records, batch_size):
        req_records = [{"fields": to_fields(r)} for r in part if "error" not in r]
        if not req_records:
            continue

        payload = {"records": req_records}
        resp = http_post(url, payload, headers=headers)
        if resp.get("code") == 0:
            added = len(resp.get("data", {}).get("records", []))
            ok += added
            print(f"batch ok: +{added}")
        else:
            failed += len(req_records)
            print(f"batch failed: {resp}")

        time.sleep(0.2)

    return ok, failed


def main():
    ap = argparse.ArgumentParser(description="Push YGO records into Feishu Bitable")
    ap.add_argument("--input-json", required=True)
    ap.add_argument("--app-id", required=True)
    ap.add_argument("--app-secret", required=True)
    ap.add_argument("--base-token", required=True)
    ap.add_argument("--table-id", required=True)
    ap.add_argument("--batch-size", type=int, default=100)
    args = ap.parse_args()

    with open(args.input_json, "r", encoding="utf-8") as f:
        records = json.load(f)

    token = get_tenant_token(args.app_id, args.app_secret)
    ok, failed = push_records(args.base_token, args.table_id, token, records, args.batch_size)

    print(f"done. inserted={ok}, failed={failed}")


if __name__ == "__main__":
    main()
