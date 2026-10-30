from __future__ import annotations

import argparse
import datetime as dt
import html
import json
import shutil
import subprocess
import time
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import quote, unquote

import pandas as pd
import requests


FUTURE_DATA_DIR = Path("future_data")
VIX_HISTORY_URL = "https://cdn.cboe.com/api/global/us_indices/daily_prices/VIX_History.csv"
CBOE_VX_PRODUCT_LIST_URL = (
    "https://www-api.cboe.com/us/futures/market_statistics/historical_data/product/list/VX/"
)
CBOE_CDN_BASE_URL = "https://cdn.cboe.com/"
FEAR_GREED_PAGE_URL = "https://edition.cnn.com/markets/fear-and-greed"
FEAR_GREED_GRAPH_URL = "https://production.dataviz.cnn.io/index/fearandgreed/graphdata"
YAHOO_CHART_URL_TEMPLATE = "https://query1.finance.yahoo.com/v8/finance/chart/{symbol}"
EDGE_CANDIDATE_PATHS = [
    Path(r"C:\Program Files (x86)\Microsoft\Edge\Application\msedge.exe"),
    Path(r"C:\Program Files\Microsoft\Edge\Application\msedge.exe"),
]

DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/135.0.0.0 Safari/537.36"
    ),
    "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

CNN_HEADERS = {
    "User-Agent": DEFAULT_HEADERS["User-Agent"],
    "Accept": "application/json,text/plain,*/*",
    "Referer": FEAR_GREED_PAGE_URL,
    "Origin": "https://edition.cnn.com",
}

