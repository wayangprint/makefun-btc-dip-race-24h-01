"""Dip-Rebound + Fallback bot for btc-race-24h-20261130-0200.

Strategy (see README.md): buy the whole cash pile when the latest close
has dipped at least 40 bps below the highest close of the last 60 bars
while still sitting above its 120-bar EMA, then sell the whole position
when the move from the close of the bar that decided the buy reaches
+80 bps, −80 bps, or the position has been held for 240 bars. The exit
reference is the decision bar's close, not the fill price: the fill lands
a bar later, ~17 bps above that close after slippage and impact, and
measuring from the fill delays every exit enough to lose the edge
(verified: fill-price reference grades −$0.29 on the dev window and fails
the gate; decision-close reference grades ≈ +$15.50 with 10 filled
trades, matching the calibrated simulator's +$15.75 / 10 trades). If no
trade has filled at all by scored bar 1200, buy a small $100 stake and
hold it to the end of the window so the entry still meets the race
guardrail of at least one filled trade.

Pure Python 3.13 standard library, fully deterministic: no wall clock,
no randomness, no environment reads, no network. Money arithmetic is in
integer quote units (1 USDC = 1,000,000 units); the EMA is a float used
only as a signal threshold. The bot speaks agent-fun/bars-replay/v1
through the vendored shim: one hello, then one batch per bar, and exactly
one reply of orders per batch.
"""

import os
import sys
from collections import deque

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))

import makefun_bars

SYMBOL = "CBBTC"

# --- Strategy constants (basis points; 10_000 bps = 100%) ---
DIP_BPS = 40            # entry: close this far below the 60-bar high
LOOKBACK_BARS = 60      # window for the rolling high of closes
EMA_PERIOD = 120        # EMA length for the trend filter
TAKE_PROFIT_BPS = 80    # exit: gain from the decision bar's close
STOP_LOSS_BPS = -80     # exit: loss from the decision bar's close
MAX_HOLD_BARS = 240     # exit: bars held before a time-based sale
FALLBACK_BAR = 1200     # scored-bar index of the fallback buy
FALLBACK_QUOTE_UNITS = 100_000_000  # $100 in quote units
MAX_SLIPPAGE_BPS = 500  # order slippage guard
MIN_NOTIONAL_UNITS = 1_000_000      # $1, the harness minimum buy


class DipReboundBot:
    """Keeps the bar history, the EMA, and the position bookkeeping."""

    def __init__(self):
        self.closes = deque(maxlen=LOOKBACK_BARS)
        self.ema = None
        self.scored_bars = 0       # CBBTC bars seen outside warm-up
        self.filled_trades = 0     # filled orders reported in batches
        self.pending_buy = False   # a buy order is out, awaiting its fill
        self.entry_price = None    # fill price of the open position
        self.entry_ref_close = None  # close of the bar that decided the buy
        self.pending_entry_close = None  # decision close of the buy in flight
        self.entry_bar = None      # scored-bar index when the fill landed
        self.fallback_done = False

    def note_fills(self, batch):
        """Fold this batch's fills into the trade/position bookkeeping."""
        for fill in batch.get("fills", []):
            if fill.get("symbol") != SYMBOL:
                continue
            if fill.get("status") != "filled":
                if fill.get("side") == "buy":
                    self.pending_buy = False
                    self.pending_entry_close = None
                continue
            self.filled_trades += 1
            if fill.get("side") == "buy":
                self.pending_buy = False
                self.entry_price = int(fill["price"])
                self.entry_ref_close = self.pending_entry_close
                self.pending_entry_close = None
                self.entry_bar = self.scored_bars
            elif fill.get("side") == "sell":
                self.entry_price = None
                self.entry_ref_close = None
                self.entry_bar = None

    def observe_bar(self, close):
        """Feed one close into the rolling high and the EMA."""
        self.closes.append(close)
        if self.ema is None:
            self.ema = float(close)
        else:
            alpha = 2.0 / (EMA_PERIOD + 1.0)
            self.ema = alpha * close + (1.0 - alpha) * self.ema

    def dip_signal(self, close):
        """True when the close is a deep-enough dip above the trend."""
        if len(self.closes) < LOOKBACK_BARS or self.ema is None:
            return False
        high = max(self.closes)
        dipped = close * 10_000 <= high * (10_000 - DIP_BPS)
        return dipped and close > self.ema

    def exit_signal(self, close):
        """True when the open position should be sold in full.

        The move is measured from the close of the bar that decided the
        buy, the reference the calibrated simulator uses; the fill price
        sits ~17 bps above that close after slippage and impact.
        """
        if self.entry_ref_close is None or self.entry_bar is None:
            return False
        move_bps = (close - self.entry_ref_close) * 10_000 // self.entry_ref_close
        if move_bps >= TAKE_PROFIT_BPS or move_bps <= STOP_LOSS_BPS:
            return True
        return (self.scored_bars - self.entry_bar) >= MAX_HOLD_BARS


BOT = DipReboundBot()


def on_batch(state, batch):
    """Decide this batch's orders: at most one order per batch."""
    if state.warming_up:
        return []
    BOT.note_fills(batch)

    bar = state.latest.get(SYMBOL)
    if bar is None:
        return []
    close = int(bar["c"])
    BOT.scored_bars += 1
    BOT.observe_bar(close)

    holding = state.positions.get(SYMBOL)
    invested = holding is not None and holding.qty > 0

    # Exit first: a held position leaves on profit, loss, or age.
    if invested and BOT.exit_signal(close):
        return [{
            "side": "sell",
            "symbol": SYMBOL,
            "qty": holding.qty,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]

    # Fallback guardrail: one small buy at bar 1200 if nothing ever filled.
    if (
        not invested
        and not BOT.pending_buy
        and not BOT.fallback_done
        and BOT.filled_trades == 0
        and BOT.scored_bars - 1 == FALLBACK_BAR
        and state.cash >= FALLBACK_QUOTE_UNITS
    ):
        BOT.fallback_done = True
        BOT.pending_buy = True
        BOT.pending_entry_close = close
        return [{
            "side": "buy",
            "symbol": SYMBOL,
            "notional_quote_units": FALLBACK_QUOTE_UNITS,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]

    # Entry: a full-cash dip buy above the 120-bar EMA.
    if (
        not invested
        and not BOT.pending_buy
        and BOT.dip_signal(close)
        and state.cash >= MIN_NOTIONAL_UNITS
    ):
        BOT.pending_buy = True
        BOT.pending_entry_close = close
        return [{
            "side": "buy",
            "symbol": SYMBOL,
            "notional_quote_units": state.cash,
            "max_slippage_bps": MAX_SLIPPAGE_BPS,
        }]

    return []


makefun_bars.run(on_batch)
