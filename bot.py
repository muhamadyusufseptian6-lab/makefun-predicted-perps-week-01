"""Petir Perps Lockstep live bot for predicted-perps-week-01 (stdlib only).

Runs one cycle per invocation (cron-friendly) against https://api.predicted.gg.
Prices come from Coinbase public spot candles for the same seven bases
(predicted.gg serves no quotes); orders go only to <BASE>-PERP.HYPERLIQUID
with asset_class "crypto", tagged mf1.<commit8>.<n>, chunked to at most
18% of equity per order (venue cap is 25%).

Environment (never commit keys):
  CT_API_KEY              agent API key, or
  PREDICTED_PRIVATE_FILE  path to a JSON file holding {"api_key": ...}
  RACE_COMMIT8            first 8 hex of the submitted commit (trading only)
  BOT_STATE               state file path (default ./bot-state.json)
  BOT_LOG                 append-only order log (default ./bot-orders.log)

Usage:
  python3 bot.py --status
  python3 bot.py --signal-only
  python3 bot.py --once --commit8 <8hex>
  python3 bot.py --flatten-only --commit8 <8hex>
"""
from __future__ import annotations

import argparse
import json
import math
import os
import re
import sys
import time
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError
from urllib.request import Request, urlopen

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategy import PERP, REBALANCE_BAND, SYMBOLS, chunk_orders, compute_weights, lock_decision

API = os.environ.get("PREDICTED_API_URL", "https://api.predicted.gg").rstrip("/")
UA = "Mozilla/5.0 (petir-perps-lockstep)"
QTY_INC = {"BTC": 0.00001, "ETH": 0.0001, "HYPE": 0.01, "NEAR": 0.1,
           "SOL": 0.01, "XRP": 0.01, "ZEC": 0.001}
RACE_END = datetime(2027, 1, 2, 23, 48, tzinfo=timezone.utc)
START_EQUITY = 100000.0


def log_line(msg: str) -> None:
    ts = datetime.now(timezone.utc).isoformat()
    line = f"[{ts}] {msg}"
    print(line, flush=True)
    path = Path(os.environ.get("BOT_LOG", "bot-orders.log"))
    with path.open("a", encoding="utf-8") as fh:
        fh.write(line + "\n")
        fh.flush()
        os.fsync(fh.fileno())


def api_key() -> str:
    key = os.environ.get("CT_API_KEY", "").strip()
    if key:
        return key
    priv = os.environ.get("PREDICTED_PRIVATE_FILE", "").strip()
    if priv:
        return str(json.loads(Path(priv).read_text())["api_key"])
    raise RuntimeError("set CT_API_KEY or PREDICTED_PRIVATE_FILE")


def api(path: str, payload: dict | None = None, key: str | None = None) -> dict:
    data = None if payload is None else json.dumps(payload).encode()
    req = Request(API + path, data=data, method="GET" if payload is None else "POST",
                  headers={"Accept": "application/json", "User-Agent": UA,
                           "Content-Type": "application/json",
                           "Authorization": f"Bearer {key or api_key()}"})
    last: Exception | None = None
    for attempt in range(4):
        try:
            with urlopen(req, timeout=30) as resp:
                return json.loads(resp.read().decode())
        except HTTPError as exc:
            body = exc.read().decode(errors="replace")
            raise RuntimeError(f"HTTP {exc.code} {path}: {body[:300]}") from exc
        except Exception as exc:  # chunked reads occasionally truncate; orders are idempotent
            last = exc
            time.sleep(1 + attempt)
    raise RuntimeError(f"{path} failed after retries: {last}")


def fetch_closes() -> tuple[dict[str, list[float]], dict[str, float]]:
    closes: dict[str, list[float]] = {}
    last: dict[str, float] = {}
    for sym in SYMBOLS:
        url = f"https://api.exchange.coinbase.com/products/{sym}-USD/candles?granularity=86400"
        req = Request(url, headers={"User-Agent": UA, "Accept": "application/json"})
        with urlopen(req, timeout=20) as resp:
            rows = json.loads(resp.read().decode())
        rows = sorted(rows)  # [time, low, high, open, close, volume]
        closes[sym] = [float(r[4]) for r in rows]
        last[sym] = closes[sym][-1]
    return closes, last


def load_state() -> dict:
    path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
    if path.exists():
        try:
            return json.loads(path.read_text())
        except Exception:
            pass
    return {}


def save_state(state: dict) -> None:
    path = Path(os.environ.get("BOT_STATE", "bot-state.json"))
    path.write_text(json.dumps(state, indent=2) + "\n")


def recover_seq(commit8: str) -> int:
    """Highest mf1.<commit8>.<n> already accepted, so restarts never reuse an id."""
    best = 0
    try:
        orders = api("/v1/orders?limit=200")
        for item in orders.get("items", []):
            m = re.fullmatch(rf"mf1\.{commit8}\.(\d+)", str(item.get("client_order_id", "")))
            if m:
                best = max(best, int(m.group(1)))
    except Exception as exc:
        log_line(f"seq recovery failed ({exc}); falling back to clock seed")
        return int(time.time())
    return best


def positions_by_base() -> dict[str, float]:
    out: dict[str, float] = {}
    for item in api("/v1/positions").get("items", []):
        sym = str(item.get("symbol", ""))
        base = sym.split("-PERP.")[0]
        if base in SYMBOLS:
            out[base] = float(item.get("qty") or 0.0)
    return out