SERIES_CONFIGS = {
    "VIX": {
        "output_name": "vix_index_cboe.csv",
        "description": "Cboe VIX index history",
        "columns": [
            "date",
            "open",
            "high",
            "low",
            "close",
            "source",
        ],
    },
    "FEAR_GREED": {
        "output_name": "fear_greed_cnn.csv",
        "description": "CNN Fear & Greed history",
        "columns": [
            "date",
            "score",
            "rating",
            "source",
        ],
    },
    "VIX_FUTURES": {
        "output_name": "vix_futures_front_cboe.csv",
        "description": "Cboe VIX front-month futures history",
        "columns": [
            "date",
            "contract_symbol",
            "contract_display",
            "contract_expiration",
            "open",
            "high",
            "low",
            "close",
            "settle",
            "change",
            "total_volume",
            "open_interest",
            "source",
        ],
    },
    "NASDAQ": {
        "output_name": "nasdaq_composite_yahoo.csv",
        "description": "Yahoo Finance Nasdaq Composite index history",
        "symbol": "^IXIC",
        "columns": [
            "date",
            "open",
            "high",
            "low",
            "close",
            "adjclose",
            "volume",
            "source",
        ],
    },
    "SP500": {
        "output_name": "sp500_index_yahoo.csv",
        "description": "Yahoo Finance S&P 500 index history",
        "symbol": "^GSPC",
        "columns": [
            "date",
            "open",
            "high",
            "low",
            "close",
            "adjclose",
            "volume",
            "source",
        ],
    },
    "DOW": {
        "output_name": "dow_jones_index_yahoo.csv",
        "description": "Yahoo Finance Dow Jones Industrial Average history",
        "symbol": "^DJI",
        "columns": [
            "date",
            "open",
            "high",
            "low",
            "close",
            "adjclose",
            "volume",
            "source",
        ],
    },
}


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch VIX, Fear & Greed, VIX futures, and major US index history."
        )
    )
    parser.add_argument(
        "--start-date",
        help=(
            "Optional start date in YYYY-MM-DD format. If omitted, existing CSV "
            "files are updated incrementally from their latest date."
        ),
    )
    parser.add_argument(
        "--end-date",
        default=dt.date.today().isoformat(),
        help="End date in YYYY-MM-DD format. Defaults to today.",
    )
    parser.add_argument(
        "--series",
        default="VIX,FEAR_GREED,VIX_FUTURES,NASDAQ,SP500,DOW",
        help=(
            "Comma-separated series. Supported: VIX, FEAR_GREED, "
            "VIX_FUTURES, NASDAQ, SP500, DOW."
        ),
    )
    parser.add_argument(
        "--output-dir",
        default=str(FUTURE_DATA_DIR),
        help="Directory for output CSV files. Defaults to future_data.",
    )
    parser.add_argument(
        "--timeout",
        type=float,
        default=20.0,
        help="HTTP timeout in seconds. Defaults to 20.",
    )
    parser.add_argument(
        "--browser-timeout",
        type=float,
        default=45.0,
        help=(
            "Headless browser wait time in seconds for CNN Fear & Greed fallback. "
            "Defaults to 45."
        ),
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


def parse_date(text: str) -> dt.date:
    normalized = text.strip().replace("/", "-")
    return dt.datetime.strptime(normalized, "%Y-%m-%d").date()


def parse_series_codes(text: str) -> list[str]:
    codes: list[str] = []
    for raw in text.split(","):
        code = raw.strip().upper()
        if not code:
            continue
        if code not in SERIES_CONFIGS:
            supported = ", ".join(SERIES_CONFIGS.keys())
            raise ValueError(f"Unsupported series '{code}'. Supported: {supported}")
        if code not in codes:
            codes.append(code)
    if not codes:
        raise ValueError("At least one series is required.")
    return codes


def get_response(
    url: str,
    timeout: float,
    retries: int,
    headers: dict[str, str] | None = None,
) -> requests.Response:
    last_error: Exception | None = None
    merged_headers = dict(DEFAULT_HEADERS)
    if headers:
        merged_headers.update(headers)

    for attempt in range(1, retries + 1):
        try:
            response = requests.get(url, headers=merged_headers, timeout=timeout)
            response.raise_for_status()
            return response
        except Exception as exc:
            last_error = exc
            if attempt == retries:
                break
            time.sleep(0.6 * attempt)

    assert last_error is not None
    raise last_error


def normalize_date_column(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df.copy()

    normalized = df.copy()
    parsed_dates = pd.to_datetime(normalized["date"], errors="coerce")
    normalized = normalized.loc[parsed_dates.notna()].copy()
    normalized["date"] = parsed_dates.loc[parsed_dates.notna()].dt.strftime("%Y-%m-%d")
    normalized = normalized.sort_values("date").drop_duplicates("date", keep="last")
    return normalized.reset_index(drop=True)


def filter_by_date_window(
    df: pd.DataFrame,
    start_date: dt.date | None,
    end_date: dt.date,
) -> pd.DataFrame:
    if df.empty:
        return df.copy()

    filtered = df.copy()
    date_values = pd.to_datetime(filtered["date"], errors="coerce").dt.date
    mask = date_values <= end_date
    if start_date is not None:
        mask &= date_values >= start_date
    filtered = filtered.loc[mask].copy()
    return normalize_date_column(filtered)


def load_existing_dataset(output_path: Path) -> pd.DataFrame:
    if not output_path.exists() or output_path.stat().st_size == 0:
        return pd.DataFrame()

    try:
        df = pd.read_csv(output_path)
    except pd.errors.EmptyDataError:
        return pd.DataFrame()

    if "date" not in df.columns:
        return pd.DataFrame()
    return normalize_date_column(df)


def resolve_incremental_start_date(existing_df: pd.DataFrame) -> dt.date | None:
    if existing_df.empty or "date" not in existing_df.columns:
        return None

    dates = pd.to_datetime(existing_df["date"], errors="coerce").dt.date.dropna()
    if dates.empty:
        return None
    return max(dates)


def merge_datasets(
    existing_df: pd.DataFrame,
    new_df: pd.DataFrame,
    output_columns: list[str],
) -> pd.DataFrame:
    if existing_df.empty:
        merged = new_df.copy()
    elif new_df.empty:
        merged = existing_df.copy()
    else:
        merged = pd.concat([existing_df, new_df], ignore_index=True, sort=False)

    if merged.empty:
        return pd.DataFrame(columns=output_columns)

    merged = normalize_date_column(merged)
    for column in output_columns:
        if column not in merged.columns:
            merged[column] = pd.NA
    return merged.loc[:, output_columns]


def save_dataset(df: pd.DataFrame, output_path: Path, encoding: str) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    df.to_csv(output_path, index=False, encoding=encoding)


def build_yahoo_chart_url(
    symbol: str,
    start_date: dt.date | None,
    end_date: dt.date,
) -> str:
    encoded_symbol = quote(symbol, safe="")
    base_url = YAHOO_CHART_URL_TEMPLATE.format(symbol=encoded_symbol)
    if start_date is None:
        return (
            f"{base_url}?interval=1d&range=max&includePrePost=false"
            "&events=div%2Csplits"
        )

    period1 = int(
        dt.datetime.combine(start_date, dt.time.min, tzinfo=dt.timezone.utc).timestamp()
    )
    period2_date = end_date + dt.timedelta(days=1)
    period2 = int(
        dt.datetime.combine(
            period2_date,
            dt.time.min,
            tzinfo=dt.timezone.utc,
        ).timestamp()
    )
    return (
        f"{base_url}?period1={period1}&period2={period2}&interval=1d"
        "&includePrePost=false&events=div%2Csplits"
    )


def normalize_yahoo_series(values: Any, expected_length: int) -> list[Any]:
    if not isinstance(values, list):
        return [pd.NA] * expected_length
    if len(values) >= expected_length:
        return values[:expected_length]
    return values + [pd.NA] * (expected_length - len(values))


def build_yahoo_index_dataframe(
    payload: dict[str, Any],
    symbol: str,
) -> pd.DataFrame:
    chart_payload = payload.get("chart", {})
    error_payload = chart_payload.get("error")
    if error_payload:
        message = error_payload.get("description") or error_payload.get("code") or "unknown"
        raise ValueError(f"Yahoo chart returned an error for {symbol}: {message}")

    results = chart_payload.get("result")
    if not isinstance(results, list) or not results:
        raise ValueError(f"Yahoo chart did not return result rows for {symbol}.")

    result = results[0]
    timestamps = result.get("timestamp")
    indicators = result.get("indicators", {})
    quote_items = indicators.get("quote")
    if not isinstance(timestamps, list) or not timestamps:
        raise ValueError(f"Yahoo chart did not return timestamps for {symbol}.")
    if not isinstance(quote_items, list) or not quote_items:
        raise ValueError(f"Yahoo chart did not return quote rows for {symbol}.")

    quote_data = quote_items[0]
    expected_length = len(timestamps)
    adjclose_items = indicators.get("adjclose")
    adjclose_values: Any = None
    if isinstance(adjclose_items, list) and adjclose_items:
        adjclose_values = adjclose_items[0].get("adjclose")

    df = pd.DataFrame(
        {
            "timestamp": timestamps,
            "open": normalize_yahoo_series(quote_data.get("open"), expected_length),
            "high": normalize_yahoo_series(quote_data.get("high"), expected_length),
            "low": normalize_yahoo_series(quote_data.get("low"), expected_length),
            "close": normalize_yahoo_series(quote_data.get("close"), expected_length),
            "adjclose": normalize_yahoo_series(adjclose_values, expected_length),
            "volume": normalize_yahoo_series(quote_data.get("volume"), expected_length),
        }
    )

    trade_timestamps = pd.to_datetime(df["timestamp"], unit="s", utc=True, errors="coerce")
    timezone_name = result.get("meta", {}).get("exchangeTimezoneName")
    if timezone_name:
        try:
            trade_timestamps = trade_timestamps.dt.tz_convert(timezone_name)
        except Exception:
            pass

    df["date"] = trade_timestamps.dt.strftime("%Y-%m-%d")
    numeric_columns = ["open", "high", "low", "close", "adjclose", "volume"]
    for column in numeric_columns:
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["source"] = "YAHOO"
    df = df.drop(columns=["timestamp"])
    df = df.loc[df["date"].notna()].copy()
    return normalize_date_column(df)


def fetch_yahoo_index_dataset(
    series_code: str,
    timeout: float,
    retries: int,
    start_date: dt.date | None,
    end_date: dt.date,
) -> pd.DataFrame:
    config = SERIES_CONFIGS[series_code]
    symbol = config["symbol"]
    url = build_yahoo_chart_url(symbol=symbol, start_date=start_date, end_date=end_date)
    response = get_response(url, timeout=timeout, retries=retries)
    payload = response.json()
    df = build_yahoo_index_dataframe(payload=payload, symbol=symbol)
    df = filter_by_date_window(df, start_date=start_date, end_date=end_date)
    return df.loc[:, config["columns"]]


def fetch_vix_dataset(timeout: float, retries: int) -> pd.DataFrame:
    response = get_response(VIX_HISTORY_URL, timeout=timeout, retries=retries)
    response.encoding = response.apparent_encoding or response.encoding

    df = pd.read_csv(StringIO(response.text))
    df = df.rename(
        columns={
            "DATE": "date",
            "OPEN": "open",
            "HIGH": "high",
            "LOW": "low",
            "CLOSE": "close",
        }
    )

    required = {"date", "open", "high", "low", "close"}
    missing = required - set(df.columns)
    if missing:
        missing_text = ", ".join(sorted(missing))
        raise KeyError(f"VIX dataset is missing required columns: {missing_text}")

    for column in ("open", "high", "low", "close"):
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["source"] = "CBOE"
    df = normalize_date_column(df)
    return df.loc[:, SERIES_CONFIGS["VIX"]["columns"]]


def normalize_rating(value: Any) -> str | None:
    if value is None or pd.isna(value):
        return None
    text = str(value).strip().replace("_", " ")
    if not text:
        return None
    return text.title()


def find_xy_history_data(value: Any) -> list[dict[str, Any]] | None:
    if isinstance(value, list):
        dict_items = [item for item in value if isinstance(item, dict)]
        if dict_items and all(("x" in item and "y" in item) for item in dict_items):
            return dict_items
        for item in dict_items:
            found = find_xy_history_data(item)
            if found is not None:
                return found
        return None

    if isinstance(value, dict):
        for nested in value.values():
            found = find_xy_history_data(nested)
            if found is not None:
                return found

    return None


def build_fear_greed_rows_from_series(
    series: list[dict[str, Any]],
    source: str,
) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for item in series:
        if not isinstance(item, dict):
            continue
        timestamp_ms = item.get("x")
        score = item.get("y")
        if timestamp_ms is None or score is None:
            continue
        timestamp = pd.to_datetime(timestamp_ms, unit="ms", utc=True, errors="coerce")
        if pd.isna(timestamp):
            continue
        rows.append(
            {
                "date": timestamp.strftime("%Y-%m-%d"),
                "score": float(score),
                "rating": normalize_rating(item.get("rating")),
                "source": source,
            }
        )
    return rows


def build_fear_greed_history_rows(payload: dict[str, Any]) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []

    historical = payload.get("fear_and_greed_historical", {})
    historical_data = historical.get("data") if isinstance(historical, dict) else None
    if not isinstance(historical_data, list):
        historical_data = find_xy_history_data(payload)
    if isinstance(historical_data, list):
        rows.extend(build_fear_greed_rows_from_series(historical_data, source="CNN"))

    current = payload.get("fear_and_greed", {})
    if isinstance(current, dict):
        timestamp_text = current.get("timestamp")
        score = current.get("score")
        if timestamp_text and score is not None:
            timestamp = pd.to_datetime(timestamp_text, utc=True, errors="coerce")
            if not pd.isna(timestamp):
                rows.append(
                    {
                        "date": timestamp.strftime("%Y-%m-%d"),
                        "score": float(score),
                        "rating": normalize_rating(current.get("rating")),
                        "source": "CNN",
                    }
                )

    return rows


def get_edge_executable() -> Path:
    edge_path = shutil.which("msedge")
    if edge_path:
        return Path(edge_path)

    for candidate in EDGE_CANDIDATE_PATHS:
        if candidate.exists():
            return candidate

    raise FileNotFoundError(
        "Microsoft Edge was not found for the Fear & Greed fallback fetch."
    )


def render_page_with_edge(url: str, timeout: float) -> str:
    edge_path = get_edge_executable()
    command = [
        str(edge_path),
        "--headless",
        "--disable-gpu",
        f"--virtual-time-budget={int(max(timeout, 1.0) * 1000)}",
        "--dump-dom",
        url,
    ]
    result = subprocess.run(
        command,
        check=True,
        capture_output=True,
        text=True,
        timeout=max(int(timeout) + 30, 60),
    )
    rendered_html = result.stdout.strip()
    if not rendered_html:
        raise ValueError("Headless Edge did not return rendered HTML.")
    return rendered_html


def extract_fear_greed_series_from_rendered_html(rendered_html: str) -> list[dict[str, Any]]:
    marker = 'data-timestamp-fear_and_greed_historical="'
    marker_index = rendered_html.find(marker)
    if marker_index == -1:
        raise ValueError("Rendered CNN page did not expose the Fear & Greed timeline.")

    prefix = rendered_html[:marker_index]
    data_instance_label = 'data-instance="'
    data_instance_index = prefix.rfind(data_instance_label)
    if data_instance_index == -1:
        raise ValueError("Rendered CNN page was missing the Fear & Greed chart payload.")

    payload_start = data_instance_index + len(data_instance_label)
    payload_end = rendered_html.find('"', payload_start)
    if payload_end == -1:
        raise ValueError("Rendered CNN page had an unterminated Fear & Greed payload.")

    encoded_payload = html.unescape(rendered_html[payload_start:payload_end])
    decoded_payload = json.loads(unquote(encoded_payload))

    history_series: list[dict[str, Any]] | None = None
    if isinstance(decoded_payload, dict):
        lines = decoded_payload.get("lines")
        if isinstance(lines, list):
            for line in lines:
                if not isinstance(line, dict):
                    continue
                data = line.get("data")
                if not isinstance(data, dict):
                    continue
                series = data.get("series")
                if isinstance(series, list):
                    history_series = series
                    break

    if history_series is None:
        history_series = find_xy_history_data(decoded_payload)
    if not isinstance(history_series, list):
        raise ValueError("Rendered CNN page did not contain usable Fear & Greed rows.")
    return history_series


def fetch_fear_greed_dataset(
    timeout: float,
    retries: int,
    browser_timeout: float,
) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    api_error: Exception | None = None

    try:
        response = get_response(
            FEAR_GREED_GRAPH_URL,
            timeout=timeout,
            retries=retries,
            headers=CNN_HEADERS,
        )
        payload = response.json()
        rows = build_fear_greed_history_rows(payload)
    except Exception as exc:
        api_error = exc

    if not rows:
        try:
            rendered_html = render_page_with_edge(
                FEAR_GREED_PAGE_URL,
                timeout=browser_timeout,
            )
            history_series = extract_fear_greed_series_from_rendered_html(rendered_html)
            rows = build_fear_greed_rows_from_series(history_series, source="CNN")
        except Exception as rendered_exc:
            if api_error is not None:
                raise RuntimeError(
                    "Fear & Greed fetch failed via both the CNN API and the "
                    "rendered-page fallback."
                ) from rendered_exc
            raise

    if not rows:
        raise ValueError("CNN Fear & Greed response did not contain historical rows.")

    df = pd.DataFrame(rows)
    df["score"] = pd.to_numeric(df["score"], errors="coerce")
    df = df.loc[df["score"].notna()].copy()
    df = normalize_date_column(df)
    return df.loc[:, SERIES_CONFIGS["FEAR_GREED"]["columns"]]


def fetch_vix_contract_catalog(timeout: float, retries: int) -> pd.DataFrame:
    response = get_response(CBOE_VX_PRODUCT_LIST_URL, timeout=timeout, retries=retries)
    payload = response.json()

    records: list[dict[str, Any]] = []
    for year_items in payload.values():
        if not isinstance(year_items, list):
            continue
        for item in year_items:
            if not isinstance(item, dict):
                continue
            records.append(item)

    if not records:
        raise ValueError("Cboe VX catalog did not return any contracts.")

    df = pd.DataFrame(records)
    df = df.rename(columns={"expire_date": "contract_expiration"})
    required = {"product_display", "contract_expiration", "duration_type", "path"}
    missing = required - set(df.columns)
    if missing:
        missing_text = ", ".join(sorted(missing))
        raise KeyError(f"VX catalog is missing required fields: {missing_text}")

    df["contract_expiration"] = pd.to_datetime(
        df["contract_expiration"],
        errors="coerce",
    ).dt.date
    df = df.loc[df["contract_expiration"].notna()].copy()
    df = df.loc[df["duration_type"].astype(str).str.upper() == "M"].copy()
    df = df.sort_values("contract_expiration").reset_index(drop=True)
    return df


def build_vx_contract_symbol(product_display: str) -> str:
    suffix = str(product_display).split("/")[-1].strip()
    if not suffix:
        return "VX"
    if suffix.startswith("VX"):
        return suffix
    return f"VX{suffix}"


def filter_vx_catalog_for_window(
    catalog_df: pd.DataFrame,
    start_date: dt.date | None,
    end_date: dt.date,
) -> pd.DataFrame:
    filtered = catalog_df.copy()
    filtered = filtered.loc[filtered["contract_expiration"] >= dt.date(2013, 1, 1)].copy()

    if start_date is not None:
        filtered = filtered.loc[filtered["contract_expiration"] >= start_date].copy()

    # We only need contracts that can become front month by the requested end date.
    filtered = filtered.loc[
        filtered["contract_expiration"] <= (end_date + dt.timedelta(days=370))
    ].copy()

    if filtered.empty:
        raise ValueError("No monthly VX contracts matched the requested date window.")
    return filtered.reset_index(drop=True)


def fetch_single_vx_contract(
    contract_meta: pd.Series,
    timeout: float,
    retries: int,
) -> pd.DataFrame:
    contract_path = str(contract_meta["path"]).lstrip("/")
    url = f"{CBOE_CDN_BASE_URL}{contract_path}"
    response = get_response(url, timeout=timeout, retries=retries)
    response.encoding = response.apparent_encoding or response.encoding

    df = pd.read_csv(StringIO(response.text))
    df = df.rename(
        columns={
            "Trade Date": "date",
            "Futures": "contract_display",
            "Open": "open",
            "High": "high",
            "Low": "low",
            "Close": "close",
            "Settle": "settle",
            "Change": "change",
            "Total Volume": "total_volume",
            "Open Interest": "open_interest",
        }
    )

    required = {
        "date",
        "contract_display",
        "open",
        "high",
        "low",
        "close",
        "settle",
        "change",
        "total_volume",
        "open_interest",
    }
    missing = required - set(df.columns)
    if missing:
        missing_text = ", ".join(sorted(missing))
        raise KeyError(f"VX contract file is missing required columns: {missing_text}")

    numeric_columns = [
        "open",
        "high",
        "low",
        "close",
        "settle",
        "change",
        "total_volume",
        "open_interest",
    ]
    for column in numeric_columns:
        df[column] = pd.to_numeric(df[column], errors="coerce")

    df["contract_symbol"] = build_vx_contract_symbol(contract_meta["product_display"])
    df["contract_expiration"] = pd.to_datetime(
        contract_meta["contract_expiration"],
        errors="coerce",
    ).strftime("%Y-%m-%d")
    df["source"] = "CBOE"
    df = normalize_date_column(df)
    return df


def fetch_vix_futures_dataset(
    timeout: float,
    retries: int,
    start_date: dt.date | None,
    end_date: dt.date,
) -> pd.DataFrame:
    catalog_df = fetch_vix_contract_catalog(timeout=timeout, retries=retries)
    contract_df = filter_vx_catalog_for_window(
        catalog_df,
        start_date=start_date,
        end_date=end_date,
    )

    frames: list[pd.DataFrame] = []
    for _, contract_meta in contract_df.iterrows():
        frames.append(
            fetch_single_vx_contract(
                contract_meta=contract_meta,
                timeout=timeout,
                retries=retries,
            )
        )

    if not frames:
        raise ValueError("No VX contract files were downloaded.")

    combined = pd.concat(frames, ignore_index=True, sort=False)
    combined = combined.loc[combined["date"].notna()].copy()
    combined["trade_date_obj"] = pd.to_datetime(combined["date"], errors="coerce").dt.date
    combined["contract_expiration_obj"] = pd.to_datetime(
        combined["contract_expiration"],
        errors="coerce",
    ).dt.date
    combined = combined.loc[
        combined["trade_date_obj"].notna() & combined["contract_expiration_obj"].notna()
    ].copy()
    combined = combined.loc[combined["trade_date_obj"] <= end_date].copy()
    if start_date is not None:
        combined = combined.loc[combined["trade_date_obj"] >= start_date].copy()

    # Front month is the monthly VX contract with the nearest expiration on or after
    # the trade date.
    combined = combined.loc[
        combined["contract_expiration_obj"] >= combined["trade_date_obj"]
    ].copy()
    combined = combined.sort_values(["date", "contract_expiration_obj"])
    combined = combined.drop_duplicates("date", keep="first")
    combined = normalize_date_column(combined)
    return combined.loc[:, SERIES_CONFIGS["VIX_FUTURES"]["columns"]]


def fetch_series_dataset(
    series_code: str,
    args: argparse.Namespace,
    fetch_start_date: dt.date | None,
    end_date: dt.date,
) -> pd.DataFrame:
    if series_code in {"NASDAQ", "SP500", "DOW"}:
        return fetch_yahoo_index_dataset(
            series_code=series_code,
            timeout=args.timeout,
            retries=args.retries,
            start_date=fetch_start_date,
            end_date=end_date,
        )
    if series_code == "VIX":
        return fetch_vix_dataset(timeout=args.timeout, retries=args.retries)
    if series_code == "FEAR_GREED":
        return fetch_fear_greed_dataset(
            timeout=args.timeout,
            retries=args.retries,
            browser_timeout=args.browser_timeout,
        )
    if series_code == "VIX_FUTURES":
        return fetch_vix_futures_dataset(
            timeout=args.timeout,
            retries=args.retries,
            start_date=fetch_start_date,
            end_date=end_date,
        )
    raise ValueError(f"Unsupported series '{series_code}'")


def process_series(
    series_code: str,
    args: argparse.Namespace,
    explicit_start_date: dt.date | None,
    end_date: dt.date,
) -> None:
    config = SERIES_CONFIGS[series_code]
    output_path = Path(args.output_dir) / config["output_name"]
    output_columns = config["columns"]

    existing_df = load_existing_dataset(output_path) if explicit_start_date is None else pd.DataFrame()
    incremental_start_date = (
        resolve_incremental_start_date(existing_df)
        if explicit_start_date is None
        else None
    )

    fetch_start_date = explicit_start_date or incremental_start_date
    fetched_df = fetch_series_dataset(
        series_code=series_code,
        args=args,
        fetch_start_date=fetch_start_date,
        end_date=end_date,
    )

    if explicit_start_date is not None:
        final_df = filter_by_date_window(
            fetched_df,
            start_date=explicit_start_date,
            end_date=end_date,
        )
        mode = "window overwrite"
    else:
        update_df = filter_by_date_window(
            fetched_df,
            start_date=incremental_start_date,
            end_date=end_date,
        )
        final_df = merge_datasets(
            existing_df=existing_df,
            new_df=update_df,
            output_columns=output_columns,
        )
        if existing_df.empty:
            mode = "initial full fetch"
        else:
            mode = "incremental update"

    save_dataset(final_df, output_path=output_path, encoding=args.encoding)

    print()
    print(f"=== {series_code} ===")
    print(f"Description: {config['description']}")
    print(f"Mode: {mode}")
    print(f"Output file: {output_path.resolve()}")
    if final_df.empty:
        print("Saved 0 rows. No data matched the requested date window.")
        return

    print(f"Saved {len(final_df)} rows.")
    print(f"Saved date range: {final_df.iloc[0]['date']} -> {final_df.iloc[-1]['date']}")
    if explicit_start_date is None and not existing_df.empty:
        latest_existing = incremental_start_date.isoformat() if incremental_start_date else "N/A"
        print(f"Updated from existing latest date: {latest_existing}")


def main() -> None:
    args = parse_args()
    explicit_start_date = parse_date(args.start_date) if args.start_date else None
    end_date = parse_date(args.end_date)
    if explicit_start_date is not None and explicit_start_date > end_date:
        raise ValueError("start-date must be earlier than or equal to end-date.")

    series_codes = parse_series_codes(args.series)
    for series_code in series_codes:
        process_series(
            series_code=series_code,
            args=args,
            explicit_start_date=explicit_start_date,
            end_date=end_date,
        )


if __name__ == "__main__":
    main()
