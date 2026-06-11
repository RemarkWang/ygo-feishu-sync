#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import json
import time
import urllib.parse
import urllib.request
from typing import Dict, List, Any, Set

TOKEN_URL = "https://open.feishu.cn/open-apis/auth/v3/tenant_access_token/internal"
BATCH_CREATE_URL = "https://open.feishu.cn/open-apis/bitable/v1/apps/{base_token}/tables/{table_id}/records/batch_create"
LIST_RECORDS_URL = "https://open.feishu.cn/open-apis/bitable/v1/apps/{base_token}/tables/{table_id}/records"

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
    "match_id", "replay_file", "played_at", "player0_name", "player1_name",
    "first_player_name", "second_player_name", "player0_deck_name", "player1_deck_name",
    "player0_opening_hand", "player1_opening_hand", "winner", "win_reason",
    "final_lp_p0", "final_lp_p1",
]

# 数值字段：按你当前飞书列类型，只有“数量”列为数字；LP列保持文本
NUMERIC_KEYS = {
    "player0_main_count",
    "player0_extra_count",
    "player1_main_count",
    "player1_extra_count",
}
MATCH_ID_COL = "对局ID"


def http_post(url: str, payload: dict, headers: dict = None, timeout: int = 120) -> dict:
    data = json.dumps(payload).encode("utf-8")
    req = urllib.request.Request(url, data=data, method="POST")
    req.add_header("Content-Type", "application/json; charset=utf-8")
    if headers:
        for k, v in headers.items():
            req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def http_get(url: str, headers: dict = None, timeout: int = 120) -> dict:
    req = urllib.request.Request(url, method="GET")
    if headers:
        for k, v in headers.items():
            req.add_header(k, v)
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read().decode("utf-8"))


def get_tenant_token(app_id: str, app_secret: str) -> str:
    payload = {"app_id": app_id, "app_secret": app_secret}
    data = http_post(TOKEN_URL, payload)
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
    if mode == "required":
        keys = REQUIRED_KEYS
    else:
        keys = [k for k in record.keys() if k in CN_FIELD_MAP]

    fields: Dict[str, Any] = {}
    for k in keys:
        cn_name = CN_FIELD_MAP.get(k, k)
        fields[cn_name] = normalize_value(k, record.get(k, ""))
    return fields


def chunks(lst: List[Any], n: int):
    for i in range(0, len(lst), n):
        yield lst[i:i + n]


def list_existing_match_ids(base_token: str, table_id: str, token: str) -> Set[str]:
    headers = {"Authorization": f"Bearer {token}"}
    page_token = ""
    existing = set()

    while True:
        params = {
            "page_size": 500,
            "field_names": json.dumps([MATCH_ID_COL], ensure_ascii=False),
        }
        if page_token:
            params["page_token"] = page_token
        url = LIST_RECORDS_URL.format(base_token=base_token, table_id=table_id) + "?" + urllib.parse.urlencode(params)

        resp = http_get(url, headers=headers)
        if resp.get("code") != 0:
            raise RuntimeError(f"读取飞书已有记录失败: {resp}")

        data = resp.get("data", {})
        items = data.get("items", [])
        for item in items:
            fields = item.get("fields", {})
            mid = fields.get(MATCH_ID_COL, "")
            if mid is None:
                continue
            mid = str(mid).strip()
            if mid:
                existing.add(mid)

        if not data.get("has_more"):
            break
        page_token = data.get("page_token", "")
        if not page_token:
            break

    return existing


def dedup_input_records(records: List[dict]) -> List[dict]:
    """输入JSON内先去重，保留后出现的记录。"""
    by_id: Dict[str, dict] = {}
    fallback = []
    for r in records:
        if "error" in r:
            continue
        mid = str(r.get("match_id", "")).strip()
        if mid:
            by_id[mid] = r
        else:
            fallback.append(r)
    return list(by_id.values()) + fallback


def push_records(base_token: str, table_id: str, token: str, records: List[dict], mode: str, batch_size: int = 100):
    url = BATCH_CREATE_URL.format(base_token=base_token, table_id=table_id)
    headers = {"Authorization": f"Bearer {token}"}

    existing_ids = list_existing_match_ids(base_token, table_id, token)
    print(f"existing match_id in feishu: {len(existing_ids)}")

    input_rows = dedup_input_records(records)
    print(f"input rows after local dedup: {len(input_rows)}")

    to_insert = []
    skipped = 0
    for r in input_rows:
        mid = str(r.get("match_id", "")).strip()
        if mid and mid in existing_ids:
            skipped += 1
            continue
        to_insert.append(r)

    print(f"rows to insert: {len(to_insert)}; skipped existing: {skipped}")

    ok = 0
    failed = 0

    for part in chunks(to_insert, batch_size):
        req_records = [{"fields": map_record_fields(r, mode)} for r in part]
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

    return ok, failed, skipped


def main():
    ap = argparse.ArgumentParser(description="推送 YGO 对局数据到飞书多维表格（中文字段映射 + 去重）")
    ap.add_argument("--input-json", required=True, help="导出 JSON 路径")
    ap.add_argument("--app-id", required=True)
    ap.add_argument("--app-secret", required=True)
    ap.add_argument("--base-token", required=True)
    ap.add_argument("--table-id", required=True)
    ap.add_argument("--mode", choices=["required", "full"], default="required", help="required=15字段, full=全量映射字段")
    ap.add_argument("--batch-size", type=int, default=100)
    args = ap.parse_args()

    with open(args.input_json, "r", encoding="utf-8") as f:
        records = json.load(f)

    token = get_tenant_token(args.app_id, args.app_secret)
    ok, failed, skipped = push_records(
        args.base_token,
        args.table_id,
        token,
        records,
        args.mode,
        args.batch_size
    )
    print(f"done. inserted={ok}, failed={failed}, skipped_existing={skipped}")


if __name__ == "__main__":
    main()
