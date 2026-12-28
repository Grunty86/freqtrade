"""One-minute spot scalping with completed five-minute trend filters. Simulation only."""

import logging
from datetime import timedelta
from math import isfinite

import numpy as np
import pandas as pd
import talib.abstract as ta
from pandas import DataFrame

from freqtrade.enums import RunMode
from freqtrade.exceptions import OperationalException
from freqtrade.strategy import IStrategy, Trade, merge_informative_pair


logger = logging.getLogger(__name__)


def trend_bars(frame: DataFrame) -> DataFrame:
    df = frame.copy()
    for n in (20, 50, 200):
        df[f"ema{n}"] = ta.EMA(df, timeperiod=n)
    df["trend"] = (df.ema20 > df.ema50) & (df.close > df.ema200)
    df["atr"] = ta.ATR(df, timeperiod=14)
    return df[["date", "trend", "volume", "ema50", "atr"]]


class AggressiveScalp(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1m"
    startup_candle_count = 800
    process_only_new_candles = True
    can_short = False
    position_adjustment_enable = False
    minimal_roi = {"0": 0.012}
    stoploss = -0.018
    use_custom_stoploss = True
    trailing_stop = False  # Managed by custom_stoploss.
    use_exit_signal = True
    protections = [{"method": "CooldownPeriod", "stop_duration_candles": 5}]

    def __init__(self, config):
        if config.get("dry_run") is not True or config.get("runmode") == RunMode.LIVE:
            raise OperationalException("AggressiveScalp only supports simulation.")
        if (
            config.get("trading_mode", "spot") != "spot"
            or config.get("timeframe", "1m") != "1m"
            or config.get("stake_currency") != "USDT"
            or config.get("freqai", {}).get("enabled")
        ):
            raise OperationalException("Use the supplied 1m USDT spot settings without FreqAI.")
        wallet = config.get("dry_run_wallet")
        if not isinstance(wallet, (int, float)) or not isfinite(wallet) or wallet <= 0:
            raise OperationalException("A positive numeric simulation balance is required.")
        self._loss_limit = 0.05 * wallet
        self._halted = False
        super().__init__(config)

    def informative_pairs(self):
        return [(pair, "5m") for pair in sorted(set(self.dp.current_whitelist()) | {"BTC/USDT"})]

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        df["ema9"] = ta.EMA(df, timeperiod=9)
        df["rsi"] = ta.RSI(df, timeperiod=14)
        df["histogram"] = ta.MACD(df)["macdhist"]
        df["rvol"] = df.volume / df.volume.shift().rolling(20).mean().replace(0, np.nan)
        df["prior_low"] = df.low.shift().rolling(12).min()
        df["ready"] = df.volume > 0
        for pair, suffix in (("BTC/USDT", "btc"), (metadata["pair"], "alt")):
            bars = self.dp.get_pair_dataframe(pair=pair, timeframe="5m")
            if bars.empty:
                raise OperationalException(f"Missing five-minute bars for {pair}.")
            df = merge_informative_pair(
                df, trend_bars(bars), "1m", "5m", append_timeframe=False, suffix=suffix
            )
            # At 09:05, the 09:04 minute can first see the 09:00 five-minute bar.
            age = df.date + pd.Timedelta(minutes=1) - df[f"date_{suffix}"]
            fresh = age.between(pd.Timedelta(minutes=5), pd.Timedelta(minutes=10), inclusive="left")
            df["ready"] &= fresh & (df[f"volume_{suffix}"] > 0)
        return df

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        reclaim = (df.close > df.ema9) & (df.close.shift() <= df.ema9.shift())
        sweep = (df.low < df.prior_low) & (df.close > df.prior_low)
        enter = (
            df.ready
            & df.trend_btc.eq(True)
            & df.trend_alt.eq(True)
            & (df.close > df.ema50_alt)
            & (df.close > df.open)
            & (df.atr_alt / df.close >= 0.004)
            & (df.rvol >= 1.5)
            & df.rsi.between(42, 68)
            & (df.histogram > df.histogram.shift())
            & (reclaim | sweep)
        )
        df["enter_long"] = enter.astype(int)
        df["enter_tag"] = np.where(enter, np.where(sweep, "sweep", "reclaim"), "")
        return df

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        df = dataframe
        lost = (df.close < df.ema50_alt) & (df.histogram < 0)
        df["exit_long"] = (df.ready & (lost | df.trend_btc.eq(False))).astype(int)
        df.loc[df.exit_long == 1, "exit_tag"] = "trend_lost"
        return df

    def _distance(self, pair, now, rate):
        df, _ = self.dp.get_analyzed_dataframe(pair, self.timeframe)
        if df.empty or not isfinite(rate) or rate <= 0:
            return None
        row = df.iloc[-1]
        if not row.ready or not timedelta(minutes=1) <= now - row.date < timedelta(minutes=2):
            return None
        if not isfinite(row.atr_alt) or row.atr_alt <= 0:
            return None
        return min(abs(self.stoploss), max(0.006, 1.5 * row.atr_alt / rate))

    def _entries_allowed(self):
        # Use closed P&L for this simulation's own database. Freqtrade may fall back
        # to the proposed stake on a callback exception, so fail closed here.
        if self._halted or self.config.get("dry_run") is not True:
            return False
        try:
            realised = Trade.get_total_closed_profit()
            if isfinite(realised) and realised > -self._loss_limit:
                return True
            logger.warning("AggressiveScalp stopped new entries. Closed P&L is %s USDT.", realised)
        except Exception:
            logger.exception("AggressiveScalp could not verify closed P&L. Stopping new entries.")
        self._halted = True
        return False

    def confirm_trade_entry(
        self, pair, order_type, amount, rate, time_in_force, current_time, entry_tag, side, **kwargs
    ):
        return side == "long" and entry_tag in ("reclaim", "sweep") and self._entries_allowed()

    def custom_stake_amount(
        self,
        pair,
        current_time,
        current_rate,
        proposed_stake,
        min_stake,
        max_stake,
        leverage,
        entry_tag,
        side,
        **kwargs,
    ):
        if not self._entries_allowed():
            return 0.0
        distance = self._distance(pair, current_time, current_rate)
        if distance is None or side != "long" or leverage != 1 or self.wallets is None:
            return 0.0
        budget = self.wallets.get_total_stake_amount()
        if not isfinite(budget) or budget <= 0:
            return 0.0
        costs = 2 * self.config.get("fee", 0.001)
        size = min(proposed_stake, max_stake, budget * 0.10, budget * 0.0015 / (distance + costs))
        return size if size >= (min_stake or 0) else 0.0

    def custom_stoploss(
        self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs
    ):
        if after_fill:
            return self._distance(pair, current_time, current_rate)
        # Leave the initial stop alone until the position has paid its round-trip fee.
        # Freqtrade ratchets this stop upward and ignores subsequent loosening.
        return 0.003 if current_profit >= 0.006 else None

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if current_time - trade.open_date_utc >= timedelta(minutes=20):
            return "time_limit"
        return None
