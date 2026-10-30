from __future__ import annotations

import argparse
import datetime as dt
import json
import re
import time
from pathlib import Path
from typing import Any

import pandas as pd
import requests


FUTURE_DATA_DIR = Path("future_data")
YAHOO_FUTURES_PAGE_URL = "https://tw.stock.yahoo.com/future/futures.html"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/135.0.0.0 Safari/537.36"
    ),
}
DEFAULT_SYMBOL = "WTX&"
SYMBOL_CONFIGS = {
    "WTX&": {
        "symbol_name": "台指期近一",
        "output_name": "txf_near_yahoo.csv",
    }
}
OUTPUT_COLUMNS = [
    "date",
    "symbol",
    "symbol_name",
    "price",
    "open",
    "high",
    "low",
    "previous_close",
    "change",
    "change_pct",
    "volume",
    "open_interest",
    "bid",
    "ask",
    "limit_up_price",
    "limit_down_price",
    "market_status",
    "quote_update_time",
    "related_symbol",
    "related_symbol_name",
    "source",
]


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description="Fetch Yahoo Taiwan front-month TX futures quote data."
    )
    parser.add_argument(
        "--symbol",
        default=DEFAULT_SYMBOL,
        help="Yahoo symbol to fetch. Defaults to WTX& (台指期近一).",
    )
    parser.add_argument(
        "--output-dir",
        default=str(FUTURE_DATA_DIR),
        help="Directory for output CSV files. Defaults to future_data.",
    )
    parser.add_argument(
        "--output",
        help=(
            "Optional output CSV file name or path. Relative names are saved "
            "under output-dir."
        ),
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="HTTP timeout in seconds. Defaults to 20.",
    )
    parser.add_argument(
        "--retries",
        type=int,
        default=3,
        help="Retry count for transient HTTP failures. Defaults to 3.",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8-sig",
        help="Output CSV encoding. Defaults to utf-8-sig.",
    )
    return parser.parse_args()


def get_response(url: str, timeout: float, retries: int) -> requests.Response:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, headers=DEFAULT_HEADERS, timeout=timeout)
            response.raise_for_status()
            return response
        except Exception as exc:
            last_error = exc
            if attempt == retries:
                break
            time.sleep(0.6 * attempt)

    assert last_error is not None
    raise last_error


def extract_root_app_main(html: str) -> str:
    marker = "root.App.main = "
    start = html.find(marker)
    if start == -1:
        raise ValueError("Yahoo page did not expose root.App.main payload.")

    index = start + len(marker)
    if index >= len(html) or html[index] != "{":
        raise ValueError("Yahoo page root.App.main payload was malformed.")

    depth = 0
    in_string = False
    escaped = False
    for cursor in range(index, len(html)):
        char = html[cursor]
        if in_string:
            if escaped:
                escaped = False
            elif char == "\\":
                escaped = True
            elif char == '"':
                in_string = False
            continue

        if char == '"':
            in_string = True
        elif char == "{":
            depth += 1
        elif char == "}":
            depth -= 1
            if depth == 0:
                return html[index : cursor + 1]

    raise ValueError("Yahoo page root.App.main payload was unterminated.")


def parse_root_payload(html: str) -> dict[str, Any]:
    payload_text = extract_root_app_main(html)
    payload_text = re.sub(r":undefined([,}])", r":null\1", payload_text)
    return json.loads(payload_text)


def find_quote_list(payload: dict[str, Any]) -> list[dict[str, Any]]:
    stores = payload.get("context", {}).get("dispatcher", {}).get("stores", {})
    quote_store = stores.get("QuoteFundamental", {})
    for value in quote_store.values():
        if not isinstance(value, dict):
            continue
        data = value.get("data")
        if not isinstance(data, dict):
            continue
        items = data.get("list")
        if not isinstance(items, list):
            continue
        if any(isinstance(item, dict) and "symbol" in item for item in items):
            return items
    raise ValueError("Yahoo futures page did not expose quote list data.")


def parse_float_like(value: Any) -> float | None:
    if value in (None, "", "-"):
        return None
    if isinstance(value, dict):
        raw = value.get("raw")
        if raw in (None, "", "-"):
            return None
        value = raw
    text = str(value).replace(",", "").replace("%", "").strip()
    if not text or text == "-":
        return None
    try:
        return float(text)
    except ValueError:
        return None


def parse_int_like(value: Any) -> int | None:
    parsed = parse_float_like(value)
    if parsed is None:
        return None
    return int(parsed)


def parse_local_quote_time(value: Any) -> str | None:
    if value in (None, "", "-"):
        return None
    timestamp = pd.to_datetime(value, utc=True, errors="coerce")
    if pd.isna(timestamp):
        return None
    local_time = timestamp.tz_convert("Asia/Taipei")
    return local_time.strftime("%Y-%m-%d %H:%M:%S")


def resolve_trade_date(quote_row: dict[str, Any]) -> dt.date:
    timestamp_text = quote_row.get("regularMarketTime")
    if timestamp_text in (None, "", "-"):
        raise ValueError("Yahoo quote row did not expose regularMarketTime.")

    timestamp = pd.to_datetime(timestamp_text, utc=True, errors="coerce")
    if pd.isna(timestamp):
        raise ValueError("Yahoo quote row regularMarketTime could not be parsed.")

    local_time = timestamp.tz_convert("Asia/Taipei")
    trade_date = local_time.date()
    # Taiwan futures night session continues into the next calendar morning.
    if local_time.hour < 6:
        trade_date -= dt.timedelta(days=1)
    return trade_date


