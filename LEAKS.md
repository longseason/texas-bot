# What's different from the original bot, and where its leaks are

The original bot is the `group-2` bot from CSC4444GroupProject. An unchanged copy is in
`sim/legacy/`. This file lists every way the new bot plays differently, and how to measure
each difference by testing the two bots against each other.

## Measure the leaks

```bash
python -m sim.leak_report --matches 20
```

This plays the original bot against the new one. At every decision the original bot makes, a
shadow copy of the new bot sees the exact same game state and says what it would do. Each
disagreement is labelled with one of the leak IDs below, and the hand is charged with the chips
the original bot won or lost in it.

Other ways to run it:

```bash
python -m sim.leak_report --lineup legacy,new,shark,maniac --matches 20
```

```bash
python -m sim.leak_report --examples 10
```

The first runs the report at a multi-player table. The second prints the 10 worst hands for
each leak.

Example output (12 heads-up matches, seed 11):

```
leak  hands    chips  per hand  lost%  description
L1       68   -10604      -156    85%  Calls a big bet/shove with a weak hand (equity vs random hands)
L3      106    -4828       -46    58%  Limps or calls preflop with junk
L2       25    -1953       -78    44%  Raises / re-raises a medium hand (raise war)
L7       76    -1872       -25    41%  Doesn't open-raise preflop (limps/checks a playable hand)
L5       25      342        14    24%  Passive with a strong hand (checks/calls instead of betting)
L6        4     1345       336     0%  Bets/raises where the new bot checks (thin or bluff bet)
```

How to read it:
- A negative `chips` value means the original bot lost chips in hands where it played differently.
- A leak at the top of the list is costing chips.
- A positive row means the original bot's choice worked out in those hands. That doesn't make
  it a leak, and it may point to a spot where the new bot is too cautious. In this run that is
  L5 (passive with a strong hand) and L6 (bets where the new bot checks).
- Small runs are noisy. In the 100-match run (results in the README and in `reports/`), every
  leak came out negative, including L5 and L6.
- A hand with two leaks counts towards both rows.

To check the real tournament log instead of simulated games:

```bash
python tools/replay_log.py match_data_2.jsonl group-2
```

This prints every logged decision where the new bot would have acted differently.

## The differences, by leak

### L1: Calling big bets and all-ins with weak hands (the biggest leak)
- **Original:** `equity.py` simulated opponents holding random cards, then called whenever
  equity was above `to_call / (pot + to_call)`. A random hand rarely has two pair or better,
  so king-high showed about 43% equity against a turn all-in.
- **New:** each opponent gets a hand range (`ranges.py`) that narrows according to what they
  did. A preflop raiser is assumed to hold roughly the top 22% of hands, and a 3-bettor the
  top 9%. After the flop, each bet keeps the top 28% to 62% of hands on that board, depending
  on bet size. An all-in keeps at most the top 25%. Equity is calculated against those ranges
  (`strategy.opponent_tops`).
- **Also new:** extra margin before calling when more betting is still to come (+2%) and when
  the call risks more than half the stack (+3%).
- **In the real log:** hands 17, 58 and 61 lost about 4,000 chips together.

### L2: Raise wars with medium hands
- **Original:** raised whenever equity was above 0.60 (against random hands). When re-raised,
  it ran the same check again and kept going.
- **New:** value raises need 0.80 equity against the opponent's range heads-up, or 0.66
  multiway. There is also a cap on raises per street, and once a raise would commit 45% of
  the stack the bot goes all-in rather than make a smaller raise it would have to call off later.
- **In the real log:** hand 50 raised to 490 with bottom pair, then called a 1,363 all-in.

### L3: Limping and calling preflop with junk
- **Original:** preflop it used the same equity check as later streets. Against random hands,
  almost any two cards beat the price of the small blind, so it called with T3o, 63o, 95o and 53o.
- **New:** `preflop_table.py` ranks all 169 starting hands. The bot folds anything outside its
  range for the seat, and calls raises only when equity against the raiser's range is good enough.

### L4: Folds a hand the new bot continues with (L4b: chasing small bets)
- Mostly preflop folds of hands the new bot would open with (see L7). L4b is the opposite:
  calling small bets with hands that have nothing.

### L5: Passive with a strong hand
- **Original:** bet only above 0.70 equity when checked to, against random hands.
- **New:** value-bets above 0.62 equity heads-up (0.48 against two opponents, 0.40 against more),
  sizing 60% to 75% of the pot. It also continuation-bets the flop about 55% of the time after
  raising preflop.
- This row is often positive. That is useful to know: it may mean the new bot bets too thinly.

### L6: Bets or raises where the new bot checks
- Thin value bets or bluffs by the original bot. These are rare.

### L7: Never open-raising preflop
- **Original:** rarely raised first. It raised only above 0.60 random-hand equity, which few
  hands reach except heads-up, so it usually limped and let the big blind see a free flop.
- **New:** open-raises by seat, from the top 13% of hands with 6 or more players still to act
  up to the top 40% from the button, and 62% heads-up. The raise is 3 BB (2.5 BB heads-up)
  plus 1 BB per limper. With 12 BB or less it goes all-in or folds.

## Changes that aren't strategy (they don't appear in the leak report)

| Original | New |
|---|---|
| Time budget checked *after* all 3,000 simulations | Monte Carlo stops at a deadline; a 10-way pot takes about 0.3 s |
| `Card.new()` called inside every simulation | Cards converted to treys format once (`cards.TREYS`) |
| A rejected action left the bot waiting until timeout | Sends a safe check or fold straight away (`Bot.on_rejected`) |
| No reconnect | Reconnects with backoff |
| Duplicate-broadcast check ignored pot and stack | Full turn signature, tested |
| Log line printed the previous turn's `equity` | Each decision logs its own equity and reason |
| `bot/init.py` (not a package marker) | `holdem_bot/__init__.py` |
| No opponent memory | `tracker.py`: VPIP, preflop raise rate and aggression per opponent; ranges widen against maniacs |
| Could fold when checking was free | Never folds when it can check |
