"""Backtest the scalper or start one dry-run session."""

import argparse
import hashlib
import io
import json
import os
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pandas as pd
import requests


ROOT = Path(__file__).resolve().parent
STORE = ROOT.parent / "user_data" / "scalping"

# Warm-up start, first test day, exclusive end (UTC).
PERIODS = {
    "first": ("2024-12-01", "2025-01-01", "2025-07-01"),
    "later": ("2026-08-01", "2026-09-01", "2026-12-01"),
}


def monthly(symbol, month):
    name = f"{symbol}-1m-{month}.zip"
    url = f"https://data.binance.vision/data/spot/monthly/klines/{symbol}/1m/{name}"
    checksum = requests.get(url + ".CHECKSUM", timeout=60)
    checksum.raise_for_status()
    expected = checksum.text.split()[0]
    response = requests.get(url, timeout=60)
    response.raise_for_status()
    content = response.content
    if hashlib.sha256(content).hexdigest() != expected:
        raise ValueError(f"Checksum mismatch for {name}")
    frame = pd.read_csv(
        io.BytesIO(content),
        compression="zip",
        header=None,
        usecols=range(6),
        names=["date", "open", "high", "low", "close", "volume"],
    )
    unit = "ms" if month < "2025-01" else "us"
    frame["date"] = pd.to_datetime(frame.date, unit=unit, utc=True).astype("datetime64[ms, UTC]")
    return frame.set_index("date").astype("float64")


def get_history(folder, period):
    start, _, end = PERIODS[period]
    months = pd.date_range(start, end, freq="MS", inclusive="left").strftime("%Y-%m")
    dates = pd.date_range(start, end, freq="1min", inclusive="left", tz="UTC").astype(
        "datetime64[ms, UTC]"
    )
    pairs = json.loads((ROOT / "spot.json").read_text())["exchange"]["pair_whitelist"]
    folder.mkdir(parents=True, exist_ok=True)
    with ThreadPoolExecutor(4) as pool:
        for pair in [*pairs, "BTC/USDT"]:
            symbol = pair.replace("/", "")
            print(f"Checking {pair} monthly spot archives", flush=True)
            chunks = [pool.submit(monthly, symbol, month) for month in months]
            df = pd.concat([future.result() for future in chunks])
            if not df.index.equals(dates) or df.isna().any().any():
                raise ValueError(f"Missing, duplicate or out-of-order data for {pair}")
            bars = df.resample("5min").agg(
                {"open": "first", "high": "max", "low": "min", "close": "last", "volume": "sum"}
            )
            for tf, data in (("1m", df), ("5m", bars)):
                data.reset_index().to_feather(folder / f"{pair.replace('/', '_')}-{tf}.feather")


def invoke(action, directory, *options):
    directory.mkdir(parents=True, exist_ok=True)
    args = [sys.executable, "-m", "freqtrade", action, "-c", str(ROOT / "spot.json")]
    args += ["--userdir", str(directory), "--strategy-path", str(ROOT / "strategies")]
    args += ["--strategy", "AggressiveScalp"]
    if action == "trade":
        args += [
            "--dry-run",
            "--db-url",
            f"sqlite:///{(directory / 'simulation.sqlite').as_posix()}",
        ]
    else:
        args += [
            "--enable-protections",
            "--cache",
            "none",
            "--export",
            "trades",
            *options,
        ]
    # Do not inherit another bot's credentials, pair list, or order settings.
    env = {k: v for k, v in os.environ.items() if not k.startswith("FREQTRADE__")}
    if action == "trade":
        for key in ("ENABLED", "TOKEN", "CHAT_ID"):
            var = f"FREQTRADE__TELEGRAM__{key}"
            if var in os.environ:
                env[var] = os.environ[var]
    subprocess.run(args, cwd=ROOT.parent, env=env, check=True)


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    commands = cli.add_subparsers(dest="command", required=True)
    test = commands.add_parser("backtest", help="Download checked candles and simulate entries")
    test.add_argument("period", choices=PERIODS, default="later", nargs="?")
    test.add_argument("--cached", action="store_true", help="Use previously prepared local data")
    commands.add_parser("paper", help="Simulate against public prices until Ctrl+C")
    args = cli.parse_args()
    if args.command == "paper":
        invoke("trade", STORE / "paper")
    else:
        directory = STORE / args.period
        data = directory / "data" / "binance"
        if not args.cached:
            get_history(data, args.period)
        _, first, stop = PERIODS[args.period]
        span = first.replace("-", "") + "-" + stop.replace("-", "")
        invoke("backtesting", directory, "-d", str(data), "--timerange", span)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.exit(130)
