# Aggressive spot scalper

A single Freqtrade strategy for ETH, SOL, XRP, PEPE and ALGO against USDT. It uses one-minute entries and completed five-minute candles. BTC/USDT is a filter only.

**Simulation only. Both historical tests lost money.** Read the [backtest report](RESULTS.md) or [inspect the simulated trades](trades.csv) before running it. No exchange login, API keys, leverage or AI packages are needed.

## Try it locally

Run the following commands in a Linux terminal with Git and Python 3.12. If you already have the branch checked out, start with the virtual environment from the repository root.

```bash
git clone --branch aggressive-scalping --single-branch https://github.com/Grunty86/freqtrade.git scalp-demo
cd scalp-demo
python3.12 -m venv .venv
source .venv/bin/activate
python -m pip install -e .
python -m unittest scalping.test_scalp -v
python -m scalping.run backtest later
```

The last command downloads public Binance candles, checks each archive, prepares the two timeframes and runs the September–November 2026 simulation. Use `python -m scalping.run backtest first` for January–June 2025. Add `--cached` after the period to reuse a complete local download. Results go under `user_data/scalping/<period>/backtest_results/`. Both the archive and exchange metadata endpoints must be reachable.

To watch a paper session with current public prices, run `python -m scalping.run paper`. Press **Ctrl+C** to stop. The runner passes `--dry-run`, isolates its database under `user_data/scalping/paper/` and ignores other bots’ exchange settings. The strategy rejects live mode. GitHub stores the code and does not keep a bot running.

Telegram is disabled. For optional alerts, set the local environment variables `FREQTRADE__TELEGRAM__ENABLED` to `true`, `FREQTRADE__TELEGRAM__TOKEN` and `FREQTRADE__TELEGRAM__CHAT_ID` only for the paper session. Keep credentials out of this public repository. See the [Freqtrade Telegram guide](https://www.freqtrade.io/en/stable/telegram-usage/) for bot controls.

## Entry rules

1. On both the asset and BTC, the last completed five-minute close must be above the 200-period exponential moving average (EMA) and EMA20 above EMA50.
2. The one-minute candle must close up and above the asset’s five-minute EMA50. Five-minute average true range (ATR) must reach 0.4% of price. Volume must reach 1.5 times the preceding 20-minute mean, RSI must be between 42 and 68 and the MACD histogram must rise.
3. Enter after price crosses back above the one-minute EMA9 or dips below the preceding 12-minute low and closes back above that low. Reject stale trend data and zero-volume entry bars.

## Exit and sizing rules

| Setting | Behaviour |
|---|---|
| Wallet | 1,000 simulated USDT, three positions at most, 99% tradable balance |
| Size | Target 0.15% of tradable balance at the initial stop including estimated fees. Cap stake at 100 USDT and 10% of tradable balance. Skip orders below the exchange minimum. |
| Initial stop | 1.5 times the five-minute ATR, constrained to 0.6%–1.8% of price |
| Profit management | 1.2% target. Start trailing 0.3% behind price once net profit reaches 0.6%. |
| Other exits | BTC loses trend, price falls below the five-minute EMA50 with a negative MACD histogram, or 20 minutes elapse |
| Cooldown | Five minutes per pair after closing |
| Loss block | At each entry check, block new positions for the rest of the run if closed losses reach 5% of starting funds or the balance check fails. Existing trades continue to their normal exits. |

The loss block is measured from starting capital. It cannot guarantee a maximum loss. A restart checks the paper database’s cumulative closed profit and loss again. The block itself is held in memory. The two historical runs each start from a clean wallet.

[Strategy code](strategies/AggressiveScalp.py) · [Simulation settings](spot.json) · [Tests](test_scalp.py)
