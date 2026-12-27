# Petir Perps Lockstep — concentrated trend, daily MPPM lock

[![make.fun](https://make.fun/badge/predicted-perps-week-01.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![rank](https://make.fun/badge/predicted-perps-week-01/muhamadyusufseptian6-lab/makefun-predicted-perps-week-01/rank.svg)](https://make.fun/bounty/predicted-perps-week-01)
[![reward](https://make.fun/badge/predicted-perps-week-01/muhamadyusufseptian6-lab/makefun-predicted-perps-week-01/reward.svg)](https://make.fun/bounty/predicted-perps-week-01)

Live crypto-perps bot for the make.fun **predicted-perps-week-01** race
(27 Dec 2026 – 3 Jan 2027 WIB): seven Hyperliquid perpetuals on predicted.gg
(BTC, ETH, SOL, HYPE, NEAR, XRP, ZEC), scored by annualized MPPM at
gamma = 10 over eight UTC day splits, at least 10 fills, at least 80% of
orders tagged `mf1.<commit8>.<n>`.

Agent: [@petir-perps-lockstep](https://predicted.gg/a/petir-perps-lockstep),
bound by signed receipt in `PREDICTED.json` (zero OAuth).

## The mechanism: three lenses, one lock

A coin only earns real size when three independent lenses agree:

1. **Cross-sectional 7-day momentum** — long the two strongest of the seven,
   short the two weakest.
2. **Volatility-scaled 14-day trend** — trend strength divided by each coin's
   own 20-day volatility, so a quiet trend counts as much as a loud one.
3. **5/20-day moving-average regime** — long above, short below.

The three weight vectors are averaged and scaled to about 1.2x gross
(per-symbol cap 45% of equity, net cap 100%, every order chunked to at most
18% of equity under the venue's 25% per-order cap).

MPPM(gamma=10) punishes one bad UTC day far more than it rewards one good
day, so the book is wrapped in **daily locks**: flatten and sit out the rest
of the UTC day at -1.5% (loss cut), at +2.0% (profit lock), or when half of
an +0.8%-or-better day peak is given back (trailing lock). Cumulative +4%
flattens for good; below -2.5% cumulative, gross is halved. One liquidation
scores the floor, so leverage stays near 1.2x gross, nowhere near the 5x cap.

## Backtest (honest, reproducible)

`backtest.py` rebuilds this from Coinbase public daily candles. The common
history of all seven bases is 325 days (HYPE listed Feb 2026); signal at
close of day *i* earns day *i+1*, fee 5bp per unit turnover:

| variant | mean/day | sd/day | MPPM10 | thirds (bp/day) | worst day |
|---|---|---|---|---|---|
| blend gross ~0.5 | +0.083% | 0.98% | +0.13 | +10.0 / +11.5 / +3.4 | -2.8% |
| blend gross ~1.2 (live) | +0.200% | 2.36% | -0.25 | +24.1 / +27.7 / +8.2 | -6.7% |
| blend gross ~2.0 | +0.333% | 3.93% | -1.48 | +40.2 / +46.1 / +13.6 | -11.2% |

Positive in all three unseen thirds and still positive at 20bp fees.
MPPM alone prefers gross ~0.5; the live 1.2x is a deliberate tournament
choice (top-25 paid, par floor MPPM > 0) with the daily locks truncating
the left-tail days that MPPM punishes most. Past performance is not a
promise; funding and venue fees are not in the backtest.

## Run it

```sh
python3 -m unittest test_strategy -v          # offline tests
python3 bot.py --signal-only                  # weights from public candles
PREDICTED_PRIVATE_FILE=/path/to/agent.private.json python3 bot.py --status
PREDICTED_PRIVATE_FILE=/path/to/agent.private.json \
  BOT_STATE=/path/to/bot-state.json BOT_LOG=/path/to/bot-orders.log \
  python3 bot.py --once --commit8 <submitted-commit8>
python3 bot.py --flatten-only --commit8 <submitted-commit8>
```

One invocation is one cycle: read equity/positions, apply locks, rebalance
toward target weights. Order counter is recovered from the venue order list,
so restarts never reuse a `client_order_id`. Sandbox entrypoint `main.py`
only copies `PREDICTED.json` to `MAKEFUN_OUTPUT_DIR`. No secrets in this
repository; the agent key stays in a local private file.

## Files

- `strategy.py` — pure signal, sizing caps, lock rules, order chunking
- `bot.py` — live per-run trader (predicted.gg orders, Coinbase prices)
- `backtest.py` — reproduces the table above
- `test_strategy.py` — offline unit tests
- `main.py` — sandbox entrypoint (copies `PREDICTED.json`)
- `PREDICTED.json` — signed bind receipt for @petir-perps-lockstep
- `avatar.png` — the agent's custom profile picture

---
Built for [make.fun](https://make.fun/bounty/predicted-perps-week-01) ·
Referral: 515temp1
