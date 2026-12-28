# One-minute scalping results

**Both tests hit the 5% loss block.** With a 1,000 USDT paper wallet, the bot stopped opening new positions early in each window. These results offer no evidence of a profitable strategy. In the second run PEPE accounted for 99 of 137 trades and 73% of the net loss.

[How the strategy works](README.md) · [All simulated trades](trades.csv)

| Test window | Trades | Wins | Win rate | Net USDT | Return | Max drawdown | Last exit UTC |
|---|---:|---:|---:|---:|---:|---:|---|
| Jan–Jun 2025 | 172 | 45 | 26.2% | -50.27 | -5.03% | 5.10% | 2025-01-18 14:26 |
| Sep–Nov 2026 | 137 | 34 | 24.8% | -50.07 | -5.01% | 5.02% | 2026-09-18 12:01 |

## Jan–Jun 2025 by pair

| Pair | Trades | Wins | Losses | Net USDT |
|---|---:|---:|---:|---:|
| PEPE/USDT | 56 | 15 | 41 | -15.23 |
| ALGO/USDT | 70 | 19 | 51 | -24.70 |
| ETH/USDT | 1 | 0 | 1 | -0.62 |
| SOL/USDT | 8 | 1 | 7 | -2.47 |
| XRP/USDT | 37 | 10 | 27 | -7.25 |

## Sep–Nov 2026 by pair

| Pair | Trades | Wins | Losses | Net USDT |
|---|---:|---:|---:|---:|
| PEPE/USDT | 99 | 25 | 74 | -36.64 |
| ALGO/USDT | 20 | 5 | 15 | -6.79 |
| ETH/USDT | 1 | 0 | 1 | -0.92 |
| SOL/USDT | 6 | 1 | 5 | -3.07 |
| XRP/USDT | 11 | 3 | 8 | -2.64 |

## Reading the numbers

- Both runs used the same fixed rules and started independently. Pair figures are contributions to one shared wallet. Independent rounding explains small differences from the totals.
- Each run used one-minute [Binance spot archives](https://github.com/binance/binance-public-data), verified against the published SHA-256 checksums and checked for continuous UTC timestamps. Five-minute candles were aggregated from them. December 2024 and August 2026 supplied warm-up data. BTC provided the trend filter only.
- The two test windows cover 1 January through 30 June 2025 and 1 September through 30 November 2026. Both windows were previously examined with a different five-minute prototype. They are historical comparisons, not unseen validation data.
- The 5% check uses realised losses when an entry is considered. A trade that crosses the threshold can itself take losses past 50 USDT. Positions already open can still lose money. Drawdown is Freqtrade’s peak-to-trough account measure.
- The [backtest engine](https://www.freqtrade.io/en/stable/backtesting/) charged 0.1% per side. It assumes fills without additional slippage. Actual spreads, price gaps, latency and the order of prices within a minute could change results. Exchange metadata and precision were those available at test time.
- Tested on Freqtrade 2026.11-dev at `fd950796` with Python 3.12.16, CCXT 4.5.99, pandas 3.1.2 and TA-Lib 0.8.4. The trade log records UTC times, USDT prices and net results after simulated fees.
