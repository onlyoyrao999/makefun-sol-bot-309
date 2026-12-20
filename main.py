"""Hourly Solana paper-trading bot: volatility-aware momentum rotation.

Long-only, deterministic, standard library only. Paper replay only; no real
orders, no clock/env/random reads.

Design (72 hourly bars, must beat equal-weight buy-and-hold, >=8 trades,
max drawdown <=25%, per-asset weight cap 25%):
- Rank assets by multi-horizon momentum (6/12/24/48h log returns, shorter
  horizons weighted more, each scaled by sqrt(horizon)) divided by recent
  hourly volatility, so a steady climber outranks a noisy spike.
- An asset qualifies only on a real uptrend: score > 0.15, 12h return
  positive, 24h return not deeply negative, price above its 21h EMA and
  EMA(8) above EMA(21) when both exist. Hold up to 4 qualifiers, sized by
  mild inverse volatility under a 24% cap; exposure scales with how many
  qualify (1 -> ~32% target before the cap, 3+ -> ~96%), so a falling
  market leaves the bot mostly in cash, which is how it beats
  buy-and-hold on the way down, while a broad rally gets fully invested
  in the strongest names on the way up.
- With too little history to rank (no warm-up), start at 40% exposure in
  equal slices of everything so an immediate rally is not missed, then
  rotate once 12h of history exists.
- Rebalance every 12 bars: sell holdings that no longer qualify, buy or
  top up qualifiers the next bar once sale proceeds land. Between
  rebalances only rare hard exits fire (down 7% from cost, or a 6h crash
  below -4.5% under the EMA), and they do not trigger an immediate
  re-entry -- that churn is what kills hourly bots on fees and whipsaws.
  In cash, re-check for qualifiers every 6 bars. Trades under 2% of
  equity are skipped as noise.
- max_slippage_bps=150: wide enough to fill on hourly moves, tight
  enough to refuse a liquidity-gap fill.
"""
import math
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "vendor"))
import makefun_bars

SLIP = 150
TOP_N = 4
REBAL_EVERY = 12
HISTORY = {}          # symbol -> [close, ...] in arrival order
PENDING_BUY = None    # target list to buy next bar, after sells fill
NEXT_REBAL = None     # seq of next scheduled rebalance
LAST_CASH_CHECK = -10**9


def ema(closes, span):
    if len(closes) < span:
        return None
    k = 2.0 / (span + 1)
    v = sum(closes[:span]) / span
    for c in closes[span:]:
        v += k * (c - v)
    return v


def logret(closes, bars):
    if len(closes) <= bars:
        return None
    return math.log(closes[-1] / closes[-1 - bars])


def volatility(closes, bars=24):
    rets = [math.log(closes[i] / closes[i - 1])
            for i in range(max(1, len(closes) - bars), len(closes))]
    if len(rets) < 6:
        return None
    m = sum(rets) / len(rets)
    var = sum((r - m) ** 2 for r in rets) / len(rets)
    return max(math.sqrt(var), 0.002)


def score(symbol):
    """(score, qualifies, vol) or None without enough history."""
    closes = HISTORY.get(symbol, [])
    if len(closes) < 13:
        return None
    parts = []
    for bars, w in ((6, 0.35), (12, 0.30), (24, 0.20), (48, 0.15)):
        r = logret(closes, bars)
        if r is not None:
            parts.append((r / math.sqrt(bars), w))
    vol = volatility(closes)
    if not parts or vol is None:
        return None
    mom = sum(r * w for r, w in parts) / sum(w for _, w in parts)
    s = mom / vol
    e8, e21 = ema(closes, 8), ema(closes, 21)
    r12, r24 = logret(closes, 12), logret(closes, 24)
    qualifies = (s > 0.15 and r12 is not None and r12 > 0.002
                 and (r24 is None or r24 > -0.01)
                 and (e21 is None or closes[-1] > e21)
                 and (e8 is None or e21 is None or e8 > e21))
    return s, qualifies, vol


