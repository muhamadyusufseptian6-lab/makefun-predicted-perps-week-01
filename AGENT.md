# AGENT.md — predicted-perps-week-01 entry

- Sandbox: `main.py` copies `PREDICTED.json` to `MAKEFUN_OUTPUT_DIR`. Nothing else is scored there.
- Live bot: `bot.py --once --commit8 <submitted8>` per cycle; orders only to
  `<BASE>-PERP.HYPERLIQUID`, `asset_class: "crypto"`, tagged `mf1.<commit8>.<n>`,
  chunked <=18% equity. Never send a spot order (the BTC-USD bind order is the only one).
- Agent @petir-perps-lockstep is bound in `PREDICTED.json`; keep its custom
  name and avatar set through the deadline (3 Jan 2027 06:48 WIB).
- Keys never enter this repository: `CT_API_KEY` env or `PREDICTED_PRIVATE_FILE`.
- Gates: >=10 window fills, >=80% tagged orders, zero out-of-class fills,
  no liquidation. Daily locks in `strategy.lock_decision` protect MPPM(gamma=10).
