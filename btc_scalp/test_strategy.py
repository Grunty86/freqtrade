"""Deterministic price sequences and callback tests. No exchange connection."""

import json
import unittest
from datetime import timedelta
from pathlib import Path
from unittest.mock import Mock, patch

import pandas as pd

from btc_scalp.strategies.BTCSweepIFVG import PAIR, BTCSweepIFVG, find_setups, stop_price
from freqtrade.exceptions import OperationalException


def fixture():
    df = pd.DataFrame(
        {
            "date": pd.date_range("2026-01-01", periods=85, freq="1min", tz="UTC"),
            "open": 100.2,
            "high": 100.3,
            "low": 100.1,
            "close": 100.2,
            "volume": 1,
        }
    )
    df.at[31, "low"] = 99.8
    df.loc[61:64, ["open", "high", "low", "close"]] = [
        [100.20, 100.25, 99.95, 99.98],  # bearish displacement
        [99.98, 100.00, 99.75, 99.90],  # sweep and gap 100.00 to 100.10
        [99.90, 100.23, 99.88, 100.15],  # inversion
        [100.15, 100.24, 100.05, 100.17],  # retest
    ]
    return df


class TestSweep(unittest.TestCase):
    def setUp(self):
        self.cfg = json.loads(Path(__file__).with_name("spot.json").read_text())
        self.bot = BTCSweepIFVG(self.cfg)
        self.df = fixture()

    def test_retest_and_prefix(self):
        tags = find_setups(self.df)
        self.assertEqual([i for i, t in enumerate(tags) if t], [64])
        self.assertEqual(tags[64].split("|")[:4], ["ifvg", "99.75", "100.00", "100.10"])
        for end in (61, 62, 63, 64, 65, 75):
            self.assertEqual(find_setups(self.df.iloc[:end]), tags[:end])

    def test_required_steps(self):
        for idx, col, value in (
            (31, "low", 99.7),  # no lower low
            (62, "close", 99.79),  # no reclaim
            (62, "high", 100.12),  # no gap
            (63, "close", 100.09),  # wick only
            (63, "low", 99.72),  # another lower low
            (64, "close", 100.08),  # failed retest
            (64, "low", 99.99),  # pierced zone
            (62, "volume", 0),
        ):
            with self.subTest(idx=idx, col=col):
                changed = self.df.copy()
                changed.loc[idx, col] = value
                self.assertFalse(any(find_setups(changed)[:65]))

    def test_failed_or_late_retest(self):
        self.df.loc[65:70, "low"] = 100.12
        self.df.loc[71, "low"] = 100.05
        for low in (99.99, 100.12):
            self.df.loc[64, "low"] = low
            self.assertFalse(any(find_setups(self.df)))
        self.df.loc[64, "low"] = 100.05
        self.assertFalse(any(find_setups(self.df.drop(index=58))))

    def test_only_simulated_btc_spot(self):
        for change in (
            {"dry_run": False},
            {"trading_mode": "futures"},
            {"runmode": "live"},
            {"exchange": {"pair_whitelist": ["ETH/USDT"]}},
        ):
            with self.assertRaises(OperationalException):
                BTCSweepIFVG(self.cfg | change)

    @patch("freqtrade.persistence.Trade.get_total_closed_profit", return_value=0)
    def test_order_gates(self, pnl):
        tag = find_setups(self.df)[64]

        def ok(i=65, rate=100.17, side="long", pair=PAIR):
            return self.bot.confirm_trade_entry(
                pair, "market", 1, rate, "GTC", self.df.date.iloc[i], tag, side
            )

        self.assertTrue(ok())
        self.assertFalse(ok(64))
        self.assertFalse(ok(66))
        self.assertFalse(ok(rate=100.05))
        self.assertFalse(ok(rate=101.0))
        self.assertFalse(ok(side="short"))
        self.assertFalse(ok(pair="SOL/USDT"))
        pnl.return_value = -50
        with self.assertLogs(level="WARNING"):
            self.assertFalse(ok())
        pnl.return_value = -45
        self.assertFalse(ok())

    def test_stop_target_and_time(self):
        tag = find_setups(self.df)[64]
        now = self.df.date.iloc[65]
        trade = Mock(enter_tag=tag, open_rate=100.17, open_date_utc=now)
        stop = 99.75 * 0.9998
        self.assertAlmostEqual(stop_price(tag), stop)
        d = self.bot.custom_stoploss(PAIR, trade, now, 100.17, 0, True)
        self.assertAlmostEqual(d, 1 - stop / 100.17)
        self.assertIsNone(self.bot.custom_stoploss(PAIR, trade, now, 100.5, 0.003, False))
        self.bot.custom_roi(PAIR, trade, now, 0, tag, "long")
        trade.calc_profit_ratio.assert_called_once_with(100.17 + 2 * (100.17 - stop))
        self.assertIsNone(self.bot.custom_exit(PAIR, trade, now, 100, 0))
        self.assertEqual(
            self.bot.custom_exit(PAIR, trade, now + timedelta(minutes=20), 100, 0), "time_limit"
        )
