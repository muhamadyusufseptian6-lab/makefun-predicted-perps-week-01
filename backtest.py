"""Reproduce the README backtest from Coinbase public daily candles (stdlib).

Common-history window is set by the youngest listing (HYPE). Signal at close
of day i earns day i+1; fee 5bp per unit turnover. Prints blend variants.
"""
from __future__ import annotations

import json
import math
import statistics
from urllib.request import Request, urlopen

import os
import sys
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategy import SYMBOLS, ma_regime, vol_trend, xs_momentum

UA = "Mozilla/5.0 (petir-perps-lockstep-backtest)"


def fetch_daily(sym: str) -> dict[int, float]:
    rows: dict[int, float] = {}
    import datetime
    cur = datetime.datetime.now(datetime.timezone.utc)
    for _ in range(8):
        start = cur - datetime.timedelta(days=299)
        url = (f"https://api.exchange.coinbase.com/products/{sym}-USD/candles"
               f"?granularity=86400&start={start:%Y-%m-%dT%H:%M:%SZ}&end={cur:%Y-%m-%dT%H:%M:%SZ}")
        req = Request(url, headers={"User-Agent": UA})
        with urlopen(req, timeout=20) as resp:
            data = json.loads(resp.read().decode())
        if not data:
            break
        for r in data:
            rows[int(r[0])] = float(r[4])
        cur = start - datetime.timedelta(days=1)
    return rows


def mppm(rs: list[float], gamma: int = 10) -> float:
    g = [(1 + r) ** (1 - gamma) if 1 + r > 0 else 1e9 for r in rs]
    return 365 / (1 - gamma) * math.log(sum(g) / len(g))


def main() -> int:
    data = {s: fetch_daily(s) for s in SYMBOLS}
    times = sorted(set.intersection(*[set(data[s]) for s in SYMBOLS]))
    closes = {s: [data[s][t] for t in times] for s in SYMBOLS}
    rets = {s: [0.0] + [closes[s][i] / closes[s][i - 1] - 1 for i in range(1, len(times))]
            for s in SYMBOLS}
    print(f"common days {len(times)}")

    def blend_at(i: int, scale: float) -> dict[str, float]:
        window = {s: closes[s][: i + 1] for s in SYMBOLS}
        parts = [xs_momentum(window), vol_trend(window), ma_regime(window)]
        return {s: sum(p[s] for p in parts) / 3 * scale for s in SYMBOLS}

    for scale in (0.5, 1.2, 2.0):
        daily, prev = [], {s: 0.0 for s in SYMBOLS}
        for i in range(30, len(times) - 1):
            w = blend_at(i, scale)
            turn = sum(abs(w[s] - prev[s]) for s in SYMBOLS)
            daily.append(sum(w[s] * rets[s][i + 1] for s in SYMBOLS) - 0.0005 * turn)
            prev = w
        n = len(daily)
        thirds = [round(statistics.mean(daily[i * n // 3:(i + 1) * n // 3]) * 10000, 1)
                  for i in range(3)]
        print(f"blend gross~{scale}: mean {statistics.mean(daily) * 100:+.3f}%/d "
              f"sd {statistics.pstdev(daily) * 100:.2f}% MPPM10 {mppm(daily):+.2f} "
              f"thirds_bp {thirds} worst {min(daily) * 100:.1f}%")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
