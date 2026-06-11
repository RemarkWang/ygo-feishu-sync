#!/usr/bin/env python3
"""
Batch export YGO replay data with deck auto-detection and turn order.

Input:  .yrp files under replay dir
Output: JSON and CSV records for Feishu Bitable import
"""

import argparse
import csv
import datetime as dt
import hashlib
import importlib.util
import json
import os
import re
from pathlib import Path
from typing import Dict, List, Tuple

DEFAULT_REPLAY_DIR = os.path.expanduser("~/Library/Application Support/MyCardLibrary/ygopro/replay")
DEFAULT_OUT_JSON = "matches_export.json"
DEFAULT_OUT_CSV = "matches_export.csv"

HOME = str(Path.home())
PARSER_PATH = os.path.join(HOME, "yrp_parser.py")
LOG_PATH = os.path.join(HOME, "yrp_replay_log.py")
ENGINE_PATH = os.path.join(HOME, "yrp_engine.py")

# Archetype detection rules. First match with highest score wins.
ARCHETYPE_RULES: Dict[str, List[str]] = {
    "巳剑": ["巳剑", "天丛云之巳剑", "天羽羽斩之巳剑", "巳剑降临", "巳剑之神镜", "巳剑大祓"],
    "蛇眼": ["蛇眼", "罪宝", "黑魔女", "篝火"],
    "白银城": ["白银城", "拉比林斯", "家具", "欢迎来到白银城"],
    "珠泪": ["珠泪", "壹世坏", "提亚拉", "人鱼", "雷诺哈特"],
    "烙印": ["烙印", "阿不思", "神炎龙", "赫焉", "融合派兵"],
    "斩机": ["斩机", "圆武", "超阶乘", "直径", "拉普拉斯"],
    "御巫": ["御巫", "神巫", "珠之御巫", "火丛舞"],
    "R-ACE": ["R-ACE", "救援王牌", "空气升华", "火焰攻击"],
    "超重武者": ["超重武者", "装留", "大阴阳师", "岩融"],
    "神碑": ["神碑", "泉", "黄金滴", "破坏"],
    "未界域暗界": ["未界域", "暗黑界", "格拉法", "雪莉"],
    "60草": ["邻家割草", "左腕的代偿", "针虫", "名推理"],
    "闪刀": ["闪刀", "零衣", "燎里", "交闪", "起动"],
    "英雄": ["元素英雄", "命运英雄", "假面变化", "融合命运"],
    "龙辉巧": ["龙辉巧", "流星辉巧群", "宣告者", "朱光"],
    "电子界": ["码语者", "电子界", "微码", "火灵天星"],
    "相剑": ["相剑", "莫邪", "赤霄", "太阿"],
    "铁兽": ["铁兽", "纳贝尔", "弗拉克达尔", "凶鸟之施莱格"],
    "黄金国": ["黄金国", "黄金卿", "红血染", "白宿命"],
    "恐龙": ["究极传导恐兽", "魂喰", "婴儿龙", "失落世界"],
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


def detect_deck_name(cards: List[Tuple[int, str]]) -> str:
    names = [cname for _, cname in cards]
    if not names:
        return "未识别"

    score: Dict[str, int] = {}
    joined = "\n".join(names)
    joined_low = normalize_text(joined)

    for archetype, kws in ARCHETYPE_RULES.items():
        s = 0
        for kw in kws:
            if normalize_text(kw) in joined_low:
                s += 1
        if s:
            score[archetype] = s

    if not score:
        return "未识别"

    return sorted(score.items(), key=lambda x: (-x[1], x[0]))[0][0]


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
    parser_mod = load_module(PARSER_PATH, "yrp_parser_mod")
    log_mod = load_module(LOG_PATH, "yrp_replay_log_mod")
    engine_mod = load_module(ENGINE_PATH, "yrp_engine_mod")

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
    for fp in files:
        try:
            info = parser_mod.parse_yrp(str(fp), card_db)
            log_text = log_mod.get_replay_log(str(fp))
            winner, win_reason, lp0, lp1 = parse_winner_and_lp(log_text)
            if not winner and hasattr(engine_mod, "get_winner"):
                win_obj = engine_mod.get_winner(str(fp))
                reason_map = {0: "效果/认负/投降", 1: "效果胜利", 2: "LP耗尽/卡组耗尽"}
                if win_obj.get("draw"):
                    winner = "平局"
                    win_reason = reason_map.get(win_obj.get("reason"), str(win_obj.get("reason")))
                elif win_obj.get("winner") in (0, 1):
                    widx = int(win_obj["winner"])
                    winner = p0["name"] if widx == 0 else p1["name"]
                    win_reason = reason_map.get(win_obj.get("reason"), str(win_obj.get("reason")))

            # start_player stores second player index in this replay format.
            first_idx = 1 - int(info["start_player"])
            second_idx = 1 - first_idx

            p0 = info["player0"]
            p1 = info["player1"]

            p0_deck_name = detect_deck_name(p0["main_deck"] + p0["extra_deck"])
            p1_deck_name = detect_deck_name(p1["main_deck"] + p1["extra_deck"])

            start_time = int(info["start_time"])
            played_at = dt.datetime.fromtimestamp(start_time).strftime("%Y-%m-%d %H:%M:%S")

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
                "player0_deck_name": p0_deck_name,
                "player1_deck_name": p1_deck_name,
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
    ap = argparse.ArgumentParser(description="Export YGO replay data for Feishu Bitable")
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
