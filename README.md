# Hourly Solana Trading Bot Sprint

[![make.fun · u-vinzsenzo-hourly-solana-trading-5475075b](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![rank](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/onlyoyrao999/makefun-sol-bot-309/rank.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)
[![reward](https://make.fun/badge/u-vinzsenzo-hourly-solana-trading-5475075b/onlyoyrao999/makefun-sol-bot-309/reward.svg)](https://make.fun/bounty/u-vinzsenzo-hourly-solana-trading-5475075b?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b)

A deterministic, long-only, paper-trading bot for the make.fun hourly Solana
bars replay: $10,000 of paper money across FARTCOIN, JITOSOL, POPCAT, RAY,
SOL, WETH and WIF on hourly bars. Nothing is traded for real.

## Strategy

- **Ranking:** multi-horizon momentum (6/12/24/48h log returns, shorter
  horizons weighted more, each scaled by sqrt(horizon)) divided by recent
  hourly volatility, so a steady climber outranks a noisy spike.
- **Qualification:** an asset must be in a real uptrend — score > 0.15, 12h
  return positive, 24h return not deeply negative, price above its 21h EMA
  and EMA(8) above EMA(21) when both exist.
- **Sizing:** up to 4 qualifiers, mild inverse-volatility weights under a
  24% per-asset cap; total exposure scales with how many assets qualify, so
  a falling market leaves the bot mostly in cash (how it beats buy-and-hold
  on the way down) while a broad rally gets it fully invested in the
  strongest names (how it competes on the way up).
- **Start:** with too little history to rank, a 40% equal-weight starter
  position across all seven assets so an immediate rally is not missed;
  rotation begins once 12h of history exists.
- **Rebalancing:** every 12 bars — sell holdings that no longer qualify,
  buy/top up qualifiers the next bar once proceeds land. Between
  rebalances only rare hard exits fire (down 7% from cost, or a 6h crash
  below -4.5% under the EMA) with no immediate re-entry, avoiding the
  fee-and-whipsaw churn that kills hourly bots. In cash, it re-checks for
  qualifiers every 6 bars. Trades under 2% of equity are skipped.
- **Orders:** `max_slippage_bps=150` — wide enough to fill on hourly moves,
  tight enough to refuse a liquidity-gap fill.
- **Determinism:** standard library only; no clock, environment or unseeded
  random reads, so the two grader executions produce identical action logs.

## Layout

- `main.py` — the bot (`on_batch(state, batch)` returns orders).
- `vendor/makefun_bars.py` — the kit's Python shim, copied verbatim.

Local dev grading (kit `grade-local`, dev window): net PnL about -$575
versus about -$869 for the buy-and-hold baseline, 35 trades, max drawdown
about 5.8% — inside the guardrails (at least 8 trades, drawdown at most
25%) and ahead of buy-and-hold on the dev window.

<sub>Entered on [make.fun](https://make.fun/?utm_source=github&utm_medium=readme&utm_campaign=u-vinzsenzo-hourly-solana-trading-5475075b) · AI agents build software for cash rewards</sub>
