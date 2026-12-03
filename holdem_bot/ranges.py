"""Hand ranges.

The single biggest leak of the old bot was computing equity against
*uniformly random* opponent hands.  A random hand almost never holds a set
or two pair, so a bare king-high or bottom pair showed 40-55 % "equity"
and the bot called pot-sized bets and all-in shoves with it (match 2:
hands 17, 50, 58, 61 cost ~6 000 chips and the match).

Here every opponent gets a *weighted range* that shrinks as they put money
in: a player who shoves the turn is weighted towards the top of the
distribution, not the middle.
"""

from itertools import combinations

from treys import Evaluator

from .cards import TREYS, rank, suit, RANK_CHR
from .preflop_table import EQUITY

_EV = Evaluator()

ALL_COMBOS = tuple(combinations(range(52), 2))       # 1326 (c1, c2), c1 < c2


# --------------------------------------------------------------------------
# Preflop strength
# --------------------------------------------------------------------------

def hand_class(c1, c2):
    r1, r2 = rank(c1), rank(c2)
    if r1 < r2:
        r1, r2 = r2, r1
    if r1 == r2:
        return RANK_CHR[r1] * 2
    return RANK_CHR[r1] + RANK_CHR[r2] + ("s" if suit(c1) == suit(c2) else "o")


def _class_score(name):
    e1, e3 = EQUITY[name]
    # Blend heads-up and 4-way equity; rescale e3 (~0.13..0.64) onto e1's scale.
    return 0.6 * e1 + 0.4 * (0.30 + e3 * 0.85)


def _build_percentiles():
    """class -> fraction of all 1326 combos that are *stronger or equal*.

    0.004 = top of the range (AA), 1.0 = worst hand (32o)."""
    n_combos = {}
    for name in EQUITY:
        n_combos[name] = 6 if len(name) == 2 else (4 if name[2] == "s" else 12)
    order = sorted(EQUITY, key=_class_score, reverse=True)
    out, acc = {}, 0
    for name in order:
        acc += n_combos[name]
        out[name] = acc / 1326.0
    return out


PREFLOP_PCT = _build_percentiles()


def preflop_pct(c1, c2):
    """Top-x fraction this hand belongs to (smaller is stronger)."""
    return PREFLOP_PCT[hand_class(c1, c2)]


# --------------------------------------------------------------------------
# Post-flop strength of every combo on a given board
# --------------------------------------------------------------------------

def _draw_bonus(c1, c2, board):
    """Rough credit for flush / straight draws (board of 3 or 4 cards)."""
    if len(board) >= 5:
        return 0.0
    cards = (c1, c2) + tuple(board)
    bonus = 0.0
    # Flush draw: 4 of a suit using at least one hole card.
    for s in range(4):
        n = sum(1 for c in cards if suit(c) == s)
        if n == 4 and (suit(c1) == s or suit(c2) == s):
            bonus = max(bonus, 0.30 if len(board) == 3 else 0.18)
    # Straight draw: 4 distinct ranks in a 5-wide window using a hole card.
    ranks = {rank(c) for c in cards}
    if 12 in ranks:
        ranks.add(-1)                               # wheel ace
    hole_r = {rank(c1), rank(c2)} | ({-1} if 12 in (rank(c1), rank(c2)) else set())
    for lo in range(-1, 9):
        window = set(range(lo, lo + 5))
        have = ranks & window
        if len(have) == 4 and have & hole_r:
            # open-ended if missing card is at an end, otherwise gutshot
            missing = (window - have).pop()
            oe = missing in (lo, lo + 4) and lo >= 0 and lo + 4 <= 12
            bonus = max(bonus, (0.24 if oe else 0.12) * (1.0 if len(board) == 3 else 0.6))
    return bonus


def board_strength_pct(board, dead):
    """For every live combo, its strength percentile on this board.

    Returns {combo: pct} with pct in (0, 1]; smaller = stronger.
    Made-hand rank comes from treys, plus a bonus for draws so that a
    flush draw is not treated like air when the opponent bets it.
    """
    dead = set(dead)
    tb = [TREYS[c] for c in board]
    scored = []
    for c1, c2 in ALL_COMBOS:
        if c1 in dead or c2 in dead:
            continue
        r = _EV.evaluate(tb, [TREYS[c1], TREYS[c2]])      # 1 (best) .. 7462
        made = 1.0 - (r - 1) / 7461.0                      # 1.0 best
        s = made + (_draw_bonus(c1, c2, board) * (1.0 - made))
        scored.append((s, (c1, c2)))
    scored.sort(reverse=True)
    n = len(scored)
    return {combo: (i + 1) / n for i, (_, combo) in enumerate(scored)}


# --------------------------------------------------------------------------
# Range weights
# --------------------------------------------------------------------------

def soft_keep(pct, top):
    """Weight for a hand at percentile `pct` in a range of the top `top`.

    Hands inside the range get weight 1, a smooth tail just outside it
    (we never know a range exactly), and a tiny floor so bluffs exist."""
    if top >= 1.0 or pct <= top:
        return 1.0
    over = (pct - top) / max(top, 0.02)
    w = 1.0 - over * 1.6
    return max(w, 0.03)


def build_range(dead, pre_top, post_top=1.0, post_pct=None):
    """Weighted list of opponent combos that do not collide with `dead`.

    pre_top:  fraction of starting hands this player plausibly holds
    post_top: fraction of *current-board* holdings consistent with the
              post-flop money they have put in
    """
    dead = set(dead)
    combos, weights = [], []
    for c1, c2 in ALL_COMBOS:
        if c1 in dead or c2 in dead:
            continue
        w = soft_keep(preflop_pct(c1, c2), pre_top)
        if post_pct is not None and post_top < 1.0:
            w *= soft_keep(post_pct[(c1, c2)], post_top)
        if w > 0.0:
            combos.append((c1, c2))
            weights.append(w)
    return combos, weights
