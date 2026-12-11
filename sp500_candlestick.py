"""Fetch S&P 500 daily OHLCV data and create a candlestick chart."""

from datetime import date, timedelta
import importlib.util
from pathlib import Path
import subprocess
import sys

# Kaggle's base image does not include all required packages.
missing_packages = [
    package
    for package in ("mplfinance", "yfinance")
    if importlib.util.find_spec(package) is None
]
if missing_packages:
    subprocess.check_call(
        [sys.executable, "-m", "pip", "install", "--quiet", *missing_packages]
    )

import mplfinance as mpf  # noqa: E402
import pandas as pd  # noqa: E402
import yfinance as yf  # noqa: E402

TICKER = "^GSPC"
START_DATE = "2020-01-01"
REQUIRED_COLUMNS = ["Open", "High", "Low", "Close", "Volume"]


def fetch_sp500_data() -> pd.DataFrame:
    """Fetch and clean S&P 500 daily OHLCV data."""
    # yfinance's end date is exclusive, so add one day to include today.
    end_date = (date.today() + timedelta(days=1)).isoformat()
    print(f"Fetching {TICKER} data from {START_DATE} to today...")

    data = yf.download(
        TICKER,
        start=START_DATE,
        end=end_date,
        interval="1d",
        auto_adjust=False,
        progress=False,
        threads=False,
    )
    if data is None or data.empty:
        raise RuntimeError(
            "Yahoo Finance returned no S&P 500 data; check the network connection."
        )

    # A single-ticker download can still return (field, ticker) columns.
    if isinstance(data.columns, pd.MultiIndex):
        if TICKER in data.columns.get_level_values(-1):
            data = data.xs(TICKER, axis=1, level=-1)
        else:
            data.columns = data.columns.get_level_values(0)

    data.columns = [str(column).strip().title() for column in data.columns]
    missing_columns = [c for c in REQUIRED_COLUMNS if c not in data.columns]
    if missing_columns:
        raise RuntimeError(f"Missing required columns: {missing_columns}")

    data = data[REQUIRED_COLUMNS].copy()
    data.index = pd.to_datetime(data.index)
    if data.index.tz is not None:
        data.index = data.index.tz_localize(None)
    data.index.name = "Date"

    data = data[~data.index.duplicated(keep="last")].sort_index()
    data[REQUIRED_COLUMNS] = data[REQUIRED_COLUMNS].apply(
        pd.to_numeric, errors="coerce"
    )
    data = data.dropna(subset=REQUIRED_COLUMNS)
    if data.empty:
        raise RuntimeError("No valid OHLCV data remains after cleaning.")
    return data


def save_csv(data: pd.DataFrame, output_path: Path) -> None:
    """Save OHLCV data with readable ISO dates."""
    csv_data = data.copy()
    csv_data.index = csv_data.index.strftime("%Y-%m-%d")
    csv_data.to_csv(output_path, index=True, index_label="Date")
    print(f"CSV saved to: {output_path.resolve()}")


def plot_candlestick(data: pd.DataFrame, output_path: Path) -> None:
    """Generate and save a candlestick chart with volume."""
    market_colors = mpf.make_marketcolors(
        up="#26A69A",
        down="#EF5350",
        edge="inherit",
        wick="inherit",
        volume="inherit",
    )
    chart_style = mpf.make_mpf_style(
        base_mpf_style="yahoo",
        marketcolors=market_colors,
        gridstyle="--",
        gridcolor="#D9D9D9",
        facecolor="white",
        figcolor="white",
        rc={
            "font.size": 11,
            "axes.titlesize": 16,
            "axes.labelsize": 11,
            "xtick.labelsize": 9,
            "ytick.labelsize": 9,
        },
    )
    mpf.plot(
        data,
        type="candle",
        style=chart_style,
        volume=True,
        title="S&P 500 Daily Candlestick Chart (2020-Present)",
        ylabel="Index Value",
        ylabel_lower="Volume",
        figsize=(18, 9),
        tight_layout=True,
        datetime_format="%Y-%m",
        xrotation=15,
        show_nontrading=False,
        warn_too_much_data=10000,
        savefig={
            "fname": str(output_path),
            "dpi": 200,
            "bbox_inches": "tight",
            "facecolor": "white",
        },
    )
    print(f"Chart saved to: {output_path.resolve()}")


def main() -> None:
    output_dir = Path.cwd()
    csv_path = output_dir / "sp500_daily.csv"
    chart_path = output_dir / "sp500_daily_candlestick.png"

    data = fetch_sp500_data()
    save_csv(data, csv_path)
    plot_candlestick(data, chart_path)

    print("\n========== Execution Summary ==========")
    print(f"Ticker: {TICKER}")
    print(f"Rows fetched: {len(data):,}")
    print(
        "Actual date range: "
        f"{data.index.min():%Y-%m-%d} to {data.index.max():%Y-%m-%d}"
    )
    print(f"CSV output: {csv_path.resolve()}")
    print(f"PNG output: {chart_path.resolve()}")
    print("Execution completed successfully.")
    print("=======================================")


if __name__ == "__main__":
    main()
