from __future__ import annotations

import argparse
import os
import sys
from pathlib import Path

import mplfinance as mpf
import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data_S"
STOCK_DATA_DIR = BASE_DIR / "stock_data"
DEFAULT_OUTPUT_DIR = BASE_DIR / "kline_charts"

PERIOD_ALIASES = {
    "DK": "DK",
    "D": "DK",
    "DAY": "DK",
    "DAILY": "DK",
    "WK": "WK",
    "W": "WK",
    "WEEK": "WK",
    "WEEKLY": "WK",
    "MK": "MK",
    "M": "MK",
    "MONTH": "MK",
    "MONTHLY": "MK",
    "H4K": "H4K",
    "H4": "H4K",
    "4H": "H4K",
    "4HR": "H4K",
    "H1K": "H1K",
    "H1": "H1K",
    "1H": "H1K",
    "1HR": "H1K",
    "60M": "H1K",
    "60MIN": "H1K",
}

REQUIRED_COLUMNS = ["Date", "Open", "High", "Low", "Close"]
MA_WINDOWS = [5, 10, 20]


class KlineError(Exception):
    """Expected user-facing CLI error."""


def normalize_period(period: str) -> str:
    key = period.strip().upper()
    try:
        return PERIOD_ALIASES[key]
    except KeyError as exc:
        supported = ", ".join(["DK", "WK", "MK", "H4K", "H1K"])
        raise KlineError(f"Unsupported period: {period}. Supported periods: {supported}.") from exc


def validate_product(product: str) -> str:
    product = product.strip()
    if not product:
        raise KlineError("Product cannot be empty.")
    if any(sep in product for sep in ("/", "\\", ":")):
        raise KlineError("Product cannot contain path separators or drive separators.")
    return product


def parse_cli_datetime(value: str, *, field_name: str, end_of_day: bool = False) -> pd.Timestamp:
    raw = value.strip()
    ts = pd.to_datetime(raw, errors="coerce")
    if pd.isna(ts):
        raise KlineError(f"Invalid {field_name} date: {value}. Use a date like 2024-01-31.")

    ts = pd.Timestamp(ts)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)

    has_time = any(token in raw for token in (" ", "T", ":"))
    if end_of_day and not has_time:
        ts = ts + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return ts


def normalize_timestamp(value) -> pd.Timestamp:
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return pd.NaT
    ts = pd.Timestamp(ts)
    if ts.tzinfo is not None:
        return ts.tz_localize(None)
    return ts


def list_products(period: str) -> list[str]:
    period_dir = DATA_DIR / normalize_period(period)
    if not period_dir.exists():
        raise KlineError(f"Period data folder does not exist: {period_dir}")
    return sorted(path.stem for path in period_dir.glob("*.csv") if not path.name.startswith("."))


def read_stock_data_product(product: str) -> str | None:
    stock_data_path = STOCK_DATA_DIR / f"{product}.txt"
    if not stock_data_path.exists():
        return None

    with stock_data_path.open("r", encoding="utf-8-sig") as f:
        for line in f:
            candidate = line.strip()
            if candidate and not candidate.startswith("#"):
                return validate_product(candidate)

    raise KlineError(f"Stock data mapping file is empty: {stock_data_path}")


def resolve_csv_path(product: str, period: str) -> tuple[str, Path]:
    product = validate_product(product)
    period_key = normalize_period(period)
    csv_path = DATA_DIR / period_key / f"{product}.csv"
    if csv_path.exists():
        return product, csv_path

    mapped_product = read_stock_data_product(product)
    if mapped_product:
        mapped_csv_path = DATA_DIR / period_key / f"{mapped_product}.csv"
        if mapped_csv_path.exists():
            return mapped_product, mapped_csv_path
        raise KlineError(
            f"Product alias {product} maps to {mapped_product}, but data file was not found: {mapped_csv_path}"
        )

    stock_data_path = STOCK_DATA_DIR / f"{product}.txt"
    raise KlineError(f"Product data not found: {csv_path}. Also no stock_data mapping found: {stock_data_path}")


def load_ohlcv(csv_path: Path) -> pd.DataFrame:
    df = pd.read_csv(csv_path)

    missing = [col for col in REQUIRED_COLUMNS if col not in df.columns]
    if missing:
        raise KlineError(f"CSV is missing required columns: {', '.join(missing)}")

    df = df.copy()
    df["Date"] = df["Date"].map(normalize_timestamp)
    df = df.dropna(subset=["Date"])

    numeric_cols = ["Open", "High", "Low", "Close", "Volume"]
    for col in numeric_cols:
        if col in df.columns:
            df[col] = pd.to_numeric(df[col], errors="coerce")

    df = df.dropna(subset=["Open", "High", "Low", "Close"])
    df = df[(df["Open"] != 0) & (df["High"] != 0) & (df["Low"] != 0) & (df["Close"] != 0)]

    if "Volume" not in df.columns:
        df["Volume"] = 0
    df["Volume"] = df["Volume"].fillna(0)

    df = df.sort_values("Date").drop_duplicates(subset=["Date"], keep="last")
    return df.reset_index(drop=True)


def filter_by_date(df: pd.DataFrame, start: pd.Timestamp, end: pd.Timestamp) -> pd.DataFrame:
    if start > end:
        raise KlineError("Start date cannot be later than end date.")

    out = df[(df["Date"] >= start) & (df["Date"] <= end)].copy()
    if out.empty:
        start_text = start.strftime("%Y-%m-%d %H:%M:%S")
        end_text = end.strftime("%Y-%m-%d %H:%M:%S")
        raise KlineError(f"No data in selected range: {start_text} to {end_text}.")
    return out


