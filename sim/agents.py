"""Agents for the offline simulator.

Every agent exposes on_state(payload) -> decision-or-None, exactly like
holdem_bot.client.Bot, so the engine treats them identically.
"""

import importlib
import random
from dataclasses import dataclass

from holdem_bot.client import Bot
from holdem_bot.strategy import Config
from sim.legacy.equity import monte_carlo_equity
from sim.legacy.state import parse_state as legacy_parse
from sim.legacy import decision as legacy_decision


@dataclass
class Act:
    action: str
    amount: int = 0


class LegacyAgent:
    """Runs a choose_action(st, equity) strategy on the OLD bot's plumbing.

    With strategy=None this is the original group-2 bot from
    CSC4444GroupProject (equity vs random hands + pot odds)."""

    def __init__(self, player_id, strategy=None, sims=500, seed=None):
        self.pid = player_id
        self.choose = strategy or legacy_decision.choose_action
        self.sims = sims
        self.rng = random.Random(seed)

    def on_state(self, raw):
        if raw.get("current_turn") != self.pid:
            return None
        st = legacy_parse(raw, self.pid)
        if st is None or st.hole is None:
            return None
        state = random.getstate()
        random.seed(self.rng.random())
        try:
            eq = monte_carlo_equity(st.hole, st.community, max(st.opp_count, 1), self.sims)
            a, amt = self.choose(st, eq)
        finally:
            random.setstate(state)
        return Act(a, amt)


class SharkAgent:
    """Tight value bettor modelled on the bots that busted us in the logs:
    folds a lot, but when it bets it bets big and it has it."""

    def __init__(self, player_id, sims=500, seed=None):
        self.pid = player_id
        self.sims = sims
        self.rng = random.Random(seed)

    def on_state(self, raw):
        if raw.get("current_turn") != self.pid:
            return None
        st = legacy_parse(raw, self.pid)
        if st is None or st.hole is None:
            return None
        state = random.getstate()
        random.seed(self.rng.random())
        try:
            n = max(st.opp_count, 1)
            eq = monte_carlo_equity(st.hole, st.community, n, self.sims)
        finally:
            random.setstate(state)
        to_call = max(st.current_bet - st.me_bet, 0)
        allin = st.me_bet + st.me_stack
        fair = 1.0 / (n + 1)
        strong = eq >= min(0.92, fair + 0.45)
        good = eq >= min(0.8, fair + 0.25)
        if st.phase == "PREFLOP":
            good = eq >= fair + 0.12
            strong = eq >= fair + 0.25
        if strong and st.can_raise:
            target = st.current_bet + int(1.0 * (st.pot + to_call))
            if self.rng.random() < 0.3 or target > 0.5 * allin:
                target = allin
            lo = st.current_bet + st.minimum_raise
            return Act("raise", max(min(target, allin), min(lo, allin)))
        if good:
            if to_call == 0 and st.can_raise and st.phase != "PREFLOP":
                return Act("raise", max(st.current_bet + st.minimum_raise,
                                        int(0.75 * st.pot)))
            if to_call <= 0.35 * (st.pot + to_call):
                return Act("call" if to_call else "check")
        if to_call == 0:
            return Act("check")
        return Act("fold")


def strategy_agent(name):
    mod = importlib.import_module(f"sim.strategies.{name}")
    return lambda pid, seed=None: LegacyAgent(pid, mod.choose_action, seed=seed)


def new_bot(pid, seed=None):
    return Bot(pid, config=Config(preflop_sims=500, postflop_sims=900,
                                  time_limit=1.0, seed=seed))


AGENTS = {
    "new": new_bot,
    "legacy": lambda pid, seed=None: LegacyAgent(pid, seed=seed),
    "shark": lambda pid, seed=None: SharkAgent(pid, seed=seed),
}
for _n in ("calling_station", "maniac", "nit", "random_bot", "stab_bot",
           "mirror_loose", "mirror_tight", "fold_bot"):
    AGENTS[_n] = strategy_agent(_n)
