"""Offline tests: python3 -m unittest test_strategy -v"""
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from strategy import (GROSS_CAP, NET_CAP, PER_SYMBOL_CAP, SYMBOLS, chunk_orders,
                      compute_weights, lock_decision)


def fake_closes(trend: dict[str, float]) -> dict[str, list[float]]:
    out = {}
    for s in SYMBOLS:
        price, series = 100.0, []
        for i in range(60):
            price *= 1.0 + trend[s] + (0.004 if i % 2 else -0.003)
            series.append(price)
        out[s] = series
    return out


class StrategyTests(unittest.TestCase):
    def test_weights_bounded(self):
        w = compute_weights(fake_closes({s: 0.01 * (i - 3) for i, s in enumerate(SYMBOLS)}))
        self.assertLessEqual(sum(abs(v) for v in w.values()), GROSS_CAP + 1e-9)
        self.assertLessEqual(abs(sum(w.values())), NET_CAP + 0.05)
        for v in w.values():
            self.assertLessEqual(abs(v), PER_SYMBOL_CAP + 1e-9)

    def test_strongest_long_weakest_short(self):
        trend = {s: -0.01 for s in SYMBOLS}
        trend["ZEC"] = 0.03
        w = compute_weights(fake_closes(trend))
        self.assertGreater(w["ZEC"], 0.1)
        self.assertLess(min(w.values()), 0)

    def test_locks(self):
        self.assertIsNotNone(lock_decision(100000, 100000, 98400))
        self.assertIsNotNone(lock_decision(100000, 102000, 102100))
        self.assertIsNotNone(lock_decision(100000, 101600, 100700))
        self.assertIsNone(lock_decision(100000, 100400, 100200))

    def test_chunks_under_cap(self):
        chunks = chunk_orders(45000, 100000)
        self.assertTrue(all(abs(c) <= 18000 + 1e-9 for c in chunks))
        self.assertAlmostEqual(sum(chunks), 45000, places=6)
        self.assertEqual(chunk_orders(0, 100000), [])

    def test_sandbox_copies_predicted(self):
        here = Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(os.environ, MAKEFUN_OUTPUT_DIR=tmp, MAKEFUN_BOT_DIR=str(here))
            subprocess.run([sys.executable, str(here / "main.py")], check=True, env=env)
            copied = json.loads((Path(tmp) / "PREDICTED.json").read_text())
            self.assertEqual(copied["handle"], "petir-perps-lockstep")
            self.assertRegex(copied["order"]["client_order_id"], r"^mf1:[a-z2-7]{40}$")
            self.assertTrue(copied["receipt"]["signature"])


if __name__ == "__main__":
    unittest.main()
