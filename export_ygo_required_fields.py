#!/usr/bin/env python3
"""Export only required fields for Feishu Bitable."""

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

HOME = str(Path.home())
PARSER_PATH = os.path.join(HOME, "yrp_parser.py")
LOG_PATH = os.path.join(HOME, "yrp_replay_log.py")
ENGINE_PATH = os.path.join(HOME, "yrp_engine.py")
DEFAULT_REPLAY_DIR = os.path.expanduser("~/Library/Application Support/MyCardLibrary/ygopro/replay")

ARCHETYPE_RULES: Dict[str, List[str]] = {
    "巳剑": ["巳剑", "天丛云之巳剑", "天羽羽斩之巳剑", "巳剑降临", "巳剑之神镜", "巳剑大祓"],
    "蛇眼": ["蛇眼", "罪宝", "黑魔女", "篝火"],
    "白银城": ["白银城", "拉比林斯", "欢迎来到白银城"],
    "珠泪": ["珠泪", "壹世坏", "提亚拉"],
    "烙印": ["烙印", "阿不思", "赫焉"],
    "斩机": ["斩机", "超阶乘", "圆武"],
    "闪刀": ["闪刀", "零衣"],
    "英雄": ["元素英雄", "命运英雄", "假面变化"],
}


def load_module(path: str, name: str):
    spec = importlib.util.spec_from_file_location(name, path)
    if spec is None or spec.loader is None:
        raise RuntimeError(f"Cannot load module: {path}")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def detect_deck_name(cards: List[Tuple[int, str]]) -> str:
    names = "\n".join([n for _, n in cards]).lower()
    best_name = "未识别"
    best_score = 0
    for archetype, kws in ARCHETYPE_RULES.items():
        score = sum(1 for kw in kws if kw.lower() in names)
        if score > best_score:
            best_name = archetype
            best_score = score
    return best_name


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


def hand_text(hand_cards: List[Tuple[int, str]]) -> str:
    return " | ".join([name for _, name in hand_cards])


def export_required(replay_dir: str, replay_file: str = "", limit: int = 0):
    parser_mod = load_module(PARSER_PATH, "yrp_parser_mod_req")
    log_mod = load_module(LOG_PATH, "yrp_replay_log_mod_req")
    engine_mod = load_module(ENGINE_PATH, "yrp_engine_mod_req")

    card_db = parser_mod.load_card_db(parser_mod.CARDS_DB_PATH)

    if replay_file:
        files = [Path(replay_file)]
    else:
        files = sorted(Path(replay_dir).glob("*.yrp"))
        if limit > 0:
            files = files[:limit]

    out = []
    reason_map = {0: "效果/认负/投降", 1: "效果胜利", 2: "LP耗尽/卡组耗尽"}

    for fp in files:
        info = parser_mod.parse_yrp(str(fp), card_db)
        log_text = log_mod.get_replay_log(str(fp))
        p0 = info["player0"]
        p1 = info["player1"]

        first_idx = 1 - int(info["start_player"])
        second_idx = 1 - first_idx

        winner, win_reason, lp0, lp1 = parse_winner_and_lp(log_text)
        if not winner and hasattr(engine_mod, "get_winner"):
            win_obj = engine_mod.get_winner(str(fp))
            if win_obj.get("draw"):
                winner = "平局"
                win_reason = reason_map.get(win_obj.get("reason"), str(win_obj.get("reason")))
            elif win_obj.get("winner") in (0, 1):
                winner = p0["name"] if int(win_obj["winner"]) == 0 else p1["name"]
                win_reason = reason_map.get(win_obj.get("reason"), str(win_obj.get("reason")))

        played_at = dt.datetime.fromtimestamp(int(info["start_time"])).strftime("%Y-%m-%d %H:%M:%S")

        out.append({
            "match_id": match_id_for(str(fp)),
            "replay_file": fp.name,
            "played_at": played_at,
            "player0_name": p0["name"],
            "player1_name": p1["name"],
            "first_player_name": p0["name"] if first_idx == 0 else p1["name"],
            "second_player_name": p0["name"] if second_idx == 0 else p1["name"],
            "player0_deck_name": detect_deck_name(p0["main_deck"] + p0["extra_deck"]),
            "player1_deck_name": detect_deck_name(p1["main_deck"] + p1["extra_deck"]),
            "player0_opening_hand": hand_text(p0["hand"]),
            "player1_opening_hand": hand_text(p1["hand"]),
            "winner": winner,
            "win_reason": win_reason,
            "final_lp_p0": lp0,
            "final_lp_p1": lp1,
        })

    return out


def write_json(path: str, rows: List[dict]):
    with open(path, "w", encoding="utf-8") as f:
        json.dump(rows, f, ensure_ascii=False, indent=2)


def write_csv(path: str, rows: List[dict]):
    if not rows:
        return
    keys = [
        "match_id", "replay_file", "played_at", "player0_name", "player1_name",
        "first_player_name", "second_player_name", "player0_deck_name", "player1_deck_name",
        "player0_opening_hand", "player1_opening_hand", "winner", "win_reason",
        "final_lp_p0", "final_lp_p1"
    ]
    with open(path, "w", encoding="utf-8-sig", newline="") as f:
        writer = csv.DictWriter(f, fieldnames=keys)
        writer.writeheader()
        writer.writerows(rows)


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--replay-dir", default=DEFAULT_REPLAY_DIR)
    ap.add_argument("--file", default="")
    ap.add_argument("--limit", type=int, default=0)
    ap.add_argument("--out-json", default="数据集/精简字段_全部.json")
    ap.add_argument("--out-csv", default="数据集/精简字段_全部.csv")
    args = ap.parse_args()

    rows = export_required(args.replay_dir, args.file, args.limit)
    os.makedirs(os.path.dirname(args.out_json) or ".", exist_ok=True)
    write_json(args.out_json, rows)
    write_csv(args.out_csv, rows)
    print(f"Done. total={len(rows)}")
    print(f"JSON: {os.path.abspath(args.out_json)}")
    print(f"CSV : {os.path.abspath(args.out_csv)}")


if __name__ == "__main__":
    main()