def prepare_plot_data(df: pd.DataFrame) -> pd.DataFrame:
    out = df.set_index("Date")[["Open", "High", "Low", "Close", "Volume"]].copy()

    for window in MA_WINDOWS:
        source_col = f"Sma{window}"
        if source_col in df.columns:
            ma_values = pd.to_numeric(df[source_col], errors="coerce")
            out[f"SMA{window}"] = ma_values.to_numpy()
        else:
            out[f"SMA{window}"] = out["Close"].rolling(window).mean()

    return out


def build_output_path(product: str, period: str, start: str, end: str, output: str | None) -> Path:
    if output:
        return Path(output).expanduser().resolve()

    safe_start = start.replace("/", "-").replace(":", "").replace(" ", "_")
    safe_end = end.replace("/", "-").replace(":", "").replace(" ", "_")
    file_name = f"{product}_{normalize_period(period)}_{safe_start}_{safe_end}.png"
    return DEFAULT_OUTPUT_DIR / file_name


def plot_kline(plot_df: pd.DataFrame, *, product: str, period: str, start: str, end: str, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)

    has_volume = bool(pd.to_numeric(plot_df["Volume"], errors="coerce").fillna(0).ne(0).any())

    addplots = []
    colors = ["#f59e0b", "#2563eb", "#7c3aed"]
    for window, color in zip(MA_WINDOWS, colors):
        col = f"SMA{window}"
        if col in plot_df.columns and plot_df[col].notna().any():
            addplots.append(mpf.make_addplot(plot_df[col], width=0.9, color=color, panel=0))

    market_colors = mpf.make_marketcolors(
        up="#d62728",
        down="#2ca02c",
        edge="inherit",
        wick="inherit",
        volume="inherit",
    )
    style = mpf.make_mpf_style(
        base_mpf_style="yahoo",
        marketcolors=market_colors,
        gridstyle=":",
        y_on_right=False,
    )

    title = f"{product} {normalize_period(period)} Kline {start} to {end}"
    plot_kwargs = {
        "type": "candle",
        "volume": has_volume,
        "style": style,
        "title": title,
        "ylabel": "Price",
        "datetime_format": "%Y-%m-%d %H:%M" if normalize_period(period) in {"H4K", "H1K"} else "%Y-%m-%d",
        "xrotation": 30,
        "figratio": (16, 9),
        "figscale": 1.15,
        "tight_layout": True,
        "savefig": dict(fname=str(output_path), dpi=150, bbox_inches="tight"),
    }
    if has_volume:
        plot_kwargs["ylabel_lower"] = "Volume"
    if addplots:
        plot_kwargs["addplot"] = addplots

    mpf.plot(plot_df, **plot_kwargs)


def open_image(path: Path) -> None:
    if os.name == "nt":
        os.startfile(path)  # type: ignore[attr-defined]
    elif sys.platform == "darwin":
        os.system(f'open "{path}"')
    else:
        os.system(f'xdg-open "{path}"')


def parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Draw a candlestick chart from local AIW_Boxva/data_S CSV files.",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--product", default="USI", help="Product symbol, for example 2330, BTC-USD, ES=F, ^TWII.")
    parser.add_argument("--period", default="WK", help="DK/D/day, WK/W/week, MK/M/month, H4K/H4/4H, or H1K/H1/1H.")
    parser.add_argument("--start", default="2025-03-01", help="Inclusive start date, for example 2024-01-01.")
    parser.add_argument("--end", default="2025-07-31", help="Inclusive end date, for example 2024-03-31.")
    parser.add_argument("--output", default=None, help="Output PNG path. Defaults to AIW_Boxva/kline_charts.")
    parser.add_argument("--show", default=False, action="store_true", help="Open the generated image after saving it.")
    parser.add_argument("--list-products", default=False, action="store_true", help="List available products for the selected period.")
    return parser.parse_args(argv)


def main(argv: list[str] | None = None) -> int:
    args = parse_args(argv)

    try:
        period = normalize_period(args.period)

        if args.list_products:
            for product in list_products(period):
                print(product)
            return 0

        missing_args = [name for name in ("product", "start", "end") if not getattr(args, name)]
        if missing_args:
            raise KlineError(f"Missing required argument(s): {', '.join('--' + name for name in missing_args)}")

        product = validate_product(args.product)
        start_ts = parse_cli_datetime(args.start, field_name="start")
        end_ts = parse_cli_datetime(args.end, field_name="end", end_of_day=True)

        actual_product, csv_path = resolve_csv_path(product, period)
        df = load_ohlcv(csv_path)
        filtered = filter_by_date(df, start_ts, end_ts)
        plot_df = prepare_plot_data(filtered)
        output_path = build_output_path(product, period, args.start, args.end, args.output)
        product_label = f"{product} -> {actual_product}" if product != actual_product else product

        plot_kline(
            plot_df,
            product=product_label,
            period=period,
            start=args.start,
            end=args.end,
            output_path=output_path,
        )

        print(f"Saved chart: {output_path}")
        if product != actual_product:
            print(f"Product resolved: {product} -> {actual_product}")
        print(f"Rows plotted: {len(plot_df)}")

        if args.show:
            open_image(output_path)

        return 0
    except KlineError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2
    except Exception as exc:
        print(f"Unexpected error: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