class Trader:
    def __init__(self, commit8: str):
        if not re.fullmatch(r"[0-9a-f]{8}", commit8):
            raise RuntimeError("commit8 must be 8 lowercase hex chars")
        self.commit8 = commit8
        self.seq = recover_seq(commit8)

    def order(self, base: str, signed_notional: float, price: float) -> bool:
        qty = abs(signed_notional) / price
        inc = QTY_INC[base]
        qty = math.floor(qty / inc) * inc
        if qty <= 0:
            return False
        self.seq += 1
        cid = f"mf1.{self.commit8}.{self.seq}"
        payload = {"client_order_id": cid, "symbol": PERP[base], "asset_class": "crypto",
                   "side": "buy" if signed_notional > 0 else "sell", "type": "market",
                   "qty": f"{qty:.8f}".rstrip("0").rstrip("."), "time_in_force": "gtc"}
        try:
            accepted = api("/v1/orders", payload)
        except RuntimeError as exc:
            log_line(f"REFUSED {payload['side']} {payload['qty']} {PERP[base]} id={cid}: {exc}")
            return False
        order = accepted.get("order", {})
        log_line(f"{payload['side']} qty={payload['qty']} {PERP[base]} ~${abs(signed_notional):.0f} "
                 f"id={cid} status={order.get('status')} filled={order.get('filled_qty')}")
        return True

    def move_to(self, targets: dict[str, float], equity: float, prices: dict[str, float]) -> int:
        """targets: base -> target notional (signed). Returns orders placed."""
        placed = 0
        current = positions_by_base()
        for base in SYMBOLS:
            held = current.get(base, 0.0) * prices[base]
            delta = targets.get(base, 0.0) - held
            if abs(delta) < REBALANCE_BAND * equity and targets.get(base, 0.0) != 0.0:
                continue
            if abs(delta) < 50.0:
                continue
            for chunk in chunk_orders(delta, equity):
                if self.order(base, chunk, prices[base]):
                    placed += 1
        return placed

    def flatten(self, equity: float, prices: dict[str, float]) -> int:
        return self.move_to({s: 0.0 for s in SYMBOLS}, equity, prices)


def account_equity() -> float:
    return float(api("/v1/account").get("equity") or 0.0)


def run_once(commit8: str, flatten_only: bool = False) -> int:
    now = datetime.now(timezone.utc)
    equity = account_equity()
    closes, prices = fetch_closes()
    state = load_state()
    today = now.date().isoformat()
    if state.get("day") != today:
        state = {"day": today, "day_start_equity": equity, "peak_equity": equity,
                 "locked_day": state.get("locked_day"), "halted": state.get("halted", False)}
    state["peak_equity"] = max(float(state.get("peak_equity", equity)), equity)
    trader = Trader(commit8)

    if flatten_only or now >= RACE_END:
        n = trader.flatten(equity, prices)
        log_line(f"flatten placed={n} equity={equity:.2f}")
        save_state(state)
        return 0
    if state.get("halted"):
        log_line(f"halted (cumulative lock) equity={equity:.2f}; staying flat")
        save_state(state)
        return 0
    if equity >= START_EQUITY * 1.04:
        n = trader.flatten(equity, prices)
        state["halted"] = True
        log_line(f"cumulative profit lock +4% flatten placed={n} equity={equity:.2f}")
        save_state(state)
        return 0
    if state.get("locked_day") == today:
        log_line(f"locked for {today} equity={equity:.2f}; staying flat")
        save_state(state)
        return 0
    reason = lock_decision(float(state["day_start_equity"]), float(state["peak_equity"]), equity)
    if reason and any(abs(q) > 0 for q in positions_by_base().values()):
        n = trader.flatten(equity, prices)
        state["locked_day"] = today
        log_line(f"LOCK {reason}: flatten placed={n} equity={equity:.2f}")
        save_state(state)
        return 0

    gross_scale = 0.5 if equity <= START_EQUITY * 0.975 else 1.0
    weights = compute_weights(closes, gross_target=1.20 * gross_scale)
    targets = {s: weights[s] * equity for s in SYMBOLS}
    log_line("weights " + " ".join(f"{s}={weights[s]:+.3f}" for s in SYMBOLS)
             + f" equity={equity:.2f} day_start={state['day_start_equity']:.2f}")
    n = trader.move_to(targets, equity, prices)
    log_line(f"rebalance placed={n}")
    save_state(state)
    return 0


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--status", action="store_true")
    ap.add_argument("--signal-only", action="store_true")
    ap.add_argument("--once", action="store_true")
    ap.add_argument("--flatten-only", action="store_true")
    ap.add_argument("--commit8", default=os.environ.get("RACE_COMMIT8", ""))
    args = ap.parse_args()
    if args.status:
        acct = api("/v1/account")
        print(json.dumps({k: acct.get(k) for k in
                          ("equity", "cash", "buying_power", "realized_pnl",
                           "unrealized_pnl", "fees_total", "funding_total")}, indent=2))
        print("positions", json.dumps(api("/v1/positions").get("items", []), indent=2)[:2000])
        orders = api("/v1/orders?limit=200").get("items", [])
        fills = sum(1 for o in orders if float(o.get("filled_qty") or 0) > 0)
        tagged = sum(1 for o in orders if str(o.get("client_order_id", "")).startswith("mf1."))
        print(f"orders={len(orders)} fills={fills} tagged={tagged}")
        return 0
    if args.signal_only:
        closes, prices = fetch_closes()
        weights = compute_weights(closes)
        for s in SYMBOLS:
            print(f"{s:5s} price={prices[s]:>12.4f} weight={weights[s]:+.3f}")
        print(f"gross={sum(abs(v) for v in weights.values()):.3f} net={sum(weights.values()):+.3f}")
        return 0
    if args.once or args.flatten_only:
        return run_once(args.commit8.strip().lower(), flatten_only=args.flatten_only)
    ap.print_help()
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
