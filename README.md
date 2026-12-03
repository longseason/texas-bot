# texas-bot

No-limit Texas Hold'em bot for the CSC 4444 tournament server. It is a rewrite of the
`group-2` bot from [CSC4444GroupProject](https://github.com/MatinEsmaeili00/CSC4444GroupProject),
fixing the problems that made it go bust in the tournament logs (`match_data_2.jsonl`).

## Connecting to the tournament server

You need Python 3.10 or newer, plus two things from the instructor or TA:

1. **The server address**, a websocket URL such as `ws://<host>:<port>/ws`.
2. **Your team's player ID.** We were `group-2`.

Install the dependencies:

```bash
pip install -r requirements.txt
```

Connect:

```bash
python run_bot.py group-2 ws://SERVER_ADDRESS:PORT/ws --name "group-2"
```

- `player_id` (first argument): the ID the server tracks you by. Use the one you were assigned.
- `--name`: the display name on the scoreboard. It defaults to the player ID.
- `--quiet`: stops the bot printing one line per decision.

On connecting, the bot sends `{"type": "join", "player_id": ..., "name": ...}` and then acts
whenever a `state` message says it is `current_turn`. Your machine must be able to reach the
server, so you may need the same network or the campus VPN. If the connection drops, the bot
reconnects with backoff (1 s, 2 s, 4 s, ... up to 15 s). Stop it with Ctrl+C.

Before a match, run the tests:

```bash
python -m pytest -q
```

## The algorithm, and why we chose it

### What it is

The bot combines **Monte Carlo simulation** with **range-based opponent modelling**. Each
decision runs through four steps.

1. **Read the table** (`state.py`, `tracker.py`). The bot parses the server state and
   updates a log of what every opponent has done this hand: limp, call, raise, re-raise,
   all-in, and how big each bet was relative to the pot. It also keeps long-run stats per
   opponent: VPIP (how often they put chips in preflop), PFR (how often they raise
   preflop) and aggression (share of their actions that are bets or raises).

2. **Estimate each opponent's range** (`ranges.py`, `strategy.opponent_tops`). Each of the
   1,326 possible two-card hands gets a weight for how likely the opponent is to hold it
   given what they did. This is a simplified Bayesian update: every action filters out the
   hands that player would not have played that way.
   - Preflop, hands are ranked using a precomputed table of all 169 starting-hand types
     (`preflop_table.py`, built by simulation in `tools/gen_preflop_table.py`). A raiser is
     weighted towards about the top 22% of hands, a 3-bettor about the top 9%, a limper the
     top 55%.
   - After the flop, every possible hand is ranked on the actual board (made hand plus a
     bonus for flush and straight draws). Each bet keeps only the top part of that ranking,
     and bigger bets keep less: a half-pot bet keeps about 62%, a pot-size bet about 38%,
     an all-in at most 25%.
   - The edges are soft rather than hard cutoffs, and a small floor weight leaves room for
     bluffs.
   - The long-run stats adjust these ranges: maniacs get wider ranges, so we call them down
     more, and nits get tighter ones.

3. **Monte Carlo equity** (`equity.py`). The bot runs thousands of simulated hands. In each
   one it draws a hand for every opponent from that opponent's weighted range, deals the
   rest of the board, and checks who wins. Equity is the share of the pot we win on average.
   The loop stops at a time deadline, so it can never hit the server's 15 s action clock.
   About 2,500 simulations take around 0.3 s even in a 10-way pot.

4. **Decide** (`strategy.py`). Equity is compared with the price:
   - **Call** if `equity >= to_call / (pot + to_call) + margin`. The margin adds 2% when
     more betting is still to come and 3% when the call risks more than half the stack.
   - **Value-bet or raise** when equity against the opponent's range is high: 0.62 to bet
     heads-up, 0.80 to raise heads-up, lower thresholds multiway. Bets are 60% to 85% of the
     pot. If a raise would commit 45% of the stack, the bot goes all-in instead.
   - **Preflop** uses position-based opening ranges with no limping, 3-bets premium hands,
     set-mines small pairs when the price is cheap, and plays push/fold at 12 BB or less.
   - **Safety rules:** never fold when checking is free, clamp every raise to a legal
     amount, and fall back to check or fold on any error.

### Why this approach

- **It fixes the leak that cost us the tournament.** The old bot also used Monte Carlo, but
  against random opponent hands. Random hands almost never hold two pair or a set, so a
  pot-size bet looked like a bluff and the bot called with king-high and bottom pair. The
  algorithm was sound; the opponent model was missing. Weighting opponent hands by their
  actions is the smallest change that fixes it (see [LEAKS.md](LEAKS.md)).
- **It fits the time limit.** We get 15 seconds per action and run in pure Python.
  Simulation with a deadline always answers in time, and its accuracy grows with whatever
  time is available.
- **It handles any table size.** Tables ranged from 2 to 12 players, with stacks changing
  constantly. Equity simulation works the same for any number of opponents, while
  precomputed solver strategies do not.
- **It needs no training data.** We only had two match logs. A learned model such as a
  neural network or reinforcement learning would overfit to them. This approach needs only
  the rules of poker and a few interpretable thresholds.
- **It adapts to opponents.** The tracker learns each bot's tendencies during the match.
  That matters because classmates' bots tend to be exploitable in predictable ways (always
  shoving, never bluffing, and so on).
