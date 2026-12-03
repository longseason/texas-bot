"""Run offline matches and report average results per agent.

    python -m sim.run_match --lineup new,legacy,shark,maniac,calling_station,nit --matches 20

Seats are rotated between matches so nobody keeps a positional edge.
"""

import argparse
import statistics
import time
from collections import defaultdict

from sim.agents import AGENTS
from sim.engine import Table


def run(lineup, matches, hands, seed, verbose=False):
    profit = defaultdict(list)
    busts = defaultdict(int)
    wins = defaultdict(int)
    illegal = defaultdict(int)
    t0 = time.time()
    for m in range(matches):
        rot = m % len(lineup)
        names = lineup[rot:] + lineup[:rot]
        # unique ids even when the same agent type appears twice
        ids, seen = [], defaultdict(int)
        for n in names:
            seen[n] += 1
            ids.append(n if seen[n] == 1 else f"{n}#{seen[n]}")
        agents = [(pid, AGENTS[n](pid, seed=seed * 1000 + m * 31 + i))
                  for i, (pid, n) in enumerate(zip(ids, names))]
        table = Table(agents, max_hands=hands, seed=seed * 7919 + m)
        result = table.play_match()
        best = max(result.values())
        for s in table.seats:
            key = s.id.split("#")[0]
            profit[key].append(result[s.id] - table.start)
            busts[key] += result[s.id] == 0
            wins[key] += result[s.id] == best
            illegal[key] += s.illegal
        if verbose:
            print(f"match {m + 1}/{matches}: " +
                  ", ".join(f"{k}={v}" for k, v in sorted(result.items(), key=lambda x: -x[1])),
                  flush=True)
    print(f"\n{matches} matches x {hands} hands, lineup={lineup} ({time.time() - t0:.0f}s)")
    print(f"{'agent':<16}{'avg profit':>11}{'stdev':>8}{'busted':>8}{'won':>6}{'illegal':>9}")
    for k in sorted(profit, key=lambda k: -statistics.mean(profit[k])):
        v = profit[k]
        sd = statistics.stdev(v) if len(v) > 1 else 0
        print(f"{k:<16}{statistics.mean(v):>11.0f}{sd:>8.0f}{busts[k]:>8}{wins[k]:>6}{illegal[k]:>9}")
    return profit


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--lineup", default="new,legacy,shark,maniac,calling_station,nit")
    ap.add_argument("--matches", type=int, default=12)
    ap.add_argument("--hands", type=int, default=100)
    ap.add_argument("--seed", type=int, default=1)
    ap.add_argument("-v", "--verbose", action="store_true")
    a = ap.parse_args()
    run(a.lineup.split(","), a.matches, a.hands, a.seed, a.verbose)


if __name__ == "__main__":
    main()
