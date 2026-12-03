"""Run with:  python -m pytest -q"""

import json
import random

from holdem_bot.cards import from_str
from holdem_bot.client import Bot
from holdem_bot.strategy import Config
from sim.agents import AGENTS
from sim.engine import Table, card_json

HIDDEN = [{"rank": "?", "suit": "?", "label": "??"}] * 2


def payload(phase, hole, board, to_call, pot, opp_bet=None, me_stack=2000, opp_all_in=False):
    opp_bet = to_call if opp_bet is None else opp_bet
    return {
        "phase": phase, "pot": pot, "hand_number": 5,
        "community_cards": [card_json(from_str(c)) for c in board],
        "players": [
            {"id": "me", "stack": me_stack, "bet": 0, "folded": False, "all_in": False,
             "hole_cards": [card_json(from_str(c)) for c in hole]},
            {"id": "villain", "stack": 0 if opp_all_in else 1500, "bet": opp_bet,
             "folded": False, "all_in": opp_all_in, "hole_cards": HIDDEN},
        ],
        "current_turn": "me", "dealer": "me", "small_blind_player": "me",
        "big_blind_player": "villain", "last_action": {}, "small_blind": 10,
        "big_blind": 20, "current_bet": opp_bet, "minimum_raise": max(opp_bet, 20),
    }


def decide_after_bet(hole, board, phase, bet, pot_before):
    """Villain makes a `bet` into `pot_before`; what do we do?"""
    bot = Bot("me", Config(seed=1))
    prev = payload(phase, hole, board, 0, pot_before, opp_bet=0)
    prev["current_turn"] = "villain"
    bot.on_state(prev)
    cur = payload(phase, hole, board, bet, pot_before + bet)
    cur["last_action"] = {"type": "raise", "player": "villain", "amount": bet, "target": bet}
    return bot.on_state(cur)


# --- regressions from match_data_2 (we were group-2) -------------------------

def test_h17_king_high_does_not_call_big_bet():
    d = decide_after_bet(["Ts", "Kd"], ["Qh", "2s", "9c", "4h"], "TURN", 881, 390)
    assert d.action == "fold"


def test_h58_bottom_pair_does_not_call_overbet():
    d = decide_after_bet(["3d", "5c"], ["Qs", "Ts", "5h"], "FLOP", 500, 100)
    assert d.action == "fold"


def test_h61_ace_high_does_not_call_shove():
    d = decide_after_bet(["Ad", "Jh"], ["9s", "2s", "Th", "2c"], "TURN", 1971, 648)
    assert d.action == "fold"


def test_nuts_still_calls_and_raises():
    d = decide_after_bet(["Ah", "Kh"], ["Qh", "Jh", "Th", "2c"], "TURN", 300, 300)
    assert d.action == "raise"


def test_never_folds_when_check_is_free():
    bot = Bot("me", Config(seed=1))
    d = bot.on_state(payload("RIVER", ["7c", "2d"], ["Ah", "Kh", "Qs", "Js", "9d"], 0, 200, 0))
    assert d.action == "check"


def test_duplicate_broadcast_answered_once():
    bot = Bot("me", Config(seed=1))
    p = payload("FLOP", ["Ah", "Ad"], ["Ac", "7d", "2s"], 0, 100, 0)
    assert bot.on_state(p) is not None
    assert bot.on_state(json.loads(json.dumps(p))) is None


def test_raise_amounts_are_legal():
    bot = Bot("me", Config(seed=1))
    d = bot.on_state(payload("FLOP", ["Ah", "Ad"], ["Ac", "Ad".replace("d", "s"), "2s"],
                             40, 140, me_stack=2000))
    if d.action == "raise":
        assert 40 + 40 <= d.amount <= 2000


# --- engine / end-to-end ----------------------------------------------------

def test_engine_conserves_chips_and_no_illegal_actions():
    names = ["new", "legacy", "maniac", "calling_station"]
    agents = [(n, AGENTS[n](n, seed=i)) for i, n in enumerate(names)]
    t = Table(agents, max_hands=25, seed=3)
    result = t.play_match()
    assert sum(result.values()) == 1000 * len(names)
    assert next(s for s in t.seats if s.id == "new").illegal == 0


def test_random_states_always_legal():
    rng = random.Random(0)
    for _ in range(40):
        deck = list(range(52))
        rng.shuffle(deck)
        hole = [deck.pop(), deck.pop()]
        phase, n = rng.choice([("PREFLOP", 0), ("FLOP", 3), ("TURN", 4), ("RIVER", 5)])
        board = [deck.pop() for _ in range(n)]
        to_call = rng.choice([0, 20, 100, 500, 3000])
        stack = rng.choice([30, 400, 2000])
        from holdem_bot.cards import to_str
        p = payload(phase, [to_str(c) for c in hole], [to_str(c) for c in board],
                    to_call, 60 + to_call, me_stack=stack)
        d = Bot("me", Config(seed=1, postflop_sims=300, preflop_sims=200)).on_state(p)
        assert d.action in ("fold", "check", "call", "raise")
        if to_call == 0:
            assert d.action != "fold"
        if d.action == "raise":
            assert d.amount <= stack
            assert d.amount >= min(to_call + max(to_call, 20), stack)
