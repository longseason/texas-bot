"""Decision making.

Brain.decide(state, tracker) -> Decision(action, amount, note)

action in {"fold", "check", "call", "raise"}; for "raise" `amount` is the
TOTAL street bet we want to have in front of us (server semantics).
"""

import random
from dataclasses import dataclass

from .equity import equity_vs_ranges
from .ranges import board_strength_pct, build_range, preflop_pct, hand_class
from .tracker import OppHand


@dataclass
class Decision:
    action: str
    amount: int = 0
    equity: float | None = None
    note: str = ""


@dataclass
class Config:
    preflop_sims: int = 1200
    postflop_sims: int = 2500
    time_limit: float = 2.0          # seconds of Monte Carlo per decision (server clock is 15 s)
    cbet_freq: float = 0.55
    seed: int | None = None


# ---------------------------------------------------------------------------
# Opponent range estimation
# ---------------------------------------------------------------------------

def _clamp(x, lo, hi):
    return max(lo, min(hi, x))


def opponent_tops(st, tracker, pid):
    """(pre_top, post_top): fraction of hands this opponent plausibly holds."""
    oh = tracker.hand.get(pid) or OppHand()
    prof = tracker.profiles.get(pid)

    # ----- preflop
    if oh.pre_raises >= 2:
        pre = 0.045
    elif oh.pre_raised_over:
        pre = 0.09
    elif oh.pre_raises == 1:
        pre = 0.22
    elif oh.pre_called:
        pre = 0.34
    elif oh.pre_limped:
        pre = 0.55
    else:
        pre = 1.0                      # blinds that checked / not acted yet
    if oh.streets["PREFLOP"].all_in:
        pre = min(pre, 0.16)

    if prof is not None:
        pfr, vpip = prof.pfr_rate(), prof.vpip_rate()
        if oh.pre_raises and pfr is not None:
            pre = _clamp(pre * pfr / 0.18, pre * 0.6, min(1.0, pre * 3.0))
        elif (oh.pre_called or oh.pre_limped) and vpip is not None:
            pre = _clamp(pre * vpip / 0.35, pre * 0.6, 1.0)

    # ----- post-flop: every bet/raise narrows the range
    post = 1.0
    for s in ("FLOP", "TURN", "RIVER"):
        if s == st.phase or s in _streets_before(st.phase):
            sa = oh.streets[s]
            if sa.raises:
                r = sa.max_ratio
                f = 0.62 if r < 0.45 else 0.48 if r < 0.8 else 0.38 if r < 1.2 else 0.28
                if tracker.street_raises.get(s, 0) >= 2:   # raised over someone
                    f *= 0.7
                if sa.all_in:
                    f = min(f, 0.25)
                post *= f
            elif sa.called:
                post *= 0.72

    if prof is not None and post < 1.0:
        ag = prof.aggression()
        if ag is not None:
            post = min(1.0, post * _clamp(ag / 0.30, 0.7, 2.2))
    return _clamp(pre, 0.03, 1.0), _clamp(post, 0.03, 1.0)


def _streets_before(phase):
    order = ["PREFLOP", "FLOP", "TURN", "RIVER"]
    return order[:order.index(phase)] if phase in order else order


# ---------------------------------------------------------------------------
# Legal raise helper
# ---------------------------------------------------------------------------

def raise_to(st, desired):
    """Clamp desired TOTAL bet to a legal raise, or None if raising is impossible.

    If the clamped bet would leave a tiny stack behind we just go all-in."""
    if not st.can_raise:
        return None
    lo, hi = st.min_raise_target, st.max_target
    if hi < lo:
        return hi                      # only an all-in raise is possible
    t = int(_clamp(desired, lo, hi))
    if hi - t < 0.25 * t:              # don't leave crumbs behind
        t = hi
    return t


# ---------------------------------------------------------------------------
# Brain
# ---------------------------------------------------------------------------

