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

## What we did differently from the original

Both bots use Monte Carlo simulation and pot odds. The difference is what they simulate
against and how they use the result. Side by side:

### Estimating the chance of winning

| | Original (`bot/equity.py`) | New (`holdem_bot/`) |
|---|---|---|
| Opponents' cards | Uniformly random, whatever they bet | Weighted guesses that narrow with every action (`ranges.py`) |
| A big bet or all-in | Ignored, so random hands make king-high look like 40%+ | Narrows their likely hands to the top 25% to 40% on that board, depending on size |
| Preflop raisers | Ignored | Weighted to about the top 22% of hands (3-bettors about the top 9%) |
| Opponent tendencies | Not tracked | VPIP, preflop raise rate and aggression per opponent (`tracker.py`); ranges widen against maniacs and tighten against nits |
| Draws | Counted only through simulation | Also ranked as draws (flush and straight) when guessing a bettor's hand |
| Simulations | 2,000 to 3,000 fixed, time checked only after all of them | About 2,500, stops at a deadline; cards converted to treys format once |

### Preflop

| | Original | New (`strategy._preflop`) |
|---|---|---|
| Hand selection | Same equity-vs-pot-odds check as later streets, so it called with almost anything (T3o, 72o) | Ranked table of all 169 starting hands (`preflop_table.py`) |
| First in | Mostly limped. The big blind counts as a bet, so it raised only when random-hand equity was above 0.60, which few hands reach except heads-up | Raises to 3× BB (2.5× heads-up) with a range that depends on seat position, about the top 13% to 40% (62% heads-up); folds the rest |
| Facing a raise | Called if random-hand equity beat the price | Calls if equity against the raiser's range is good enough, with extra margin out of position |
| Strong hands | Same as everything else | Re-raises premium hands for value (QQ+, AK and similar) |
| Small pairs | No special handling | Calls cheap raises to try to hit a set |
| Short stack (≤ 12 BB) | No special handling | All-in or fold |

### After the flop

| | Original (`bot/decision.py`) | New (`strategy._postflop`) |
|---|---|---|
| Betting when checked to | Only above 0.70 random-hand equity, three-quarters of the pot | Value-bets above 0.62 heads-up (lower multiway), 60% to 75% of the pot; continuation-bets the flop about 55% of the time after raising preflop |
| Calling | Called whenever equity was no more than 5% below the pot odds | Equity must beat the pot odds by a margin: +2% if more betting is to come, +3% if the call risks over half the stack |
| Raising | Above 0.60 equity, again and again when re-raised | Above 0.80 against the narrowed range (0.66 multiway), capped re-raises per street |
| Big raises | Could leave itself a tiny stack, then have to call it off | Goes all-in once a raise would commit 45% of the stack |
| Free checks | Could fold when checking was free | Never folds when it can check |

### Connection and safety

| | Original (`bot/client.py`) | New (`holdem_bot/client.py`) |
|---|---|---|
| Rejected action | Waited until the server timed it out | Sends a safe check or fold straight away |
| Dropped connection | Crashed | Reconnects with backoff (1 s up to 15 s) |
| Thinking time | Ran on the event loop, so pings could stall | Runs in a worker thread, so websocket pings keep flowing |
| Errors in the strategy | Fell back to check or fold | Same, plus every raise is clamped to a legal amount |
| Logging | Printed the previous turn's equity | Prints this turn's equity, the price and the reason (`eq=0.30 need=0.43 fold`) |
| Package | `bot/init.py` (not a real package marker) | `holdem_bot/__init__.py` |

### Testing (the original had none)

| Tool | What it does |
|---|---|
| `sim/engine.py` | Offline table that copies the server's message format and rules, so the real bot code runs unchanged |
| `sim/run_match.py` | Plays any lineup of bots for many matches and reports profit, busts, wins and illegal actions |
| `sim/leak_report.py` | Labels every decision where the original bot differs from the new one and totals the chips each leak costs |
| `tools/replay_log.py` | Replays a real tournament log through the new bot and prints where it would act differently |
| `tests/` | Regression tests for the four hands that busted us, plus tests for legal actions and the engine |

