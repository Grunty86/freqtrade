# BTC/USDT scalping with liquidity sweeps and inverse fair value gaps

**All three simulations lost money after fees.** Across 308 simulated spot trades, price moves earned 2.85 USDT before 61.36 USDT of estimated fees. The net loss was 58.50 USDT. Only 71 trades (23.1%) were profitable after fees.

[Strategy source](strategies/BTCSweepIFVG.py) · [Trade log](trades.csv) · [Settings](spot.json) · [Automated tests](test_strategy.py)

## Results

Each run started with an independent 1,000 USDT paper wallet and allocated up to 100 USDT to one BTC position at a time. The three periods are separate samples. The summed profit and loss is not a continuous account return.

| Period | Trades | Wins | Win rate | Gross USDT | Fees USDT | Net USDT | Return | Max drawdown |
|---|---:|---:|---:|---:|---:|---:|---:|---:|
| Jan–Jun 2025 | 147 | 36 | 24.5% | +1.72 | 29.27 | -27.55 | -2.75% | 2.75% |
| Jan–Mar 2026 | 92 | 25 | 27.2% | +6.48 | 18.34 | -11.86 | -1.19% | 1.28% |
| Sep–Nov 2026 | 69 | 10 | 14.5% | -5.35 | 13.75 | -19.09 | -1.91% | 2.01% |

The target closed 22 trades, the stop closed 100, and 186 reached the time limit. Before fees, 149 trades exited above their entry price. Fees erased the gain on 78 of those. The September–November sample lost money even before fees. Figures are rounded independently.

## What triggers a trade

This is a long-only, one-minute **spot simulation**. A price wick through a low is a proxy for a possible liquidity sweep. Candles cannot establish which stops or orders were actually present.

1. **Bearish gap.** On three consecutive candles the first low must exceed the third high by at least 0.02% of that high. The middle candle must close down. Keep the most recent gap for ten minutes, discarding it if a candle closes above its upper edge before the sweep.
2. **Sweep.** Price must dip at least 0.01% below the lowest low of the preceding 60 minutes and close back above that level. The gap may form on the sweep candle or earlier. A new low at or below the sweep wick invalidates the pending setup.
3. **Inversion.** A later candle must close above the gap’s upper edge within ten minutes of the sweep. A wick alone does not qualify. The former bearish gap is now a candidate bullish inverse fair value gap (IFVG).
4. **Retest.** Within the next five minutes, the first touch must have a low inside the gap and close back above its upper edge. A failed first touch cancels the setup. A newer qualifying sweep can replace an older setup.
5. **Entry.** Simulate buying at the next minute’s open only if the price is still above the zone. Skip it if the stop would be less than 0.15% or more than 0.75% from the fill.

The stop sits 0.02% below the sweep wick. The price target is twice the distance from entry to stop, before fees. Close after 20 minutes if still open. Wait five minutes after an exit before trading again. The bot blocks new trades once it sees realised losses of at least 5% of the initial wallet at an entry check. This threshold did not trigger in any of the three tests.

## A trade that hit the stop

![One-minute BTC candles on 26 November 2026 showing the sweep, close above the gap, successful retest, entry and stop](example.svg)

At 22:35 UTC, Bitcoin dipped to 60,518.23 below the preceding hour’s 60,533.05 low and closed back above it. The 22:42 candle closed above the 60,594.32–60,608.78 gap. After the 22:43 retest the simulated order filled at 60,620.67. The stop filled at 60,506.13 at 22:55. All times refer to candle opens. This is the most recent stop-loss exit in the log.

## Reproduce the tests

Use Python 3.12 and Git in a Linux terminal. No exchange account, API keys or AI packages are required.

```bash
git clone --branch bitcoin-sweep-ifvg --single-branch https://github.com/Grunty86/freqtrade.git btc-demo
cd btc-demo
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m unittest btc_scalp.test_strategy -v
python -m btc_scalp.run backtest first
python -m btc_scalp.run backtest extra
python -m btc_scalp.run backtest later
```

The commands download [Binance spot data](https://github.com/binance/binance-public-data) for BTC/USDT, verify the monthly archive checksums and check the UTC minute sequence. Each window includes a preceding warm-up month. Use `--cached` after a period to reuse its local candles. Access to public exchange metadata is still required. Freqtrade saves its output under `user_data/btc_scalp/<period>/backtest_results/`.

For a foreground simulation using current public prices, use `python -m btc_scalp.run paper` and press Ctrl+C to stop. It uses a separate local database and explicitly enforces dry-run mode. GitHub stores the files and does not run the bot.

## Assumptions and limits

- The same parameters were used for all periods. The first and last periods had been used to examine a different scalper. The extra January–March 2026 sample was added for this test. The periods omit intervening months.
- The simulation charges 0.1% on each side. It uses [Freqtrade’s candle execution assumptions](https://www.freqtrade.io/en/stable/backtesting/) without extra slippage. Exact intraminute price order, spread, latency and actual fills can differ. Exchange precision and limits reflect metadata available during the tests.
- The log records each gap’s third candle, the sweep, inversion, retest, fill and exit in UTC. Prices are USDT per BTC. The stop and target are structural price levels, with exchange rounding applied to the stop. Freqtrade labels target exits as `roi`.
- Tested with Freqtrade 2026.11-dev at `fd950796`, Python 3.12.16, CCXT 4.5.99 and pandas 3.1.2. The [IFVG terminology](https://www.tmgm.com/eng/academy/trading-academy/inverse-fair-value-gap) describes the chart pattern. The numerical thresholds here are experimental choices.
