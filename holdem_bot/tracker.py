"""Watches every state broadcast and remembers what each opponent did.

Two kinds of memory:
  * HandLog  - actions in the current hand (used to narrow ranges)
  * Profile  - long-run tendencies per opponent (VPIP / PFR / aggression),
               used to widen ranges for maniacs and tighten them for nits.
"""

from dataclasses import dataclass, field

from .state import STREETS


@dataclass
class Profile:
    hands: int = 0
    vpip: int = 0                 # voluntarily put chips in preflop
    pfr: int = 0                  # raised preflop
    bets_raises: int = 0
    calls: int = 0
    checks_folds: int = 0
    big_bets: int = 0             # bets/raises >= pot

    def vpip_rate(self):
        return self.vpip / self.hands if self.hands >= 8 else None

    def pfr_rate(self):
        return self.pfr / self.hands if self.hands >= 8 else None

    def aggression(self):
        n = self.bets_raises + self.calls + self.checks_folds
        return self.bets_raises / n if n >= 15 else None


@dataclass
class StreetAction:
    raises: int = 0
    max_ratio: float = 0.0        # biggest bet/raise as a fraction of the pot it was made into
    called: bool = False
    checked: bool = False
    all_in: bool = False


@dataclass
class OppHand:
    pre_raises: int = 0
    pre_raised_over: bool = False   # raised after someone else had already raised
    pre_called: bool = False
    pre_limped: bool = False
    streets: dict = field(default_factory=lambda: {s: StreetAction() for s in STREETS})
    vpip_counted: bool = False
    pfr_counted: bool = False


class Tracker:
    def __init__(self, my_id):
        self.my_id = my_id
        self.profiles: dict[str, Profile] = {}
        self.hand_no = None
        self.hand: dict[str, OppHand] = {}
        self.street_raises = {s: 0 for s in STREETS}     # raises by anyone this hand
        self.we_raised_pre = False
        self.last_aggressor = None
        self._prev = None
        self._last_key = None

    # ------------------------------------------------------------------
    def profile(self, pid):
        return self.profiles.setdefault(pid, Profile())

    def opp(self, pid):
        return self.hand.setdefault(pid, OppHand())

    def _new_hand(self, raw):
        self.hand_no = raw.get("hand_number")
        self.hand = {}
        self.street_raises = {s: 0 for s in STREETS}
        self.we_raised_pre = False
        self.last_aggressor = None
        for p in raw.get("players", []):
            if p["id"] != self.my_id and len(p.get("hole_cards") or []) == 2:
                self.profile(p["id"]).hands += 1

    # ------------------------------------------------------------------
    def observe(self, raw):
        """Feed every state payload (including ones where it is not our turn)."""
        if raw.get("hand_number") != self.hand_no and raw.get("phase") not in ("WAITING", None):
            self._new_hand(raw)
            self._prev = None

        la = raw.get("last_action") or {}
        key = (raw.get("hand_number"), tuple(sorted((k, str(v)) for k, v in la.items())),
               raw.get("pot"))
        if key == self._last_key:              # duplicate broadcast
            self._prev = raw
            return
        self._last_key = key

        prev = self._prev
        self._prev = raw
        typ = la.get("type")
        pid = la.get("player")
        if prev is None or typ not in ("check", "call", "raise", "fold", "all_in", "bet"):
            return
        # The action happened in the *previous* state's street (the broadcast
        # that carries it may already show the next street).
        street = prev.get("phase")
        if street not in STREETS:
            return

        if pid == self.my_id:
            if typ in ("raise", "bet", "all_in"):
                self.street_raises[street] += 1
                self.last_aggressor = pid
                if street == "PREFLOP":
                    self.we_raised_pre = True
            return

        prof = self.profile(pid)
        oh = self.opp(pid)
        sa = oh.streets[street]

        if typ in ("raise", "bet", "all_in"):
            prev_bet = prev.get("current_bet", 0)
            target = la.get("target") or la.get("amount") or prev_bet
            raise_by = max(target - prev_bet, 0)
            pot_before = max(prev.get("pot", 0) + max(prev_bet - _bet_of(prev, pid), 0), 1)
            ratio = raise_by / pot_before
            sa.raises += 1
            sa.max_ratio = max(sa.max_ratio, ratio)
            if _is_all_in(raw, pid):
                sa.all_in = True
            prof.bets_raises += 1
            if ratio >= 0.95:
                prof.big_bets += 1
            if street == "PREFLOP":
                if self.street_raises["PREFLOP"] > 0:
                    oh.pre_raised_over = True
                oh.pre_raises += 1
                if not oh.pfr_counted:
                    prof.pfr += 1
                    oh.pfr_counted = True
            self.street_raises[street] += 1
            self.last_aggressor = pid
        elif typ == "call":
            sa.called = True
            prof.calls += 1
            if _is_all_in(raw, pid):
                sa.all_in = True
            if street == "PREFLOP":
                if self.street_raises["PREFLOP"] > 0:
                    oh.pre_called = True
                else:
                    oh.pre_limped = True
        else:
            sa.checked = sa.checked or typ == "check"
            prof.checks_folds += 1

        if street == "PREFLOP" and typ in ("call", "raise", "bet", "all_in") and not oh.vpip_counted:
            prof.vpip += 1
            oh.vpip_counted = True


def _bet_of(raw, pid):
    for p in raw.get("players", []):
        if p["id"] == pid:
            return p.get("bet", 0)
    return 0


def _is_all_in(raw, pid):
    for p in raw.get("players", []):
        if p["id"] == pid:
            return bool(p.get("all_in")) or p.get("stack", 1) == 0
    return False
