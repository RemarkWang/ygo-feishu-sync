#!/usr/bin/env python3
# -*- coding: utf-8 -*-

import argparse
import csv
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Tuple

DEFAULT_REPLAY_DIR = os.path.expanduser("~/Library/Application Support/MyCardLibrary/ygopro/replay")
DEFAULT_OUT_JSON = "matches_export.json"
DEFAULT_OUT_CSV = "matches_export.csv"

HOME = str(Path.home())
PARSER_PATH = os.path.join(HOME, "yrp_parser.py")
LOG_PATH = os.path.join(HOME, "yrp_replay_log.py")
ENGINE_PATH = os.path.join(HOME, "yrp_engine.py")

STOP_WORDS = {
    "之", "的", "与", "及", "卡", "效果", "怪兽", "魔法", "陷阱", "同调", "超量", "连接", "融合", "仪式"
}

# 字段归一化：把容易碎裂/同义的候选字段合并到标准名
CANONICAL_MAP = {
    "妖精传": "妖精传姬",
    "妖精传姬": "妖精传姬",
    "术师": "魔术师",
    "魔术师": "魔术师",
}

def load_module(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load module: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod

def normalize_text(s: str) -> str:
    return (s or "").strip().lower()


def _cn_only(s: str) -> str:
    return "".join(re.findall(r"[\u4e00-\u9fff]", s or ""))


def _gen_candidates(card_name: str):
    s = _cn_only(card_name)
    out = set()
    for n in range(2, 7):
        end = len(s) - n + 1
        if end <= 0:
            continue
        for i in range(end):
            seg = s[i : i + n]
            if seg in STOP_WORDS:
                continue
            if any(w in seg for w in STOP_WORDS):
                continue
            out.add(seg)
    return out


def _canonicalize_field(field: str) -> str:
    # 精确映射优先
    if field in CANONICAL_MAP:
        return CANONICAL_MAP[field]
    # 包含关系映射：例如 "妖精传XXX" -> "妖精传姬"
    for k, v in CANONICAL_MAP.items():
        if k and k in field:
            return v
    return field


def detect_deck_name(cards: List[Tuple[int, str]], min_unique_cards: int = 5, top_k: int = 2) -> str:
    """
    自动字段挖掘：
    - 使用主卡组+额外卡组
    - 字段命中 >= min_unique_cards 种不同卡名则视为有效
    - 返回命中最高的前 top_k 个字段，使用 A/B 连接
    """
    if not cards:
        return "未识别"

    field_to_cardset = defaultdict(set)
    for _, card_name in cards:
        for field in _gen_candidates(card_name):
            canon = _canonicalize_field(field)
            field_to_cardset[canon].add(card_name)

    hits = []
    for field, cardset in field_to_cardset.items():
        cnt = len(cardset)
        if cnt >= min_unique_cards:
            hits.append((field, cnt))

    if not hits:
        return "未识别"

    # 包含去重：若短字段被长字段包含，且短字段命中集合被长字段覆盖，则仅保留长字段
    candidates = [(field, field_to_cardset[field]) for field, _ in hits]
    kept = []
    for field_a, set_a in sorted(candidates, key=lambda x: (-len(x[0]), x[0])):
        shadowed = False
        for field_b, set_b in kept:
            if field_a in field_b and set_a.issubset(set_b):
                shadowed = True
                break
        if not shadowed:
            kept.append((field_a, set_a))

    reduced_hits = [(f, len(s)) for f, s in kept]
    reduced_hits.sort(key=lambda x: (-x[1], -len(x[0]), x[0]))
    return "/".join([h[0] for h in reduced_hits[:top_k]])

def detect_first_from_log(log_text: str):
    m = re.search(r"【第\s*1\s*回合】.*?（玩家([01])）", log_text)
    if not m:
        return None
    return int(m.group(1))

def parse_winner_and_lp(log_text: str):
    winner = ""
    win_reason = ""
    final_lp_p0 = ""
    final_lp_p1 = ""

    m_w = re.search(r"★ 对局结果：(.+?) 胜利", log_text)
    m_d = re.search(r"★ 对局结果：平局（(.+?)）", log_text)
    m_r = re.search(r"★ 胜利方式：(.+)", log_text)
    m_lp = re.search(r"最终LP：(.+?)\s+(\S+)\s+/\s+(.+?)\s+(\S+)", log_text)

    if m_w:
        winner = m_w.group(1).strip()
    elif m_d:
        winner = "平局"
        win_reason = m_d.group(1).strip()

    if m_r:
        win_reason = m_r.group(1).strip()

    if m_lp:
        final_lp_p0 = m_lp.group(2).strip()
        final_lp_p1 = m_lp.group(4).strip()

    return winner, win_reason, final_lp_p0, final_lp_p1

def match_id_for(path: str) -> str:
    p = Path(path)
    key = f"{p.name}|{p.stat().st_size}|{int(p.stat().st_mtime)}"
    return hashlib.sha1(key.encode("utf-8")).hexdigest()[:16]

def to_hand_text(hand_cards: List[Tuple[int, str]]) -> str:
    return " | ".join([name for _, name in hand_cards])

def to_id_list_text(cards: List[Tuple[int, str]]) -> str:
    return "|".join([str(cid) for cid, _ in cards])

def to_name_list_text(cards: List[Tuple[int, str]]) -> str:
    return "|".join([name for _, name in cards])

def export_records(replay_dir: str, limit: int = 0, replay_file: str = ""):
    parser_mod = load_module(PARSER_PATH, "yrp_parser_mod_v2")
    log_mod = load_module(LOG_PATH, "yrp_replay_log_mod_v2")
    engine_mod = load_module(ENGINE_PATH, "yrp_engine_mod_v2")

    card_db = parser_mod.load_card_db(parser_mod.CARDS_DB_PATH)

    if replay_file:
        fp = Path(replay_file)
        if not fp.exists():
            raise FileNotFoundError(f"Replay file not found: {replay_file}")
        files = [fp]
    else:
        files = sorted(Path(replay_dir).glob("*.yrp"))
        if limit > 0:
            files = files[:limit]

    records = []
    reason_map = {0: "效果/认负/投降", 1: "效果胜利", 2: "LP耗尽/卡组耗尽"}

    for fp in files:
        try:
            info = parser_mod.parse_yrp(str(fp), card_db)
            log_text = log_mod.get_replay_log(str(fp))
            p0 = info["player0"]
            p1 = info["player1"]

            first_idx = detect_first_from_log(log_text)
            if first_idx is None:
                first_idx = 1 - int(info["start_player"])
            second_idx = 1 - first_idx

            winner, win_reason, lp0, lp1 = parse_winner_and_lp(log_text)
            if not winner and hasattr(engine_mod, "get_winner"):
                win_obj = engine_mod.get_winner(str(fp))
                if win_obj.get("draw"):
                    winner = "平局"
                    win_reason = reason_map.get(win_obj.get("reason"), str(win_obj.get("reason")))
                elif win_obj.get("winner") in (0, 1):
                    widx = int(win_obj["winner"])
                    winner = p0["name"] if widx == 0 else p1["name"]
                    win_reason = reason_map.get(win_obj.get("reason"), str(win_obj.get("reason")))

            played_at = dt.datetime.fromtimestamp(int(info["start_time"])).strftime("%Y-%m-%d %H:%M:%S")

            record = {
                "match_id": match_id_for(str(fp)),
                "replay_file": fp.name,
                "replay_path": str(fp),
                "played_at": played_at,
                "player0_name": p0["name"],
                "player1_name": p1["name"],
                "player0_is_first": first_idx == 0,
                "player1_is_first": first_idx == 1,
                "first_player_name": p0["name"] if first_idx == 0 else p1["name"],
                "second_player_name": p0["name"] if second_idx == 0 else p1["name"],
                "player0_deck_name": detect_deck_name(p0["main_deck"] + p0["extra_deck"], min_unique_cards=5, top_k=2),
                "player1_deck_name": detect_deck_name(p1["main_deck"] + p1["extra_deck"], min_unique_cards=5, top_k=2),
                "player0_opening_hand": to_hand_text(p0["hand"]),
                "player1_opening_hand": to_hand_text(p1["hand"]),
                "player0_main_count": len(p0["main_deck"]),
                "player0_extra_count": len(p0["extra_deck"]),
                "player1_main_count": len(p1["main_deck"]),
                "player1_extra_count": len(p1["extra_deck"]),
                "player0_main_ids": to_id_list_text(p0["main_deck"]),
                "player1_main_ids": to_id_list_text(p1["main_deck"]),
                "player0_extra_ids": to_id_list_text(p0["extra_deck"]),
                "player1_extra_ids": to_id_list_text(p1["extra_deck"]),
                "player0_main_cards": to_name_list_text(p0["main_deck"]),
                "player1_main_cards": to_name_list_text(p1["main_deck"]),
                "player0_extra_cards": to_name_list_text(p0["extra_deck"]),
                "player1_extra_cards": to_name_list_text(p1["extra_deck"]),
                "winner": winner,
                "win_reason": win_reason,
                "final_lp_p0": lp0,
                "final_lp_p1": lp1,
                "raw_log": log_text,
            }
            records.append(record)
        except Exception as e:
            records.append({
                "match_id": match_id_for(str(fp)),
                "replay_file": fp.name,
                "replay_path": str(fp),
                "error": str(e),
            })

    return records

def write_json(records, out_json):
    with open(out_json, "w", encoding="utf-8") as f:
        json.dump(records, f, ensure_ascii=False, indent=2)

def write_csv(records, out_csv):
    if not records:
        return
    all_keys = set()
    for r in records:
        all_keys.update(r.keys())
    keys = sorted(all_keys)
    with open(out_csv, "w", encoding="utf-8-sig", newline="") as f:
        w = csv.DictWriter(f, fieldnames=keys)
        w.writeheader()
        for r in records:
            w.writerow(r)

def main():
    ap = argparse.ArgumentParser(description="Export YGO replay data for Feishu Bitable (v2)")
    ap.add_argument("--replay-dir", default=DEFAULT_REPLAY_DIR)
    ap.add_argument("--file", default="", help="single .yrp file path")
    ap.add_argument("--out-json", default=DEFAULT_OUT_JSON)
    ap.add_argument("--out-csv", default=DEFAULT_OUT_CSV)
    ap.add_argument("--limit", type=int, default=0)
    args = ap.parse_args()

    records = export_records(args.replay_dir, args.limit, args.file)
    write_json(records, args.out_json)
    write_csv(records, args.out_csv)
    ok = sum(1 for r in records if "error" not in r)
    ng = len(records) - ok
    print(f"Done. total={len(records)} ok={ok} error={ng}")
    print(f"JSON: {os.path.abspath(args.out_json)}")
    print(f"CSV : {os.path.abspath(args.out_csv)}")

if __name__ == "__main__":
    main()
