"""Offline checks for the one-minute strategy and dry-run launcher."""

import json
import unittest
from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace
from unittest.mock import Mock, patch

import numpy as np
import pandas as pd

from freqtrade.enums import RunMode
from freqtrade.exceptions import OperationalException
from scalping.run import invoke
from scalping.strategies.AggressiveScalp import AggressiveScalp


PAIR = "PEPE/USDT"


def config():
    return json.loads(Path(__file__).with_name("spot.json").read_text())


def candles(freq, count):
    dates = pd.date_range("2024-01-01", periods=count, freq=freq, tz="UTC")
    price = 100 + np.arange(count) / count * 8 + np.sin(np.arange(count) / 5)
    return pd.DataFrame(
        {
            "date": dates,
            "open": price,
            "close": price,
            "high": price + 0.5,
            "low": price - 0.5,
            "volume": 100.0,
        }
    )


class TestScalp(unittest.TestCase):
    def setUp(self):
        self.bot = AggressiveScalp(config())
        self.bot.dp = Mock()

    def test_guard(self):
        for override in (
            {"dry_run": False},
            {"runmode": RunMode.LIVE},
            {"trading_mode": "futures"},
            {"timeframe": "5m"},
            {"freqai": {"enabled": True}},
        ):
            with self.assertRaises(OperationalException):
                AggressiveScalp(config() | override)

    @patch("scalping.run.subprocess.run")
    def test_paper_command(self, run):
        with (
            TemporaryDirectory() as path,
            patch.dict(
                "os.environ", {"FREQTRADE__EXCHANGE__KEY": "dummy", "FREQTRADE__DRY_RUN": "false"}
            ),
        ):
            invoke("trade", Path(path))
        self.assertIn("--dry-run", run.call_args.args[0])
        self.assertNotIn("FREQTRADE__EXCHANGE__KEY", run.call_args.kwargs["env"])
        self.assertNotIn("FREQTRADE__DRY_RUN", run.call_args.kwargs["env"])

    def test_pairs(self):
        exchange = config()["exchange"]
        pairs = exchange["pair_whitelist"]
        self.assertEqual(pairs, ["ETH/USDT", "SOL/USDT", "XRP/USDT", "PEPE/USDT", "ALGO/USDT"])
        self.assertFalse(exchange["key"] or exchange["secret"])
        self.bot.dp.current_whitelist.return_value = pairs
        self.assertEqual(
            set(self.bot.informative_pairs()), {(p, "5m") for p in [*pairs, "BTC/USDT"]}
        )

    def test_candle_timing(self):
        bars = candles("5min", 310)
        base = candles("1min", 310 * 5)

        def analyze(h, b):
            self.bot.dp.get_pair_dataframe.return_value = h
            df = self.bot.populate_indicators(b.copy(), {"pair": PAIR})
            return self.bot.populate_exit_trend(self.bot.populate_entry_trend(df, {}), {})

        result = analyze(bars, base)
        i = 300 * 5 + 4
        self.assertEqual(result.at[i - 1, "date_alt"], bars.date.iloc[299])
        self.assertEqual(result.at[i, "date_btc"], bars.date.iloc[300])
        self.assertEqual(result.at[i, "prior_low"], base.low.iloc[i - 12 : i].min())
        # A shock in the incomplete bar must be invisible until the bar closes.
        other = bars.copy()
        other.loc[300:, "close"] *= 3
        changed = base.copy()
        changed.loc[i:, "close"] *= 3
        pd.testing.assert_frame_equal(result.iloc[:i], analyze(other, changed).iloc[:i])
        stale = analyze(bars.iloc[:300], base)
        self.assertFalse(stale.ready.iloc[i:].any())
        self.assertFalse(stale.enter_long.iloc[i:].any())

    def test_signals(self):
        df = candles("1min", 2).assign(
            open=99,
            close=[99, 101],
            low=98,
            ema9=100,
            prior_low=97,
            trend_btc=True,
            trend_alt=True,
            ema50_alt=99,
            atr_alt=0.6,
            rvol=2.0,
            histogram=[0.0, 0.1],
            rsi=55,
            ready=True,
        )

        def signal(frame):
            return self.bot.populate_entry_trend(frame.copy(), {}).enter_tag.iloc[-1]

        self.assertEqual(signal(df), "reclaim")
        self.assertEqual(signal(df.assign(low=96)), "sweep")
        for item in ({"trend_btc": False}, {"ready": False}, {"atr_alt": 0.1}, {"rvol": 1.1}):
            self.assertEqual(signal(df.assign(**item)), "")
        self.assertEqual(
            self.bot.populate_exit_trend(df.assign(trend_btc=False), {}).exit_long.iloc[-1], 1
        )

    @patch("freqtrade.persistence.Trade.get_total_closed_profit")
    def test_loss_guard(self, profit):
        profit.return_value = -49.99
        self.assertTrue(self.bot._entries_allowed())
        profit.return_value = -50.0
        with self.assertLogs(level="WARNING"):
            self.assertFalse(self.bot._entries_allowed())
        profit.return_value = -42.0
        self.assertFalse(
            self.bot.confirm_trade_entry(PAIR, "market", 1, 1, "GTC", None, "sweep", "long")
        )
        profit.side_effect = ValueError("unavailable")
        with self.assertLogs(level="ERROR"):
            self.assertFalse(AggressiveScalp(config())._entries_allowed())

    @patch("freqtrade.persistence.Trade.get_total_closed_profit", return_value=0)
    def test_trade_limits(self, profit):
        bot = self.bot
        bot.wallets = Mock()
        bot.wallets.get_total_stake_amount.return_value = 1000
        row = candles("1min", 1).assign(atr_alt=0.4, ready=True)
        now = row.date.iloc[0] + timedelta(minutes=1)
        bot.dp.get_analyzed_dataframe.return_value = (row, now)

        def stake(minimum=5):
            return bot.custom_stake_amount(PAIR, now, 100, 500, minimum, 600, 1, "reclaim", "long")

        self.assertEqual(stake(), 100)
        row.atr_alt = 2
        self.assertAlmostEqual(stake(), 75)
        self.assertEqual(stake(80), 0)
        trade = SimpleNamespace(open_date_utc=now)
        self.assertEqual(bot.custom_stoploss(PAIR, trade, now, 100, 0, True), 0.018)
        self.assertIsNone(bot.custom_stoploss(PAIR, trade, now, 100, 0.003, False))
        self.assertEqual(bot.custom_stoploss(PAIR, trade, now, 100, 0.006, False), 0.003)
        self.assertEqual(
            bot.custom_exit(PAIR, trade, now + timedelta(minutes=20), 100, 0), "time_limit"
        )
        self.assertIsNone(bot._distance(PAIR, now - timedelta(minutes=1), 100))
        self.assertIsNone(bot._distance(PAIR, now + timedelta(minutes=1), 100))
        row.atr_alt = np.nan
        self.assertEqual(stake(), 0)