class Brain:
    def __init__(self, config=None):
        self.cfg = config or Config()
        self.rng = random.Random(self.cfg.seed)

    # -- public -------------------------------------------------------------
    def decide(self, st, tracker):
        if st.hole is None:
            return self._safe(st, "no hole cards")
        if st.phase == "PREFLOP":
            d = self._preflop(st, tracker)
        else:
            d = self._postflop(st, tracker)
        return self._legalize(st, d)

    # -- helpers ------------------------------------------------------------
    def _safe(self, st, note):
        return Decision("check" if st.to_call == 0 else "fold", 0, None, note)

    def _legalize(self, st, d):
        if d.action == "fold" and st.to_call == 0:
            return Decision("check", 0, d.equity, d.note + " (free check, not folding)")
        if d.action == "check" and st.to_call > 0:
            return Decision("fold", 0, d.equity, d.note + " (cannot check)")
        if d.action == "call" and st.to_call == 0:
            return Decision("check", 0, d.equity, d.note)
        if d.action == "raise":
            t = raise_to(st, d.amount)
            if t is None or t <= st.current_bet:
                fallback = "call" if st.to_call > 0 else "check"
                return Decision(fallback, 0, d.equity, d.note + " (raise not possible)")
            return Decision("raise", t, d.equity, d.note)
        return d

    def _equity(self, st, tracker, pids, sims, post_pct=None):
        dead = list(st.hole) + list(st.board)
        ranges = []
        for pid in pids:
            pre, post = opponent_tops(st, tracker, pid)
            ranges.append(build_range(dead, pre, post, post_pct))
        eq, _ = equity_vs_ranges(st.hole, st.board, ranges, n_sims=sims,
                                 time_limit=self.cfg.time_limit, rng=self.rng)
        return eq

    # -- preflop ------------------------------------------------------------
    def _preflop(self, st, tracker):
        bb = st.big_blind
        pct = preflop_pct(*st.hole)
        cls = hand_class(*st.hole)
        stack_bb = st.effective_stack / bb
        raises = tracker.street_raises.get("PREFLOP", 0)
        unopened = st.current_bet <= bb and raises == 0
        limpers = sum(1 for p in st.opponents
                      if tracker.hand.get(p["id"]) and tracker.hand[p["id"]].pre_limped)
        heads_up = st.dealt_count == 2
        note = f"{cls} top{pct:.0%}"

        if unopened:
            behind = st.players_behind
            if heads_up:
                open_top = 0.62
            else:
                open_top = {0: 0.40, 1: 0.40, 2: 0.30, 3: 0.24, 4: 0.19, 5: 0.16}.get(behind, 0.13)
            open_top = max(open_top - 0.03 * limpers, 0.06)

            # Short stack: push / fold (no limping, no small raises we can't follow up).
            if stack_bb <= 12:
                push_top = open_top + (0.12 if stack_bb <= 7 else 0.05)
                if pct <= push_top:
                    return Decision("raise", st.max_target, None, note + " short-stack shove")
                return Decision("fold", 0, None, note + " short-stack fold")

            if pct <= open_top:
                size = (2.5 if heads_up else 3.0) * bb + limpers * bb
                return Decision("raise", int(size), None, note + " open")
            if st.to_call == 0:                       # big blind option
                return Decision("check", 0, None, note + " BB check")
            if (st.player_id == st.sb_player and st.to_call <= st.small_blind
                    and pct <= 0.35 and not heads_up):
                return Decision("call", 0, None, note + " SB complete")
            return Decision("fold", 0, None, note + " fold unopened")

        # ---------- facing one or more raises
        involved = [p["id"] for p in st.opponents
                    if tracker.hand.get(p["id"]) and (
                        tracker.hand[p["id"]].pre_raises or tracker.hand[p["id"]].pre_called
                        or tracker.hand[p["id"]].pre_limped)
                    or p.get("all_in")]
        if not involved:
            involved = [p["id"] for p in st.opponents]
        eq = self._equity(st, tracker, involved, self.cfg.preflop_sims)
        call = st.call_amount
        required = call / (st.pot + call)
        commit = call / max(st.me_stack, 1)
        note += f" eq={eq:.2f} need={required:.2f}"

        # Premium: re-raise for value.
        premium = pct <= (0.025 if raises >= 2 else 0.045)
        if premium or (raises == 1 and eq >= 0.60 and len(involved) == 1):
            target = 3 * st.current_bet if raises == 1 else int(2.3 * st.current_bet)
            target += call * (len(involved) - 1)
            if target >= 0.4 * st.max_target:
                target = st.max_target
            return Decision("raise", target, eq, note + " 3bet/4bet value")

        margin = 0.03 if st.in_position else 0.06
        if commit > 0.4:
            margin = max(margin, 0.04)
        # Set-mining small pairs when the price is cheap relative to stacks.
        is_pair = len(cls) == 2
        if is_pair and raises == 1 and call <= 0.07 * st.effective_stack:
            return Decision("call", 0, eq, note + " set-mine")
        if eq >= required + margin:
            return Decision("call", 0, eq, note + " call")
        return Decision("fold", 0, eq, note + " fold")

    # -- postflop -----------------------------------------------------------
    def _postflop(self, st, tracker):
        dead = list(st.hole) + list(st.board)
        post_pct = board_strength_pct(st.board, dead)
        pids = [p["id"] for p in st.opponents]
        eq = self._equity(st, tracker, pids, self.cfg.postflop_sims, post_pct)
        n = len(pids)
        pot = st.pot
        note = f"eq={eq:.2f} n={n}"

        if st.to_call == 0:
            value_thr = {1: 0.62, 2: 0.48}.get(n, 0.40)
            if st.can_raise and eq >= value_thr:
                frac = 0.75 if eq >= 0.80 and st.phase != "FLOP" else 0.6
                target = st.current_bet + int(frac * pot)
                if st.me_stack <= 1.3 * pot:
                    target = st.max_target
                return Decision("raise", target, eq, note + " value bet")
            # Continuation bet as preflop raiser, heads-up, on the flop only.
            if (st.can_raise and st.phase == "FLOP" and n == 1 and tracker.we_raised_pre
                    and eq >= 0.32 and self.rng.random() < self.cfg.cbet_freq):
                return Decision("raise", st.current_bet + max(int(0.4 * pot), st.big_blind),
                                eq, note + " c-bet")
            return Decision("check", 0, eq, note + " check")

        call = st.call_amount
        required = call / (pot + call)
        all_in_call = call >= st.me_stack
        margin = 0.02
        if not all_in_call and st.phase != "RIVER":
            margin += 0.02             # reverse implied odds: more betting to come
        if call > 0.5 * st.me_stack:
            margin += 0.03             # tournament life: avoid marginal stack-offs
        note += f" need={required:.2f}"

        raise_thr = 0.80 if n == 1 else 0.66
        street_raises = tracker.street_raises.get(st.phase, 0)
        if st.can_raise and eq >= raise_thr and (street_raises < 3 or eq >= 0.90):
            target = st.current_bet + int(0.85 * (pot + st.to_call))
            if target >= 0.45 * st.max_target:
                target = st.max_target
            return Decision("raise", target, eq, note + " value raise")
        if eq >= required + margin:
            return Decision("call", 0, eq, note + " call")
        return Decision("fold", 0, eq, note + " fold")
