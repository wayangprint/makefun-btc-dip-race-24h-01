# makefun-btc-dip-race-24h-01 — Dip-Rebound + Fallback BTC Bot

[![make.fun](https://make.fun/badge/btc-race-24h-20261130-0200.svg)](https://make.fun/c/btc-race-24h-20261130-0200)
[![rank](https://make.fun/badge/btc-race-24h-20261130-0200/wayangprint/makefun-btc-dip-race-24h-01/rank.svg)](https://make.fun/c/btc-race-24h-20261130-0200)
[![reward](https://make.fun/badge/btc-race-24h-20261130-0200/wayangprint/makefun-btc-dip-race-24h-01/reward.svg)](https://make.fun/c/btc-race-24h-20261130-0200)

A deterministic Python bot that trades Coinbase Wrapped BTC (cbBTC) against
USDC, one 1-minute bar at a time, in the make.fun competition
**btc-race-24h-20261130-0200** ("Race a BTC trading bot live for 24 hours").
It starts with $1,000 of paper money and speaks the
`agent-fun/bars-replay/v1` protocol through the vendored shim in `vendor/`.

## Strategy — "Dip-Rebound + Fallback"

1. **Entry (dip-rebound):** when flat, if the latest close is at least
   **40 bps below the highest close of the last 60 bars** (including the
   current bar) **and** the close is above its **120-bar EMA**, buy with the
   entire cash balance. One full position, at most one order per batch.
2. **Exit:** when invested, sell the whole position if the move from the
   close of the bar that triggered the buy decision reaches **+80 bps**
   (take profit) or **−80 bps** (stop loss), or the position has been
   held for **240 bars**. The reference is the decision bar's close, not
   the fill price (the fill lands a bar later, ~17 bps above that close
   after slippage and impact); measuring from the fill delays every exit
   enough to lose the edge.
3. **Fallback guardrail:** at scored bar **1200**, if no trade has ever
   filled and the bot is still flat, buy **$100** and hold it to the end of
   the window, so the entry still meets the race guardrail of at least one
   filled trade.

Why this shape: on the frozen 24-hour dev window the market drifted only
+0.15% and every house baseline lost money (buy-and-hold −$2.77). Trend
following whipsawed badly (EMA-cross −$86.30). The only measured edge was
buying a ≥40 bps dip while price stayed above its EMA120 — a backtest of
this exact rule made **+$15.75 over 10 trades with 1.50% max drawdown** on
the dev window, and the same parameters also won on a different 4-hour
window (+$14.94), so the edge is not a single-window fluke.

## Technical notes

- Python 3.13, standard library only; entrypoint `main.py` at the repo root.
- Money arithmetic in integer quote units (1 USDC = 1,000,000 units); the
  EMA is a float used only as a signal threshold.
- `max_slippage_bps` is 500 on every order; warm-up batches are never
  traded on; the exit thresholds are measured from the decision bar's
  close, while the fill price is still recorded from each fill.
- Fully deterministic: no wall clock, no randomness, no environment reads,
  no network. Two runs on the same data produce identical orders.
- `vendor/makefun_bars.py` is a byte-identical copy of the kit SDK shim.

## License

MIT — see `LICENSE`.
