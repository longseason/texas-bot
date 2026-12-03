"""Monte Carlo equity against weighted opponent ranges (time-bounded)."""

import random
import time
from itertools import accumulate

from treys import Evaluator

from .cards import FULL_DECK, TREYS

_EV = Evaluator()


def equity_vs_ranges(hole, board, ranges, n_sims=2500, time_limit=1.5, rng=random):
    """
    hole:   [c1, c2]
    board:  0, 3, 4 or 5 ints
    ranges: one (combos, weights) pair per live opponent; combos must already
            exclude our hole cards and the board.
    Returns (equity, sims_run).  equity = P(win) + share of ties.
    Stops early when `time_limit` seconds have elapsed (never exceeds the
    server's action clock, unlike the old loop which only *checked* the
    budget after all simulations had finished).
    """
    if not ranges:
        return 1.0, 0

    known = set(hole) | set(board)
    deck = [c for c in FULL_DECK if c not in known]
    need = 5 - len(board)
    th = [TREYS[hole[0]], TREYS[hole[1]]]
    tb = [TREYS[c] for c in board]

    prepared = []
    for combos, weights in ranges:
        if not combos:                      # degenerate: fall back to random
            prepared.append(None)
        else:
            prepared.append((combos, list(accumulate(weights))))

    evaluate = _EV.evaluate
    choices = rng.choices
    sample = rng.sample
    deadline = time.monotonic() + time_limit

    score = 0.0
    done = 0
    for i in range(n_sims):
        if (i & 127) == 0 and i and time.monotonic() > deadline:
            break
        used = set()
        opp_hands = []
        ok = True
        for prep in prepared:
            for _ in range(25):
                if prep is None:
                    a, b = sample(deck, 2)
                else:
                    a, b = choices(prep[0], cum_weights=prep[1], k=1)[0]
                if a not in used and b not in used:
                    break
            else:
                ok = False
                break
            used.add(a)
            used.add(b)
            opp_hands.append((a, b))
        if not ok:
            continue

        if need:
            draw = sample(deck, need + len(used))
            run = [c for c in draw if c not in used][:need]
            full = tb + [TREYS[c] for c in run]
        else:
            full = tb

        mine = evaluate(full, th)
        best_opp = 10 ** 9
        n_tied = 0
        for a, b in opp_hands:
            s = evaluate(full, [TREYS[a], TREYS[b]])
            if s < best_opp:
                best_opp, n_tied = s, 1
            elif s == best_opp:
                n_tied += 1
        if mine < best_opp:
            score += 1.0
        elif mine == best_opp:
            score += 1.0 / (n_tied + 1)
        done += 1

    if done == 0:
        return 0.5, 0
    return score / done, done
