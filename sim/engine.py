"""Minimal no-limit hold'em engine that emits payloads in the tournament
server's JSON format, so the real Bot code can be tested offline.

Rules modelled on the logs in match_data_*.jsonl:
  * fixed blinds 10/20, starting stack 1000, max 100 hands
  * "raise" carries the TOTAL street bet as `amount`
  * minimum_raise is the last raise increment
  * busted players stay in the list with stack 0 / folded
An illegal action is counted and converted to check/fold, so bugs show up
in the results instead of crashing the run.
"""

import random
from dataclasses import dataclass, field

from treys import Evaluator

from holdem_bot.cards import TREYS

EV = Evaluator()
SUITS = ("hearts", "diamonds", "clubs", "spades")
LABEL_R = {10: "10", 11: "J", 12: "Q", 13: "K", 14: "A"}


def card_json(c):
    r = c // 4 + 2
    s = SUITS[c % 4]
    return {"rank": r, "suit": s, "label": f"{LABEL_R.get(r, str(r))}{s[0].upper()}"}


HIDDEN = {"rank": "?", "suit": "?", "label": "??"}


@dataclass
class Seat:
    id: str
    agent: object
    stack: int
    bet: int = 0
    committed: int = 0           # total chips put in this hand
    folded: bool = False
    all_in: bool = False
    hole: list = field(default_factory=list)
    hands_played: int = 0
    illegal: int = 0