The problems these changes fix, with the real hands that showed them, are in
[What went wrong with the old bot](#what-went-wrong-with-the-old-bot). The cost of each one in
chips is in [Where the original bot loses its chips](#where-the-original-bot-loses-its-chips).

## Offline test: new bot vs the original (100 matches)

We played the new bot against the original `group-2` bot (unchanged code in `sim/legacy/`)
heads-up in the offline simulator: 100 matches of up to 100 hands, 1,000-chip starting stacks,
10/20 blinds, seats alternating. The simulator uses the tournament server's message format and
rules, but it is not the real server, so treat the numbers as a strong indication rather than
a guarantee.

### Result

| | New bot | Original bot |
|---|---|---|
| Matches won | **88** | 12 |
| Busted | 12 | **88** |
| Average profit per match | **+760 chips** | −760 chips |
| Illegal actions | 0 | 0 |

- Every match ended with one bot taking all 2,000 chips before hand 100.
- The new bot's 95% confidence interval is **+632 to +888 chips per match**, and its win rate
  is **88% ± 6%**. A result this lopsided is not luck.

### Where the original bot loses its chips

A second, independent run of 100 matches used the leak report (`sim/leak_report.py`). At each
of the original bot's decisions it asks the new bot what it would have done, labels each
disagreement, and totals the chips the original bot won or lost in those hands. The original
bot averaged −720 chips per match and went bust 86 times in this run.

| Leak | What the original bot did | Hands | Chips lost | Lost the hand |
|---|---|---|---|---|
| **L1** | Called a big bet or all-in with a weak hand | 321 | **−85,315** | 88% |
| **L3** | Limped or called preflop with junk (72o, T2o, Q3s...) | 498 | −32,302 | 59% |
| **L7** | Rarely raised first preflop; usually just called the blind | 462 | −23,482 | 42% |
| **L2** | Raised or re-raised with a medium hand | 213 | −17,565 | 38% |
| L4b | Called a small bet with nothing (chasing) | 4 | −2,379 | 100% |
| L5 | Checked or called with a strong hand instead of betting | 158 | −2,206 | 25% |
| L6 | Bet where the new bot checks (thin bets, bluffs) | 38 | −694 | 18% |
| L4 | Folded a hand the new bot would play | 27 | −539 | 100% |

What this shows:

- **L1 is the leak that matters.** It cost more than every other leak combined (about 266 chips
  per hand). It is the same mistake that busted us in the real tournament: equity against
  random hands makes king-high or bottom pair look good enough to call a shove. In the worst
  examples it called a 662-chip river bet with a pair of deuces (14% real equity) and a turn shove with
  a pair of queens on a straight board (7%).
- **Preflop is the second biggest problem (L3 + L7, about −56,000 chips).** The original bot
  limps with almost anything and never raises first, so it plays big pots with weak hands and
  gives free flops away.
- **L2 raise wars** turn medium hands into stack-offs once the opponent re-raises.
- **Every category is negative.** Across 100 matches there is no spot where the original bot's
  choice did better than the new bot's. (A 12-match test earlier showed L5 and L6 slightly
  positive, but with more data that turned out to be noise.)

The full output, including the worst example hands for each leak, is in
[`reports/new_vs_original_100_matches.txt`](reports/new_vs_original_100_matches.txt) and
[`reports/leak_report_100_matches.txt`](reports/leak_report_100_matches.txt). See
[LEAKS.md](LEAKS.md) for what each leak means and how the new bot handles it.

To reproduce (about 2 to 4 minutes each):

```bash
python -m sim.run_match --lineup new,legacy --matches 100 --seed 2026 -v
```

```bash
python -m sim.leak_report --lineup legacy,new --matches 100 --seed 2026 --examples 3
```

## What to fix in the original bot

If you want to patch the original bot (CSC4444GroupProject) instead of switching to this one,
these are the fixes in order of how many chips each leak cost in the 100-match leak report.
File names refer to the original repo.

### How to test each fix

Copy your changed files into `sim/legacy/` in this repo, then run:

```bash
python -m sim.run_match --lineup new,legacy --matches 100 --seed 2026
```

```bash
python -m sim.leak_report --lineup legacy,new --matches 100 --seed 2026
```

The current baseline is −760 chips per match with 88 busts for `legacy`, and −85,315 chips
for L1. A fix worked if the average profit goes up and its leak row shrinks. Change one thing
at a time, so you know which fix helped.

### 1. Stop calling big bets with weak hands (L1, −85,315 chips)

The biggest leak by far. It cost more than all the others combined, and it lost the four
hands (17, 50, 58, 61) that busted us in match 2.

- **Cause:** `bot/equity.py` simulates opponents holding random cards, so a pot-size bet or
  an all-in looks like it could be anything. King-high and bottom pair end up with 40% to 55%
  "equity", which beats the pot odds in `bot/decision.py`.
- **Quick fix (a few lines in `choose_action`):** when facing a bet, lower the equity before
  comparing it with the pot odds. Lower it more the bigger the bet is relative to the pot, for
  example 15% for a half-pot bet and 30% or more for a pot-size bet or all-in. Use the
  discounted equity for the raise check as well, otherwise the bot can still raise a medium
  hand and then call off its stack (hand 50).
- **Risk:** a flat discount makes the bot fold to every big bet, bluffs included, so an
  aggressive bot can push it around. Check that the result against `maniac` doesn't get worse:

  ```bash
  python -m sim.run_match --lineup legacy,maniac --matches 50
  ```

- **Full fix:** simulate against weighted opponent hands that narrow with each bet, and track
  how aggressive each opponent is. That's what this repo does (`ranges.py`, `tracker.py`,
  `strategy.opponent_tops`).
