"""Petir Perps Lockstep strategy core (stdlib only, pure functions).

One named mechanism, three agreeing lenses on the same seven-perp universe:
  1. Cross-sectional 7-day momentum: long the two strongest, short the two weakest.
  2. Volatility-scaled 14-day trend: each coin sized by trend strength over its
     own 20-day volatility, so a quiet trend counts as much as a loud one.
  3. 5/20-day moving-average regime: long above, short below.
The three weight vectors are averaged and scaled to a gross target. Averaging
is the point: a coin only gets real size when independent lenses agree, which
keeps any single false breakout from owning the book.

MPPM(gamma=10) over eight UTC day splits punishes one bad day far more than it
rewards one good day, so the live bot wraps this signal in daily locks
(loss cut, profit lock, trailing give-back) in bot.py. Backtest summary and
method are in README.md; backtest.py reproduces it from public daily candles.
"""
from __future__ import annotations

import math
import statistics

SYMBOLS = ["BTC", "ETH", "SOL", "HYPE", "NEAR", "XRP", "ZEC"]
PERP = {s: f"{s}-PERP.HYPERLIQUID" for s in SYMBOLS}
GROSS_TARGET = 1.20       # sum |weight| target, fraction of equity
GROSS_CAP = 1.40
NET_CAP = 1.00
PER_SYMBOL_CAP = 0.45
CHUNK_FRAC = 0.09         # one order opens/adds at most 9% of equity (venue cap 25%)
REBALANCE_BAND = 0.012    # ignore target deltas under 1.2% of equity


def _mom(closes: list[float], lookback: int) -> float:
    if len(closes) <= lookback or closes[-1 - lookback] <= 0:
        return 0.0
    return closes[-1] / closes[-1 - lookback] - 1.0


def xs_momentum(closes: dict[str, list[float]], lookback: int = 7, top: int = 2) -> dict[str, float]:
    ranked = sorted(SYMBOLS, key=lambda s: _mom(closes[s], lookback), reverse=True)
    w = {s: 0.0 for s in SYMBOLS}
    for s in ranked[:top]:
        w[s] = 1.0 / (2 * top)
    for s in ranked[-top:]:
        w[s] = -1.0 / (2 * top)
    return w


def vol_trend(closes: dict[str, list[float]], lookback: int = 14) -> dict[str, float]:
    raw: dict[str, float] = {}
    for s in SYMBOLS:
        c = closes[s]
        rets = [c[i] / c[i - 1] - 1.0 for i in range(max(1, len(c) - 20), len(c))]
        vol = statistics.pstdev(rets) if len(rets) > 2 else 0.03
        vol = max(vol, 0.005)
        raw[s] = max(-0.9, min(0.9, (_mom(c, lookback) / vol) * 0.25))
    total = sum(abs(v) for v in raw.values())
    if total <= 0:
        return {s: 0.0 for s in SYMBOLS}
    return {s: v / total for s, v in raw.items()}


def ma_regime(closes: dict[str, list[float]], fast: int = 5, slow: int = 20) -> dict[str, float]:
    w: dict[str, float] = {}
    for s in SYMBOLS:
        c = closes[s]
        if len(c) < slow:
            w[s] = 0.0
            continue
        fa = sum(c[-fast:]) / fast
        sl = sum(c[-slow:]) / slow
        w[s] = (1.0 / len(SYMBOLS)) * (1.0 if fa > sl else -1.0)
    return w


def compute_weights(closes: dict[str, list[float]], gross_target: float = GROSS_TARGET) -> dict[str, float]:
    """Blend the three lenses; cap per-symbol, gross and net exposure."""
    parts = [xs_momentum(closes), vol_trend(closes), ma_regime(closes)]
    w = {s: sum(p[s] for p in parts) / len(parts) * gross_target for s in SYMBOLS}
    w = {s: max(-PER_SYMBOL_CAP, min(PER_SYMBOL_CAP, v)) for s, v in w.items()}
    gross = sum(abs(v) for v in w.values())
    if gross > GROSS_CAP:
        w = {s: v * GROSS_CAP / gross for s, v in w.items()}
    net = sum(w.values())
    if abs(net) > NET_CAP:
        shift = (abs(net) - NET_CAP) / len(SYMBOLS)
        sign = 1.0 if net > 0 else -1.0
        w = {s: v - sign * shift for s, v in w.items()}
    return w


def lock_decision(day_start: float, peak: float, equity: float) -> str | None:
    """Daily MPPM locks. Returns a reason to flatten and sit out the UTC day."""
    if day_start <= 0 or equity <= 0:
        return None
    if equity <= day_start * 0.985:
        return "daily loss cut -1.5%"
    if equity >= day_start * 1.020:
        return "daily profit lock +2.0%"
    gain = peak - day_start
    if gain >= day_start * 0.008 and equity <= day_start + gain * 0.5:
        return "trailing give-back 50% of day peak"
    return None


def chunk_orders(delta_notional: float, equity: float) -> list[float]:
    """Split a target delta into signed chunks of at most CHUNK_FRAC of equity."""
    if equity <= 0 or not math.isfinite(delta_notional) or delta_notional == 0:
        return []
    cap = CHUNK_FRAC * equity
    chunks: list[float] = []
    remaining = delta_notional
    while abs(remaining) > cap:
        chunks.append(math.copysign(cap, remaining))
        remaining -= chunks[-1]
    if abs(remaining) > 1.0:
        chunks.append(remaining)
    return chunks
