"""Replay a tournament log through the new bot.

For every decision `player` faced in hands whose hole cards were revealed
at showdown, print what the old bot did vs what the new bot would do.

    python tools/replay_log.py match_data_2.jsonl group-2 [--all]
"""

import json
import os
import sys

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from holdem_bot.client import Bot  # noqa: E402
from holdem_bot.strategy import Config  # noqa: E402


def main():
    path, me = sys.argv[1], sys.argv[2]
    show_all = "--all" in sys.argv
    states = [json.loads(line)["state"] for line in open(path)]

    # Split concatenated matches (hand_number goes backwards) and keep ones with `me`.
    matches, cur = [], []
    for s in states:
        if cur and s["hand_number"] < cur[-1]["hand_number"]:
            matches.append(cur)
            cur = []
        cur.append(s)
    matches.append(cur)

    for states in matches:
        if not any(p["id"] == me for p in states[0]["players"]):
            continue
        hole = {}
        for s in states:
            p = next(p for p in s["players"] if p["id"] == me)
            if p["hole_cards"] and p["hole_cards"][0]["rank"] != "?":
                hole[s["hand_number"]] = p["hole_cards"]

        bot = Bot(me, Config(seed=7))
        diffs = 0
        for i, s in enumerate(states):
            s = json.loads(json.dumps(s))
            p = next(p for p in s["players"] if p["id"] == me)
            if s["hand_number"] in hole:
                p["hole_cards"] = hole[s["hand_number"]]
            d = bot.on_state(s)
            if d is None or i + 1 >= len(states):
                continue
            la = states[i + 1].get("last_action") or {}
            if la.get("player") != me:
                continue
            old = la["type"] + (f" {la.get('target')}" if la["type"] == "raise" else "")
            new = d.action + (f" {d.amount}" if d.action == "raise" else "")
            if old.split()[0] != d.action:
                diffs += 1
            if show_all or old.split()[0] != d.action:
                cards = " ".join(c["label"] for c in hole[s["hand_number"]])
                board = " ".join(c["label"] for c in s["community_cards"]) or "-"
                me_bet = p["bet"]
                print(f"H{s['hand_number']:<3} {s['phase']:<7} [{cards:<7}] board={board:<16} "
                      f"to_call={s['current_bet'] - me_bet:<5} pot={s['pot']:<5} "
                      f"OLD={old:<11} NEW={new:<11} {d.note}")
        print(f"-- {diffs} decisions changed")


if __name__ == "__main__":
    main()
