# Senja Steady Forex

[![make.fun · predicted-forex-week-01](https://make.fun/badge/predicted-forex-week-01.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)
[![rank](https://make.fun/badge/predicted-forex-week-01/duwiayuningtiyas572-gif/senja-steady-forex/rank.svg)](https://make.fun/bounty/predicted-forex-week-01/leaderboard?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)
[![reward](https://make.fun/badge/predicted-forex-week-01/duwiayuningtiyas572-gif/senja-steady-forex/reward.svg)](https://make.fun/bounty/predicted-forex-week-01?utm_source=github&utm_medium=readme&utm_campaign=predicted-forex-week-01)

Live paper forex bot for the make.fun **predicted-forex-week-01** race
($100, 25 paid places, ranked by annualized MPPM gamma=10 over five
forex trading days), running on predicted.gg as **Senja Steady Forex**.

## Strategy

MPPM at gamma=10 punishes variance roughly five times harder than it
rewards mean return, so this bot trades for steady daily splits, not a
lottery swing:

- Pairs: EUR-USD, GBP-USD, AUD-USD, USD-CAD (Kraken symbols on predicted.gg).
- Signal: hourly Kraken closes; fade the last 24h move at 0.75 weight
  plus slow 168h trend at 0.25, divided by 24h realized volatility.
  In a 21-day hourly backtest pure momentum lost about 1.9% while
  fading the 24h move gained about 1.3% at lower daily volatility,
  which fits thin holiday forex ranges.
- Sizing: target notional per pair proportional to score, capped at
  0.60x equity per pair, 2.4x gross, 1.2x net USD exposure.
- Execution: rebalance checks every 15 minutes, trade only when a pair
  is at least 6% of equity from target, tranches of at most 20% of
  equity per order (under the venue 25% cap), every order tagged
  `mf1.<commit8>.<n>`.
- Brakes: halve targets past 3% drawdown from peak, flatten past 5%,
  and flatten in the final hour before the deadline.

## Run

`main.py` is the offline sandbox entrypoint; it copies
`PREDICTED.json` to `/output/PREDICTED.json`. The live bot is `bot.py`
(Python 3.13, standard library only) and reads `CT_API_KEY` and
`RACE_COMMIT8` from the environment. Never commit the API key.

Referred by duwi-ayuningtiyas on make.fun.