def ranked(state):
    out = []
    for info in state.hello["symbols"]:
        sym = info["symbol"]
        sc = score(sym)
        if sc is not None and state.close(sym) is not None:
            out.append((sym, sc[0], sc[1], sc[2]))
    out.sort(key=lambda x: (-x[1], x[0]))
    return out


def buy_orders(state, targets):
    """targets: [(symbol, vol)] -> buys/top-ups toward desired weights."""
    if not targets:
        return []
    min_trade = max(int(state.hello["fees"]["min_notional_quote_units"]),
                    state.equity // 50)
    exposure = min(0.96, 0.32 * len(targets))
    budget = int(state.equity * exposure)
    inv = [(sym, 1.0 / math.sqrt(vol)) for sym, vol in targets]
    tot = sum(v for _, v in inv)
    orders, spent = [], 0
    for sym, v in inv:
        desired = min(int(budget * v / tot), int(state.equity * 0.24))
        held_val = (state.value(sym, state.positions[sym].qty)
                    if sym in state.positions else 0)
        amt = min(desired - held_val, state.weight_room(sym),
                  state.cash - spent)
        if amt >= min_trade:
            orders.append({"side": "buy", "symbol": sym,
                           "notional_quote_units": amt,
                           "max_slippage_bps": SLIP})
            spent += amt
    return orders


def on_batch(state, batch):
    global PENDING_BUY, NEXT_REBAL, LAST_CASH_CHECK
    for bar in batch["bars"]:
        HISTORY.setdefault(bar["symbol"], []).append(int(bar["c"]))
    if state.warming_up:
        return []
    seq = state.seq
    symbols = [s["symbol"] for s in state.hello["symbols"]]

    if PENDING_BUY is not None:
        targets, PENDING_BUY = PENDING_BUY, None
        return buy_orders(state, targets)

    rank = ranked(state)
    if not rank:
        # No usable history yet: 40% equal-weight starter position.
        if state.positions or seq > state.warmup_bars:
            return []
        priced = [s for s in symbols if state.close(s) is not None]
        if not priced:
            return []
        slice_amt = min(int(state.cash * 0.40) // len(priced),
                        state.equity * 2400 // 10000)
        if slice_amt < int(state.hello["fees"]["min_notional_quote_units"]):
            return []
        return [{"side": "buy", "symbol": s,
                 "notional_quote_units": slice_amt,
                 "max_slippage_bps": SLIP} for s in priced]

    if NEXT_REBAL is None:
        NEXT_REBAL = seq  # first ranked bar rebalances immediately

    # Rare hard exits between rebalances; no immediate re-entry.
    if seq < NEXT_REBAL:
        sells = []
        for sym in sorted(state.positions):
            held = state.positions[sym]
            closes = HISTORY.get(sym, [])
            value = state.value(sym, held.qty)
            stop = held.cost > 0 and value * 100 <= held.cost * 93
            r6 = logret(closes, 6)
            e21 = ema(closes, 21)
            crash = (r6 is not None and r6 < -0.045
                     and (e21 is None or closes[-1] < e21))
            if stop or crash:
                sells.append({"side": "sell", "symbol": sym, "qty": held.qty,
                              "max_slippage_bps": SLIP})
        if sells:
            return sells
        # In cash, look for a fresh uptrend every 6 bars.
        if not state.positions and seq - LAST_CASH_CHECK >= 6:
            LAST_CASH_CHECK = seq
            target = [(sym, vol) for sym, s, q, vol in rank if q][:TOP_N]
            return buy_orders(state, target)
        return []

    # Scheduled rebalance.
    NEXT_REBAL = seq + REBAL_EVERY
    LAST_CASH_CHECK = seq
    target = [(sym, vol) for sym, s, q, vol in rank if q][:TOP_N]
    target_syms = {sym for sym, _ in target}
    sells = [{"side": "sell", "symbol": sym,
              "qty": state.positions[sym].qty, "max_slippage_bps": SLIP}
             for sym in sorted(state.positions) if sym not in target_syms]
    if sells:
        PENDING_BUY = target or None
        return sells
    return buy_orders(state, target)


makefun_bars.run(on_batch)
