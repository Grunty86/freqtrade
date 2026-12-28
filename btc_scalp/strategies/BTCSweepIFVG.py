"""Long-only BTC/USDT simulation. All timestamps are candle opens in UTC."""

import logging
from datetime import timedelta
from math import isfinite

import pandas as pd
from pandas import DataFrame

from freqtrade.enums import RunMode
from freqtrade.exceptions import OperationalException
from freqtrade.strategy import IStrategy, Trade, stoploss_from_absolute


logger = logging.getLogger(__name__)
PAIR = "BTC/USDT"


def patterns(df):
    # Only use contiguous, positive-volume bars. The sweep reference excludes this bar.
    regular = df.date.diff().eq(pd.Timedelta(minutes=1))
    volume = df.volume > 0
    support = df.low.shift().rolling(60).min()
    sweep = (
        regular.rolling(60).sum().eq(60)
        & volume.rolling(61).sum().eq(61)
        & (df.low <= support * 0.9999)
        & (df.close > support)
    )
    gap = (
        regular.rolling(2).sum().eq(2)
        & volume.rolling(3).sum().eq(3)
        & (df.close.shift() < df.open.shift())
        & (df.low.shift(2) >= df.high * 1.0002)
    )
    return (regular & volume).to_numpy(), sweep.to_numpy(), gap.to_numpy()


def current_gap(previous, i, gaps, low, close):
    if gaps[i]:
        return i
    if previous is not None and i - previous <= 10 and close[i] <= low[previous - 2]:
        return previous
    return None


def find_setups(frame: DataFrame) -> list[str]:
    """Scan in time order. Each sweep gets at most one entry on a later retest."""
    h, low, close = (frame[col].to_numpy() for col in ("high", "low", "close"))
    dates = frame.date.to_numpy(dtype="datetime64[m]").astype("int64")
    usable, sweeps, gaps = patterns(frame)
    tags = [""] * len(frame)
    gap = swept = flipped = None
    for i in range(len(frame)):
        if not usable[i]:
            gap = swept = flipped = None
            continue
        gap = current_gap(gap, i, gaps, low, close)
        if swept is not None and low[i] <= low[swept]:
            swept = flipped = None
        if sweeps[i] and gap is not None:
            swept = i
            lower, upper = h[gap], low[gap - 2]
            origin = gap
            gap = flipped = None
            continue
        if swept is None:
            continue
        if flipped is None:
            if i - swept > 10:
                swept = None
            elif close[i] > upper:
                flipped = i
                gap = None
            continue
        if i - flipped > 5:
            swept = flipped = None
        elif low[i] <= upper:
            # The first touch consumes the setup, including a failed retest.
            if low[i] >= lower and close[i] > upper:
                tags[i] = (
                    f"ifvg|{low[swept]:.2f}|{lower:.2f}|{upper:.2f}|"
                    f"{dates[origin]}|{dates[swept]}|{dates[flipped]}|{dates[i]}"
                )
            swept = flipped = None
    return tags


def stop_price(tag):
    return float(tag.split("|")[1]) * 0.9998


class BTCSweepIFVG(IStrategy):
    INTERFACE_VERSION = 3
    timeframe = "1m"
    startup_candle_count = 120
    process_only_new_candles = True
    can_short = False
    position_adjustment_enable = False
    stoploss = -0.0075
    use_custom_stoploss = True
    trailing_stop = False
    use_custom_roi = True
    minimal_roi = {}
    use_exit_signal = True
    protections = [{"method": "CooldownPeriod", "stop_duration_candles": 5}]

    def __init__(self, config):
        if (
            config.get("dry_run") is not True
            or config.get("runmode") == RunMode.LIVE
            or config.get("trading_mode", "spot") != "spot"
            or config.get("stake_currency") != "USDT"
            or config.get("timeframe") != "1m"
            or config["exchange"].get("pair_whitelist") != [PAIR]
        ):
            raise OperationalException("Use the BTC/USDT one-minute spot simulation settings.")
        self.limit = float(config["dry_run_wallet"]) * 0.05
        self.halted = False
        super().__init__(config)

    def populate_indicators(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["setup"] = find_setups(dataframe)
        return dataframe

    def populate_entry_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["enter_long"] = (dataframe.setup.ne("") & (metadata["pair"] == PAIR)).astype(int)
        dataframe["enter_tag"] = dataframe.setup
        return dataframe

    def populate_exit_trend(self, dataframe: DataFrame, metadata: dict) -> DataFrame:
        dataframe["exit_long"] = 0  # Stop, target and time exit depend on the actual fill.
        return dataframe

    def confirm_trade_entry(
        self, pair, order_type, amount, rate, time_in_force, current_time, entry_tag, side, **kwargs
    ):
        if self.halted or pair != PAIR or side != "long" or self.config.get("dry_run") is not True:
            return False
        # Freqtrade can default to allowing an entry on callback failure.
        try:
            realised = Trade.get_total_closed_profit()
            if not isfinite(realised) or realised <= -self.limit:
                self.halted = True
                logger.warning("Blocking new BTC entries. Closed P&L is %s USDT.", realised)
                return False
            label, _, _, upper, _, _, _, minute = entry_tag.split("|")
            age = int(current_time.timestamp() // 60) - int(minute)
            risk = 1 - stop_price(entry_tag) / rate
            return (
                label == "ifvg"
                and age == 1
                and rate > float(upper)
                and 0.0015 <= risk <= abs(self.stoploss)
            )
        except Exception:
            logger.exception("Cannot verify BTC entry. Rejecting it.")
            return False

    def custom_stoploss(
        self, pair, trade, current_time, current_rate, current_profit, after_fill, **kwargs
    ):
        if after_fill:
            distance = stoploss_from_absolute(stop_price(trade.enter_tag), current_rate)
            return min(distance, abs(self.stoploss))
        return None

    def custom_roi(self, pair, trade, current_time, trade_duration, entry_tag, side, **kwargs):
        # Convert the structural price objective to Freqtrade's fee-aware ROI.
        target = trade.open_rate + 2 * (trade.open_rate - stop_price(entry_tag))
        return trade.calc_profit_ratio(target)

    def custom_exit(self, pair, trade, current_time, current_rate, current_profit, **kwargs):
        if current_time - trade.open_date_utc >= timedelta(minutes=20):
            return "time_limit"
        return None
