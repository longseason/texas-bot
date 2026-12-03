"""Parse a raw server state payload into a typed snapshot."""

from dataclasses import dataclass, field

from .cards import parse_cards, parse_hole

STREETS = ("PREFLOP", "FLOP", "TURN", "RIVER")


@dataclass
class GameState:
    player_id: str
    phase: str
    hand_number: int
    current_turn: str | None
    pot: int                      # includes chips already bet this street
    current_bet: int              # highest total bet this street
    minimum_raise: int            # minimum raise *increment*
    big_blind: int
    small_blind: int
    board: list
    hole: list | None
    me_bet: int
    me_stack: int
    me_folded: bool
    me_all_in: bool
    opponents: list               # live (not folded) opponent player dicts
    dealt_count: int              # players dealt into this hand
    players_behind: int           # live, non-all-in players acting after us this round
    in_position: bool             # we act last post-flop among live non-all-in players
    dealer: str | None
    sb_player: str | None
    bb_player: str | None
    players_raw: list = field(default_factory=list)

    # ---- derived ----------------------------------------------------------
    @property
    def to_call(self):
        return max(self.current_bet - self.me_bet, 0)

    @property
    def call_amount(self):
        """Chips we would actually put in by calling (capped by stack)."""
        return min(self.to_call, self.me_stack)

    @property
    def opp_count(self):
        return len(self.opponents)

    @property
    def active_opp_count(self):
        return sum(1 for p in self.opponents if not p.get("all_in"))

    @property
    def max_target(self):
        """Largest legal total street bet (all-in)."""
        return self.me_bet + self.me_stack

    @property
    def min_raise_target(self):
        return self.current_bet + max(self.minimum_raise, self.big_blind)

    @property
    def can_raise(self):
        # Must have chips beyond a call, and someone left who can respond.
        return (not self.me_all_in and self.me_stack > self.to_call
                and self.active_opp_count >= 1)

    @property
    def effective_stack(self):
        """Most we can lose / win against the biggest live opponent stack."""
        biggest = max((p["stack"] + p["bet"] for p in self.opponents), default=0)
        return min(self.me_stack + self.me_bet, biggest)

    @property
    def spr(self):
        return self.effective_stack / max(self.pot, 1)


def _seat_order_from(players, start_id):
    """Player list rotated so the seat *after* start_id comes first."""
    ids = [p["id"] for p in players]
    if start_id not in ids:
        return list(players)
    i = ids.index(start_id)
    return players[i + 1:] + players[:i + 1]


def _dealt(p):
    return len(p.get("hole_cards") or []) == 2


def parse_state(raw, player_id):
    players = raw.get("players") or []
    me = next((p for p in players if p["id"] == player_id), None)
    if me is None:
        return None

    phase = raw.get("phase", "WAITING")
    opponents = [p for p in players
                 if p["id"] != player_id and not p.get("folded") and _dealt(p)]
    bb_id = raw.get("big_blind_player")
    dealer = raw.get("dealer")

    # Action order for the current round.
    anchor = bb_id if phase == "PREFLOP" else dealer
    order = [p for p in _seat_order_from(players, anchor)
             if _dealt(p) and not p.get("folded")]
    ids = [p["id"] for p in order]
    behind = 0
    in_pos = True
    if player_id in ids:
        after = order[ids.index(player_id) + 1:]
        behind = sum(1 for p in after if not p.get("all_in"))
        post_order = [p for p in _seat_order_from(players, dealer)
                      if _dealt(p) and not p.get("folded") and not p.get("all_in")]
        in_pos = bool(post_order) and post_order[-1]["id"] == player_id

    return GameState(
        player_id=player_id,
        phase=phase,
        hand_number=raw.get("hand_number", 0),
        current_turn=raw.get("current_turn"),
        pot=raw.get("pot", 0),
        current_bet=raw.get("current_bet", 0),
        minimum_raise=raw.get("minimum_raise", raw.get("big_blind", 20)),
        big_blind=raw.get("big_blind", 20),
        small_blind=raw.get("small_blind", 10),
        board=parse_cards(raw.get("community_cards")),
        hole=parse_hole(me),
        me_bet=me.get("bet", 0),
        me_stack=me.get("stack", 0),
        me_folded=me.get("folded", False),
        me_all_in=me.get("all_in", False),
        opponents=opponents,
        dealt_count=sum(1 for p in players if _dealt(p)),
        players_behind=behind,
        in_position=in_pos,
        dealer=dealer,
        sb_player=raw.get("small_blind_player"),
        bb_player=bb_id,
        players_raw=players,
    )