- **It is explainable and testable.** Every decision prints its equity, the price it faced
  and the reason (`eq=0.30 need=0.43 fold`). That made it possible to replay the real
  tournament log (`tools/replay_log.py`) and measure each leak (`sim/leak_report.py`).

### Alternatives we considered

| Approach | Why not |
|---|---|
| CFR / game-theory-optimal solver (as used by Libratus and Pluribus) | Needs huge precomputed strategy tables, mainly for heads-up. Doesn't fit 2 to 12 players with changing stacks, or our compute and time. |
| Reinforcement learning or neural networks | Needs far more games than we have, is hard to debug, and its mistakes can't be explained. |
| Pure rules / hand charts | Simple, but ignores pot odds and opponent behaviour. We use a chart only for preflop opening, where it works well. |
| Monte Carlo against random hands (the old bot) | Fast and simple, but overestimates weak hands against real bets. This is what busted us. |

## What went wrong with the old bot

For a full list of differences from the original bot, and a report that measures how many chips each leak costs when the two play each other (`python -m sim.leak_report`), see **[LEAKS.md](LEAKS.md)**.

Our bot played as `group-2` in match 2. Replaying the old `choose_action()` on the logged game
states reproduces its real actions in 86 of 88 decisions, so the log shows what the code did.
It went from 4,697 chips (first place) to 0 in 15 hands.

| # | Problem (old code) | Effect in the log | Fix |
|---|---|---|---|
| 1 | **Equity against uniformly random hands.** `monte_carlo_equity` dealt opponents random cards, no matter how much they had bet. A random hand rarely holds two pair or a set, so weak hands looked strong. | H17: K-high called 130, then 881. H58: bottom pair called 500 and a 1,315 shove. H61: A-high called 278, then a 1,971 shove (busted). About 6,000 chips lost in four hands. | `ranges.py` gives each opponent a weighted range that narrows with every bet and raise, scaled by bet size, raise-over-raise and all-in. Equity is computed against those ranges. |
| 2 | **Raise wars with medium hands.** It raised whenever equity was above 0.60 (still against random hands), then re-evaluated the same way when re-raised. | H50: bottom pair raised to 490 and called a 1,363 shove. | Value raises need about 0.80 equity against the narrowed range, re-raises are capped per street, and calls that risk more than half the stack need extra margin. |
| 3 | **No preflop strategy.** It limped or called with any hand whose random-hand equity beat the pot odds (T3o, 63o, 95o, 53o), and folded most of the time otherwise. | Bled blinds every orbit and reached flops with hands it could not continue with. | `preflop_table.py` ranks all 169 starting hands. The bot opens by position (no limping), 3-bets premium hands, calls raises based on equity against the raiser's range, set-mines small pairs, and plays push/fold at 12 BB or less. |
| 4 | **No opponent modelling.** All players were treated the same. | Aggressive "value only" bots (gerald-lv3) were paid off every time. | `tracker.py` reads every broadcast and records each opponent's VPIP, preflop raise rate and aggression. Ranges widen against maniacs and tighten against nits. |
| 5 | **Time budget checked only after simulating.** The 10 s check ran after all 3,000 simulations, so it could not stop a slow run. The loop also called `Card.new()` inside every simulation. | Risk of hitting the 15 s timeout in big multiway pots. | Monte Carlo stops at a time deadline, cards are pre-converted to treys format, and the strategy runs in a worker thread so websocket pings continue. A 10-way decision takes about 0.3 s. |
| 6 | **Plumbing bugs.** `bot/init.py` instead of `__init__.py`. The log line printed a stale `equity` from the previous turn. A rejected action left the bot waiting until the server timed it out. No reconnect. Duplicate broadcasts were detected by a signature that ignored pot and stack. | | `holdem_bot` is a proper package. A rejected action triggers a safe check or fold. The client reconnects with backoff. Duplicate detection uses the full turn signature. The bot never folds when it can check, and every raise is clamped to a legal size (all-in instead of leaving crumbs behind). |

## Layout

```
holdem_bot/
  cards.py          server JSON <-> ints <-> treys
  state.py          payload -> GameState (position, to_call, legal raise bounds, SPR)
  tracker.py        per-hand action log + long-run opponent profiles
  ranges.py         preflop percentiles, board-strength percentiles, weighted ranges
  equity.py         time-bounded Monte Carlo against ranges
  strategy.py       preflop / postflop decisions
  client.py         Bot (protocol-independent) + websocket loop
  preflop_table.py  generated by tools/gen_preflop_table.py
sim/
  engine.py         offline NLHE table that emits server-format payloads
  agents.py         old bot (legacy), shark, and the team's test strategies
  run_match.py      python -m sim.run_match --lineup new,legacy,shark,maniac --matches 20
  leak_report.py    python -m sim.leak_report  (chips lost per leak by the original bot)
  legacy/           unchanged copy of the old bot, for comparison
tools/
  replay_log.py     python tools/replay_log.py match_data_2.jsonl group-2
tests/              regressions for the hands that busted us, plus legality and engine tests
```

## Tuning

`Config` in `holdem_bot/strategy.py` holds the simulation counts and time limit. The
thresholds are named constants in `Brain._preflop` and `Brain._postflop`. After any change,
run `python -m sim.run_match` and `python tools/replay_log.py ...` to check that it still
beats the old bot and still folds the hands that busted us.