- **Untested:** we haven't measured how much of the gap the quick fix closes. Run the test above.

### 2. Fix preflop play (L3 + L7, about −55,800 chips)

The second-biggest leak. It comes from two habits:

- **Limping and calling with junk (L3, −32,302).** Against random hands almost any two cards
  beat the price of calling the blind, so the bot plays 72o, T2o and Q3s. Fix: fold hands
  outside a starting-hand range. Even a simple chart, like `nit.is_premium` in the team's
  `testing/strategies`, widened by seat position, is better than the equity check preflop.
- **Rarely raising first (L7, −23,482).** Preflop the big blind counts as a bet, so
  `choose_action` raises only when random-hand equity is above 0.60 and beats the pot odds by
  5%. Few hands reach that except heads-up, so the bot usually limps and gives the big blind a
  free flop. Fix: when no one has raised yet, raise to about 3× the big blind with your opening
  range (2.5× heads-up), and fold the rest.
- **Short stacks:** with 12 big blinds or fewer, go all-in or fold instead of calling small raises.

### 3. Stop raise wars with medium hands (L2, −17,565 chips)

- **Cause:** `choose_action` raises whenever equity is above 0.60, and when re-raised it runs
  the same check again, so it keeps re-raising.
- **Fix:** raise only with clearly strong hands (about 0.80 equity once fix 1 is in). Allow at
  most one re-raise per street unless the hand is near the nuts. Once a raise would put in 45%
  of your stack, go all-in rather than leave yourself a small stack you'll have to call off.

### 4. Bet strong hands (L5, −2,206 chips)

Small, but it's free value. The bot only bets above 0.70 equity when checked to. Bet about
60% to 75% of the pot with strong hands, and continuation-bet the flop sometimes after raising
preflop.

### 5. Robustness fixes (no chips in the simulator, but they protect you on the real server)

The simulator showed **no illegal actions** from the original bot, so there's no illegal raise
to fix. These are the real plumbing problems:

- **Rejected actions:** in `bot/client.py`, a rejected action leaves the bot waiting until the
  server times it out. Send a safe action straight away: check if checking is free, otherwise
  fold.
- **Time limit:** the 10 s budget is checked only *after* all simulations finish, so it can't
  stop a slow run. Check the clock inside the simulation loop, and convert cards to treys
  format once rather than calling `Card.new()` in every simulation.
- **Reconnect:** add a reconnect loop with backoff in case the connection drops.
- **Duplicate check:** the duplicate-message signature ignores pot and stack. A missed turn is
  unlikely, because `pending` resets when the server confirms the action, but adding pot and
  stack makes it safe even if a confirmation is lost.
- **Package file:** rename `bot/init.py` to `bot/__init__.py`.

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
reports/            saved output of the 100-match test against the original bot
tests/              regressions for the hands that busted us, plus legality and engine tests
```

## Tuning

`Config` in `holdem_bot/strategy.py` holds the simulation counts and time limit. The
thresholds are named constants in `Brain._preflop` and `Brain._postflop`. After any change,
run `python -m sim.run_match` and `python tools/replay_log.py ...` to check that it still
beats the old bot and still folds the hands that busted us.
