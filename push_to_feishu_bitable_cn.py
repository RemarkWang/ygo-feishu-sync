#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import json
import time
import urllib.request
from typing import Dict, List, Any

TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
BATCH_CREATE_URL = "https://open.feishu.cn/open-apis/bitable/v1/apps/{base_token}/tables/{table_id}/records/batch_create"

CN_FIELD_MAP = {
    "match_id": "对局ID",
    "replay_file": "录像文件名",
    "replay_path": "录像路径",
    "played_at": "对局时间",
    "player0_name": "玩家0名称",
    "player1_name": "玩家1名称",
    "player0_is_first": "玩家0先手",
    "player1_is_first": "玩家1先手",
    "first_player_name": "先手玩家",
    "second_player_name": "后手玩家",
    "player0_deck_name": "玩家0卡组名称",
    "player1_deck_name": "玩家1卡组名称",
    "player0_opening_hand": "玩家0初始手牌",
    "player1_opening_hand": "玩家1初始手牌",
    "player0_main_count": "玩家0主卡组数量",
    "player0_extra_count": "玩家0额外卡组数量",
    "player1_main_count": "玩家1主卡组数量",
    "player1_extra_count": "玩家1额外卡组数量",
    "player0_main_ids": "玩家0主卡组ID列表",
    "player1_main_ids": "玩家1主卡组ID列表",
    "player0_extra_ids": "玩家0额外卡组ID列表",
    "player1_extra_ids": "玩家1额外卡组ID列表",
    "player0_main_cards": "玩家0主卡组卡名",
    "player1_main_cards": "玩家1主卡组卡名",
    "player0_extra_cards": "玩家0额外卡组卡名",
    "player1_extra_cards": "玩家1额外卡组卡名",
    "winner": "胜者",
    "win_reason": "胜利方式",
    "final_lp_p0": "玩家0最终LP",
    "final_lp_p1": "玩家1最终LP",
    "raw_log": "对局原始日志",
    "error": "错误信息",
}

REQUIRED_KEYS = [
    "match_id","replay_file","played_at","player0_name","player1_name",
    "first_player_name","second_player_name","player0_deck_name","player1_deck_name",
    "player0_opening_hand","player1_opening_hand","winner","win_reason","final_lp_p0","final_lp_p1",
]

NUMERIC_KEYS = {"player0_main_count","player0_extra_count","player1_main_count","player1_extra_count"}

def http_post(url: str, payload: dict, headers: dict = None) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if headers:
        for k, v in headers.items():
            req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=60) as resp:
        return json.loads(resp.read().decode("utf-8"))

def get_tenant_token(app_id: str, app_secret: str) -> str:
    data = http_post(TOKEN_URL, {"app_id": app_id, "app_secret": app_secret})
    if data.get("code") != 0:
        raise RuntimeError(f"获取 tenant_access_token 失败: {data}")
    return data["tenant_access_token"]

def normalize_value(key: str, value: Any) -> Any:
    if value is None:
        return ""
    if key in NUMERIC_KEYS:
        try:
            if isinstance(value, str) and value.strip() == "":
                return ""
            return int(value)
        except Exception:
            return str(value)
    if isinstance(value, bool):
        return "是" if value else "否"
    return str(value)

def map_record_fields(record: dict, mode: str) -> Dict[str, Any]:
    keys = REQUIRED_KEYS if mode == "required" else [k for k in record.keys() if k in CN_FIELD_MAP]
    return {CN_FIELD_MAP[k]: normalize_value(k, record.get(k, "")) for k in keys}

def chunks(lst: List[Any], n: int):
    for i in range(0, len(lst), n):
        yield lst[i:i+n]

def push_records(base_token: str, table_id: str, token: str, records: List[dict], mode: str, batch_size: int = 100):
    url = BATCH_CREATE_URL.format(base_token=base_token, table_id=table_id)
    headers = {"Authorization": f"Bearer {token}"}
    ok = failed = 0
    for part in chunks(records, batch_size):
        req_records = [{"fields": map_record_fields(r, mode)} for r in part if "error" not in r]
        if not req_records:
            continue
        resp = http_post(url, {"records": req_records}, headers=headers)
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
    ap = argparse.ArgumentParser()
    ap.add_argument("--input-json", required=True)
    ap.add_argument("--app-id", required=True)
    ap.add_argument("--app-secret", required=True)
    ap.add_argument("--base-token", required=True)
    ap.add_argument("--table-id", required=True)
    ap.add_argument("--mode", choices=["required", "full"], default="required")
    ap.add_argument("--batch-size", type=int, default=100)
    args = ap.parse_args()

    with open(args.input_json, "r", encoding="utf-8") as f:
        records = json.load(f)

    token = get_tenant_token(args.app_id, args.app_secret)
    ok, failed = push_records(args.base_token, args.table_id, token, records, args.mode, args.batch_size)
    print(f"done. inserted={ok}, failed={failed}")

if __name__ == "__main__":
    main()