class Table:
    def __init__(self, agents, starting_stack=1000, sb=10, bb=20, max_hands=100,
                 seed=None, verbose=False):
        """agents: list of (player_id, agent)"""
        self.seats = [Seat(pid, ag, starting_stack) for pid, ag in agents]
        self.sb, self.bb = sb, bb
        self.start = starting_stack
        self.max_hands = max_hands
        self.rng = random.Random(seed)
        self.hand_number = 0
        self.dealer_idx = -1
        self.verbose = verbose
        self.board = []
        self.phase = "WAITING"
        self.current_bet = 0
        self.min_raise = bb
        self.turn = None
        self.last_action = {}
        self.sb_id = self.bb_id = None

    # ---------------------------------------------------------------- payload
    def payload(self, viewer, reveal=False):
        players = []
        for s in self.seats:
            if s.hole and (reveal and not s.folded or s.id == viewer):
                hc = [card_json(c) for c in s.hole]
            elif s.hole:
                hc = [HIDDEN, HIDDEN]
            else:
                hc = []
            players.append({"id": s.id, "name": s.id, "stack": s.stack, "bet": s.bet,
                            "folded": s.folded, "all_in": s.all_in, "connected": True,
                            "hole_cards": hc, "profit_loss": s.stack + s.committed - self.start
                            if self.phase != "WAITING" else s.stack - self.start,
                            "hands_played": s.hands_played})
        return {
            "phase": self.phase,
            "pot": sum(s.committed for s in self.seats),
            "community_cards": [card_json(c) for c in self.board],
            "players": players,
            "current_turn": self.turn,
            "dealer": self.seats[self.dealer_idx].id if self.dealer_idx >= 0 else None,
            "small_blind_player": self.sb_id,
            "big_blind_player": self.bb_id,
            "hand_number": self.hand_number,
            "last_action": dict(self.last_action),
            "small_blind": self.sb, "big_blind": self.bb,
            "current_bet": self.current_bet, "minimum_raise": self.min_raise,
            "starting_stack": self.start, "max_hands": self.max_hands,
            "hands_completed": self.hand_number if self.phase == "WAITING" else self.hand_number - 1,
            "match_complete": False,
        }

    def broadcast(self, reveal=False):
        """Send state to every agent; return the decision of the player to act."""
        decision = None
        for s in self.seats:
            d = s.agent.on_state(self.payload(s.id, reveal))
            if s.id == self.turn:
                decision = d
        return decision

    # ---------------------------------------------------------------- helpers
    def alive(self):
        return [s for s in self.seats if s.stack > 0 or s.committed > 0]

    def _next_idx(self, i, pred):
        n = len(self.seats)
        for k in range(1, n + 1):
            j = (i + k) % n
            if pred(self.seats[j]):
                return j
        return None

    def _put(self, s, amount):
        amount = min(amount, s.stack)
        s.stack -= amount
        s.bet += amount
        s.committed += amount
        if s.stack == 0:
            s.all_in = True
        return amount

    # ---------------------------------------------------------------- hand
    def play_hand(self):
        in_hand = [s for s in self.seats if s.stack > 0]
        if len(in_hand) < 2:
            return False
        self.hand_number += 1
        deck = list(range(52))
        self.rng.shuffle(deck)
        for s in self.seats:
            s.bet = s.committed = 0
            s.all_in = False
            s.folded = s.stack == 0
            s.hole = [deck.pop(), deck.pop()] if s.stack > 0 else []
            if s.stack > 0:
                s.hands_played += 1
        self.board = []

        has_chips = lambda s: s.stack > 0  # noqa: E731
        self.dealer_idx = self._next_idx(self.dealer_idx, has_chips)
        if len(in_hand) == 2:
            sb_i = self.dealer_idx
        else:
            sb_i = self._next_idx(self.dealer_idx, has_chips)
        bb_i = self._next_idx(sb_i, has_chips)
        self.sb_id, self.bb_id = self.seats[sb_i].id, self.seats[bb_i].id
        self._put(self.seats[sb_i], self.sb)
        self._put(self.seats[bb_i], self.bb)
        self.phase = "PREFLOP"
        self.current_bet = self.bb
        self.min_raise = self.bb
        self.last_action = {"type": "deal", "dealer": self.seats[self.dealer_idx].id,
                            "small_blind": self.sb_id, "big_blind": self.bb_id}

        first = self._next_idx(bb_i, lambda s: not s.folded and not s.all_in)
        if not self._betting_round(first):
            self._finish()
            return True
        for phase, n in (("FLOP", 3), ("TURN", 1), ("RIVER", 1)):
            self.phase = phase
            deck.pop()                                   # burn
            self.board += [deck.pop() for _ in range(n)]
            for s in self.seats:
                s.bet = 0
            self.current_bet = 0
            self.min_raise = self.bb
            live_actors = [s for s in self.seats if not s.folded and not s.all_in]
            if len(live_actors) >= 2:
                first = self._next_idx(self.dealer_idx,
                                       lambda s: not s.folded and not s.all_in)
                if not self._betting_round(first):
                    break
        self._finish()
        return True

    def _betting_round(self, first_idx):
        """Returns False if the hand ended because everyone else folded."""
        if first_idx is None:
            return True
        to_act = {s.id for s in self.seats if not s.folded and not s.all_in}
        idx = first_idx
        while True:
            live = [s for s in self.seats if not s.folded]
            if len(live) == 1:
                return False
            actors = [s for s in live if not s.all_in]
            if not to_act or not actors:
                return True
            if len(actors) == 1 and actors[0].bet >= self.current_bet:
                return True
            s = self.seats[idx]
            if s.folded or s.all_in or s.id not in to_act:
                idx = (idx + 1) % len(self.seats)
                continue

            self.turn = s.id
            d = self.broadcast()
            action = getattr(d, "action", None) if d is not None else None
            amount = int(getattr(d, "amount", 0) or 0) if d is not None else 0
            to_call = self.current_bet - s.bet

            if action == "raise":
                lo = self.current_bet + self.min_raise
                hi = s.bet + s.stack
                if amount > hi or (amount < lo and amount != hi) or amount <= self.current_bet:
                    s.illegal += 1
                    action = "call" if to_call > 0 else "check"
            if action == "check" and to_call > 0:
                s.illegal += 1
                action = "fold"
            if action not in ("fold", "check", "call", "raise"):
                s.illegal += 1
                action = "fold" if to_call > 0 else "check"

            if action == "fold":
                s.folded = True
                self.last_action = {"type": "fold", "player": s.id}
            elif action == "check":
                self.last_action = {"type": "check", "player": s.id}
            elif action == "call":
                put = self._put(s, to_call)
                self.last_action = {"type": "call", "player": s.id, "amount": put}
            else:
                inc = amount - self.current_bet
                put = self._put(s, amount - s.bet)
                if inc >= self.min_raise:
                    self.min_raise = inc
                self.current_bet = max(self.current_bet, s.bet)
                self.last_action = {"type": "raise", "player": s.id, "amount": put,
                                    "target": s.bet}
                to_act = {p.id for p in self.seats if not p.folded and not p.all_in}
            to_act.discard(s.id)
            idx = (idx + 1) % len(self.seats)

    def _finish(self):
        self.turn = None
        live = [s for s in self.seats if not s.folded]
        payouts = {}
        if len(live) == 1:
            pot = sum(s.committed for s in self.seats)
            live[0].stack += pot
            payouts[live[0].id] = pot
        else:
            while len(self.board) < 5:        # shouldn't happen, defensive
                self.board.append(next(c for c in range(52) if c not in self.board
                                       and all(c not in s.hole for s in self.seats)))
            tb = [TREYS[c] for c in self.board]
            score = {s.id: EV.evaluate(tb, [TREYS[c] for c in s.hole]) for s in live}
            levels = sorted({s.committed for s in live})
            prev = 0
            for li, lvl in enumerate(levels):
                cap = lvl if li < len(levels) - 1 else 10 ** 12   # dead money -> last pot
                pot = sum(min(s.committed, cap) - min(s.committed, prev) for s in self.seats)
                elig = [s for s in live if s.committed >= lvl]
                best = min(score[s.id] for s in elig)
                winners = [s for s in elig if score[s.id] == best]
                share, rem = divmod(pot, len(winners))
                for k, w in enumerate(winners):
                    amt = share + (1 if k < rem else 0)
                    w.stack += amt
                    payouts[w.id] = payouts.get(w.id, 0) + amt
                prev = lvl
            self.phase = "SHOWDOWN"
            self.broadcast(reveal=True)
        self.phase = "WAITING"
        self.last_action = {"type": "payout", "winners": list(payouts), "payouts": payouts,
                            "pot": sum(s.committed for s in self.seats)}
        for s in self.seats:
            s.committed = 0
            s.bet = 0
        self.broadcast(reveal=True)

    def play_match(self):
        while self.hand_number < self.max_hands and self.play_hand():
            pass
        return {s.id: s.stack for s in self.seats}
