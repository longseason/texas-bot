"""Leak report: where does the ORIGINAL bot lose chips?

Plays the original group-2 bot ("legacy") against the new bot and any
other agents.  At every decision the legacy bot makes, a shadow copy of the
new bot looks at the exact same payload and says what IT would do.  Each
disagreement is labelled with a leak category (see LEAKS.md) and charged
with the chips the legacy bot won or lost in that hand.

    python -m sim.leak_report                       # legacy vs new, heads-up
    python -m sim.leak_report --lineup legacy,new,shark,maniac --matches 20
    python -m sim.leak_report --examples 5          # print sample hands per leak

The legacy bot is the unchanged code from CSC4444GroupProject (sim/legacy/).
"""

import argparse
from collections import defaultdict

from holdem_bot.cards import to_str
from holdem_bot.client import Bot
from holdem_bot.state import parse_state
from holdem_bot.strategy import Config
from sim.agents import AGENTS
from sim.engine import Table

LEAKS = {
    "L1": "Calls a big bet/shove with a weak hand (equity vs random hands)",
    "L2": "Raises / re-raises a medium hand (raise war)",
    "L3": "Limps or calls preflop with junk",
    "L4": "Folds a hand the new bot continues with",
    "L5": "Passive with a strong hand (checks/calls instead of betting)",
    "L6": "Bets/raises where the new bot checks (thin or bluff bet)",
    "L7": "Doesn't open-raise preflop (limps/checks a playable hand)",
}


def classify(st, old, new):
    """Return a leak id for a disagreement, or None if they agree."""
    if old == new:
        return None
    pre = st.phase == "PREFLOP"
    big_bet = st.to_call >= 0.4 * max(st.pot - st.to_call, 1)
    if pre:
        if old in ("call", "check") and new == "raise":
            return "L7"
        if old in ("call", "raise") and new == "fold":
            return "L3"
        if old == "raise" and new in ("call", "check"):
            return "L2"
        if old == "fold":
            return "L4"
        return "L6"
    if old == "call" and new == "fold":
        return "L1" if big_bet or st.to_call >= 0.5 * st.me_stack else "L4b"
    if old == "raise" and new == "fold":
        return "L2" if st.to_call > 0 else "L6"
    if old == "raise" and new in ("call", "check"):
        return "L2" if st.to_call > 0 else "L6"
    if old in ("check", "call") and new == "raise":
        return "L5"
    if old == "fold":
        return "L4"
    return "L6"


LEAKS["L4b"] = "Calls a small bet with a hand the new bot folds (chasing)"


class ShadowedLegacy:
    """Legacy agent + a shadow new bot that records disagreements."""

    def __init__(self, pid, seed, log):
        self.pid = pid
        self.inner = AGENTS["legacy"](pid, seed=seed)
        self.shadow = Bot(pid, Config(preflop_sims=500, postflop_sims=900,
                                      time_limit=1.0, seed=seed))
        self.log = log
        self.hand = None
        self.hand_start = None
        self.pending = []          # (leak, description) in the current hand

    def _close_hand(self, chips_now):
        if self.hand is None:
            return
        delta = chips_now - self.hand_start
        for leak, desc in {l: d for l, d in self.pending}.items():
            self.log.append((leak, delta, desc))
        self.pending = []

    def on_state(self, raw):
        me = next(p for p in raw["players"] if p["id"] == self.pid)
        if raw["hand_number"] != self.hand and raw["phase"] == "PREFLOP":
            # stack + bet at the first preflop broadcast = chips before posting blinds
            self._close_hand(me["stack"] + me["bet"])
            self.hand = raw["hand_number"]
            self.hand_start = me["stack"] + me["bet"]
        shadow_d = self.shadow.on_state(raw)
        real = self.inner.on_state(raw)
        if real is not None and shadow_d is not None:
            st = parse_state(raw, self.pid)
            leak = classify(st, real.action, shadow_d.action)
            if leak:
                desc = (f"H{st.hand_number} {st.phase:<7} "
                        f"[{' '.join(to_str(c) for c in st.hole)}] "
                        f"board={' '.join(to_str(c) for c in st.board) or '-':<15} "
                        f"to_call={st.to_call:<5} pot={st.pot:<5} "
                        f"old={real.action}{' ' + str(real.amount) if real.action == 'raise' else ''} "
                        f"new={shadow_d.action}  ({shadow_d.note})")
                self.pending.append((leak, desc))
        return real

    def finish(self, final_stack):
        self._close_hand(final_stack)
        self.hand = None


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lineup", default="legacy,new")
    ap.add_argument("--matches", type=int, default=20)
    ap.add_argument("--hands", type=int, default=100)
    ap.add_argument("--seed", type=int, default=11)
    ap.add_argument("--examples", type=int, default=3)
    a = ap.parse_args()

    lineup = a.lineup.split(",")
    assert "legacy" in lineup, "lineup must include legacy"
    log = []
    totals = []
    for m in range(a.matches):
        rot = m % len(lineup)
        names = lineup[rot:] + lineup[:rot]
        agents, shadow = [], None
        for i, n in enumerate(names):
            seed = a.seed * 1000 + m * 31 + i
            if n == "legacy" and shadow is None:
                shadow = ShadowedLegacy("legacy", seed, log)
                agents.append(("legacy", shadow))
            else:
                pid = n if n not in dict(agents) else f"{n}#{i}"
                agents.append((pid, AGENTS[n](pid, seed=seed)))
        table = Table(agents, max_hands=a.hands, seed=a.seed * 7919 + m)
        result = table.play_match()
        shadow.finish(result["legacy"])
        totals.append(result["legacy"] - table.start)
        print(f"match {m + 1}/{a.matches}: legacy {result['legacy'] - table.start:+d}",
              flush=True)

    by = defaultdict(lambda: [0, 0, 0, []])      # count, chips, losing hands, examples
    for leak, delta, desc in log:
        b = by[leak]
        b[0] += 1
        b[1] += delta
        b[2] += delta < 0
        b[3].append((delta, desc))

    print(f"\nLegacy bot over {a.matches} matches (lineup {lineup}): "
          f"avg {sum(totals) / len(totals):+.0f} chips/match, "
          f"busted {sum(t == -table.start for t in totals)}x\n")
    print("Hands where the legacy bot made a decision the new bot would not.")
    print("'chips' = legacy's net result in those hands (a hand with two leaks counts in both).\n")
    print(f"{'leak':<5}{'hands':>6}{'chips':>9}{'per hand':>10}{'lost%':>7}  description")
    for leak in sorted(by, key=lambda k: by[k][1]):
        n, chips, lost, _ = by[leak]
        print(f"{leak:<5}{n:>6}{chips:>9}{chips / n:>10.0f}{100 * lost / n:>6.0f}%  {LEAKS[leak]}")

    if a.examples:
        for leak in sorted(by, key=lambda k: by[k][1]):
            if by[leak][1] >= 0:
                continue
            print(f"\n--- {leak}: {LEAKS[leak]}  (worst hands)")
            for delta, desc in sorted(by[leak][3])[:a.examples]:
                print(f"  {delta:+6d}  {desc}")


if __name__ == "__main__":
    main()