def build_record(
    quote_row: dict[str, Any],
) -> dict[str, Any]:
    trade_date = resolve_trade_date(quote_row)
    return {
        "date": trade_date.isoformat(),
        "symbol": str(quote_row.get("symbol", "")).strip(),
        "symbol_name": str(quote_row.get("symbolName", "")).strip(),
        "price": parse_float_like(quote_row.get("price")),
        "open": parse_float_like(quote_row.get("regularMarketOpen")),
        "high": parse_float_like(quote_row.get("regularMarketDayHigh")),
        "low": parse_float_like(quote_row.get("regularMarketDayLow")),
        "previous_close": parse_float_like(quote_row.get("regularMarketPreviousClose")),
        "change": parse_float_like(quote_row.get("change")),
        "change_pct": parse_float_like(quote_row.get("changePercent")),
        "volume": parse_int_like(quote_row.get("volume")),
        "open_interest": parse_int_like(quote_row.get("openInterest")),
        "bid": parse_float_like(quote_row.get("bid")),
        "ask": parse_float_like(quote_row.get("ask")),
        "limit_up_price": parse_float_like(quote_row.get("limitUpPrice")),
        "limit_down_price": parse_float_like(quote_row.get("limitDownPrice")),
        "market_status": str(quote_row.get("marketStatus", "")).strip() or None,
        "quote_update_time": parse_local_quote_time(quote_row.get("regularMarketTime")),
        "related_symbol": str(quote_row.get("relatedSymbol", "")).strip() or None,
        "related_symbol_name": str(quote_row.get("relatedSymbolName", "")).strip() or None,
        "source": "YAHOO_TW",
    }


def normalize_date_column(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty or "date" not in df.columns:
        return df.copy()

    normalized = df.copy()
    parsed_dates = pd.to_datetime(normalized["date"], errors="coerce")
    normalized = normalized.loc[parsed_dates.notna()].copy()
    normalized["date"] = parsed_dates.loc[parsed_dates.notna()].dt.strftime("%Y-%m-%d")
    normalized = normalized.sort_values("date").drop_duplicates("date", keep="last")
    return normalized.reset_index(drop=True)


def load_existing_dataset(output_path: Path) -> pd.DataFrame:
    if not output_path.exists() or output_path.stat().st_size == 0:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    try:
        df = pd.read_csv(output_path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    return normalize_date_column(df)


def merge_datasets(existing_df: pd.DataFrame, new_df: pd.DataFrame) -> pd.DataFrame:
    frames = [df for df in (existing_df, new_df) if not df.empty]
    if not frames:
        return pd.DataFrame(columns=OUTPUT_COLUMNS)
    merged = pd.concat(frames, ignore_index=True, sort=False)
    merged = normalize_date_column(merged)
    for column in OUTPUT_COLUMNS:
        if column not in merged.columns:
            merged[column] = pd.NA
    return merged.loc[:, OUTPUT_COLUMNS]


def resolve_output_path(args: argparse.Namespace, default_output_name: str) -> Path:
    output_dir = Path(args.output_dir)
    if args.output is None:
        return output_dir / default_output_name
    raw = Path(args.output)
    if raw.is_absolute():
        return raw
    if raw.parent == Path("."):
        return output_dir / raw.name
    return raw


def fetch_latest_row(symbol: str, timeout: float, retries: int) -> pd.DataFrame:
    response = get_response(YAHOO_FUTURES_PAGE_URL, timeout=timeout, retries=retries)
    response.encoding = response.apparent_encoding or response.encoding
    html = response.text
    payload = parse_root_payload(html)
    quote_rows = find_quote_list(payload)

    symbol_upper = symbol.upper()
    selected_row = next(
        (
            item
            for item in quote_rows
            if str(item.get("symbol", "")).upper() == symbol_upper
        ),
        None,
    )
    if selected_row is None:
        raise ValueError(f"Yahoo futures page did not include symbol '{symbol}'.")

    record = build_record(selected_row)
    return pd.DataFrame([record], columns=OUTPUT_COLUMNS)


def main() -> None:
    args = parse_args()
    symbol = args.symbol.strip().upper()
    config = SYMBOL_CONFIGS.get(
        symbol,
        {
            "symbol_name": symbol,
            "output_name": f"{symbol.replace('&', 'and').replace('@', 'at').lower()}_yahoo.csv",
        },
    )

    output_path = resolve_output_path(args, default_output_name=config["output_name"])
    output_path.parent.mkdir(parents=True, exist_ok=True)

    existing_df = load_existing_dataset(output_path)
    latest_df = fetch_latest_row(symbol=symbol, timeout=args.timeout, retries=args.retries)
    final_df = merge_datasets(existing_df=existing_df, new_df=latest_df)
    final_df.to_csv(output_path, index=False, encoding=args.encoding)

    print()
    print(f"=== {symbol} {config['symbol_name']} ===")
    print(f"Source page: {YAHOO_FUTURES_PAGE_URL}")
    print(f"Output file: {output_path.resolve()}")
    if existing_df.empty:
        print("Mode: initial snapshot")
    else:
        latest_existing = existing_df.iloc[-1]["date"]
        print(f"Mode: update latest trade date (existing latest: {latest_existing})")
    print(f"Saved {len(final_df)} rows.")
    print(f"Saved date range: {final_df.iloc[0]['date']} -> {final_df.iloc[-1]['date']}")
    print(f"Latest row refreshed: {latest_df.iloc[-1]['date']}")


if __name__ == "__main__":
    main()
