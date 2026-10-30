from __future__ import annotations

import argparse
import concurrent.futures as cf
import datetime as dt
import threading
import time
from io import StringIO
from pathlib import Path
from typing import Any

import pandas as pd
import requests


CONTRACTS_URL = "https://www.taifex.com.tw/cht/3/futContractsDate"
MARKET_URL = "https://www.taifex.com.tw/cht/3/futDailyMarketReport"
FUTURE_DATA_DIR = Path("future_data")
INSTITUTIONAL_IDENTITIES = ("自營商", "投信", "外資")
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/135.0.0.0 Safari/537.36"
    )
}

COMMODITY_CONFIGS = {
    "TXF": {
        "contracts_code": "TXF",
        "market_code": "TX",
        "name": "臺股期貨",
        "output_name": "txf_retail_ratio_taifex.csv",
        "earliest_start_date": "2023-05-02",
    },
    "MXF": {
        "contracts_code": "MXF",
        "market_code": "MTX",
        "name": "小型臺指期貨",
        "output_name": "mxf_retail_ratio_taifex.csv",
        "earliest_start_date": "2023-05-02",
    },
    "TMF": {
        "contracts_code": "TMF",
        "market_code": "TMF",
        "name": "微型臺指期貨",
        "output_name": "tmf_retail_ratio_taifex.csv",
        "earliest_start_date": "2024-07-29",
    },
}
DEFAULT_COMMODITY_CODES = ("TXF", "MXF", "TMF")

OUTPUT_COLUMN_ORDER = [
    "date",
    "front_contract",
    "front_contract_close",
    "front_contract_settlement",
    "front_contract_open_interest",
    "total_open_interest",
    "total_volume",
    "institutional_long_open_interest",
    "institutional_short_open_interest",
    "dealer_long_open_interest",
    "dealer_short_open_interest",
    "investment_trust_long_open_interest",
    "investment_trust_short_open_interest",
    "foreign_long_open_interest",
    "foreign_short_open_interest",
    "retail_long_est",
    "retail_short_est",
    "retail_net_open_interest",
    "retail_long_short_ratio_pct",
    "formula_note",
]

OUTPUT_COLUMN_LABELS = {
    "date": "日期",
    "front_contract": "近月合約",
    "front_contract_close": "近月收盤價",
    "front_contract_settlement": "近月結算價",
    "front_contract_open_interest": "近月未平倉量",
    "total_open_interest": "全市場未平倉量",
    "total_volume": "全市場成交量",
    "institutional_long_open_interest": "三大法人多方未平倉口數",
    "institutional_short_open_interest": "三大法人空方未平倉口數",
    "dealer_long_open_interest": "自營商多方未平倉口數",
    "dealer_short_open_interest": "自營商空方未平倉口數",
    "investment_trust_long_open_interest": "投信多方未平倉口數",
    "investment_trust_short_open_interest": "投信空方未平倉口數",
    "foreign_long_open_interest": "外資多方未平倉口數",
    "foreign_short_open_interest": "外資空方未平倉口數",
    "retail_long_est": "散戶做多估算口數",
    "retail_short_est": "散戶做空估算口數",
    "retail_net_open_interest": "散戶多空淨口數",
    "retail_long_short_ratio_pct": "散戶多空比百分比",
    "formula_note": "公式說明",
}

INPUT_COLUMN_ALIASES = {
    "日期": "date",
    "近月合約": "front_contract",
    "近月收盤價": "front_contract_close",
    "近月結算價": "front_contract_settlement",
    "近月未平倉量": "front_contract_open_interest",
    "全市場未平倉量": "total_open_interest",
    "全市場成交量": "total_volume",
    "三大法人多方未平倉口數": "institutional_long_open_interest",
    "三大法人空方未平倉口數": "institutional_short_open_interest",
    "自營商多方未平倉口數": "dealer_long_open_interest",
    "自營商空方未平倉口數": "dealer_short_open_interest",
    "投信多方未平倉口數": "investment_trust_long_open_interest",
    "投信空方未平倉口數": "investment_trust_short_open_interest",
    "外資多方未平倉口數": "foreign_long_open_interest",
    "外資空方未平倉口數": "foreign_short_open_interest",
    "散戶做多估算口數": "retail_long_est",
    "散戶做空估算口數": "retail_short_est",
    "散戶多空淨口數": "retail_net_open_interest",
    "散戶多空比百分比": "retail_long_short_ratio_pct",
    "公式說明": "formula_note",
}

_THREAD_LOCAL = threading.local()


def formula_note_text() -> str:
    return (
        "((全市場未平倉量 - 三大法人多方未平倉口數) - "
        "(全市場未平倉量 - 三大法人空方未平倉口數)) / "
        "全市場未平倉量 * 100"
    )


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch TAIFEX official futures data and back-calculate the retail "
            "long/short ratio used by WantGoo."
        )
    )
    parser.add_argument(
        "--start-date",
        help=(
            "Start date in YYYY-MM-DD format. If omitted, the script starts "
            "from the earliest supported date for that commodity, updates "
            "through end-date, and "
            "fills any missing dates in the output file."
        ),
    )
    parser.add_argument(
        "--end-date",
        default=dt.date.today().isoformat(),
        help="End date in YYYY-MM-DD format. Defaults to today.",
    )
    parser.add_argument(
        "--commodities",
        default=",".join(DEFAULT_COMMODITY_CODES),
        help="Comma-separated commodity codes. Supported: TXF, MXF, TMF.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(FUTURE_DATA_DIR),
        help="Directory for output CSV files. Defaults to future_data.",
    )
    parser.add_argument(
        "--output",
        help=(
            "Output CSV file name or path. Only valid when a single commodity "
            "is selected. Relative file names are saved under output-dir."
        ),
    )
    parser.add_argument(
        "--workers",
        type=int,
        default=4,
        help="Number of worker threads. Defaults to 4.",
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
        help="Retry count for transient HTTP or parsing failures. Defaults to 3.",
    )
    parser.add_argument(
        "--include-weekends",
        action="store_true",
        help="Also probe Saturdays and Sundays. By default weekends are skipped.",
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


def parse_commodity_codes(text: str) -> list[str]:
    codes: list[str] = []
    for raw in text.split(","):
        code = raw.strip().upper()
        if not code:
            continue
        if code not in COMMODITY_CONFIGS:
            supported = ", ".join(COMMODITY_CONFIGS.keys())
            raise ValueError(f"Unsupported commodity code '{code}'. Supported: {supported}")
        if code not in codes:
            codes.append(code)
    if not codes:
        raise ValueError("At least one commodity code is required.")
    return codes


def resolve_date_window(
    start_date_text: str | None,
    end_date_text: str,
    existing_df: pd.DataFrame,
    commodity_config: dict[str, str],
) -> tuple[dt.date, dt.date, str]:
    end_date = parse_date(end_date_text)

    if start_date_text:
        start_date = parse_date(start_date_text)
        mode = "manual"
    else:
        start_date = parse_date(commodity_config["earliest_start_date"])
        if existing_df.empty:
            mode = "auto_full_history"
        else:
            mode = "auto_full_history_and_fill_gaps"

    return start_date, end_date, mode


def resolve_output_path(
    output_arg: str | None,
    output_dir_arg: str,
    default_output_name: str,
) -> Path:
    output_dir = Path(output_dir_arg)
    if output_arg is None:
        return output_dir / default_output_name
    raw = Path(output_arg)
    if raw.is_absolute():
        return raw
    if raw.parent == Path("."):
        return output_dir / raw.name
    return raw


def iter_dates(
    start_date: dt.date,
    end_date: dt.date,
    include_weekends: bool = False,
) -> list[dt.date]:
    dates: list[dt.date] = []
    current = start_date
    while current <= end_date:
        if include_weekends or current.weekday() < 5:
            dates.append(current)
        current += dt.timedelta(days=1)
    return dates


def get_session() -> requests.Session:
    session = getattr(_THREAD_LOCAL, "session", None)
    if session is None:
        session = requests.Session()
        session.headers.update(DEFAULT_HEADERS)
        _THREAD_LOCAL.session = session
    return session


def post_html(url: str, payload: dict[str, Any], timeout: float, retries: int) -> str:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            response = get_session().post(url, data=payload, timeout=timeout)
            response.raise_for_status()
            response.encoding = response.apparent_encoding or response.encoding
            return response.text
        except Exception as exc:
            last_error = exc
            if attempt == retries:
                break
            time.sleep(0.6 * attempt)
    assert last_error is not None
    raise last_error


def clean_label(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.replace("\xa0", "")
    text = text.replace("\u3000", "")
    text = text.replace("\r", "")
    text = text.replace("\n", "")
    text = text.replace("*", "")
    text = text.strip()
    return text.replace(" ", "")


def is_empty_level(value: Any) -> bool:
    text = clean_label(value)
    return not text or text.lower() == "nan" or text.startswith("Unnamed:")


def flatten_columns(columns: Any) -> list[str]:
    if isinstance(columns, pd.MultiIndex):
        flattened: list[str] = []
        for column in columns:
            parts = [clean_label(part) for part in column if not is_empty_level(part)]
            flattened.append("_".join(parts))
        return flattened
    return [clean_label(column) for column in columns]


def parse_html_tables(html: str) -> list[pd.DataFrame]:
    return pd.read_html(StringIO(html), thousands=",")


def table_has_no_data(df: pd.DataFrame) -> bool:
    if df.empty:
        return True
    text = " ".join(df.astype(str).fillna("").to_numpy().ravel())
    return "查無資料" in text


def normalize_table(df: pd.DataFrame) -> pd.DataFrame:
    normalized = df.copy()
    normalized.columns = flatten_columns(normalized.columns)
    return normalized


def to_float(value: Any) -> float | None:
    if pd.isna(value):
        return None
    if isinstance(value, (int, float)):
        return float(value)
    text = str(value).strip()
    if not text or text in {"-", "--"}:
        return None
    text = text.replace(",", "")
    text = text.replace("▲", "")
    text = text.replace("▼", "-")
    text = text.replace("%", "")
    return float(text)


def to_int(value: Any) -> int | None:
    number = to_float(value)
    if number is None:
        return None
    return int(round(number))


def normalize_contract_month(value: Any) -> str:
    if pd.isna(value):
        return ""
    text = str(value).strip()
    if text.endswith(".0"):
        text = text[:-2]
    return text


def rename_input_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    renamed = df.copy()
    renamed.columns = [INPUT_COLUMN_ALIASES.get(column, column) for column in renamed.columns]
    return renamed


def normalize_dataset(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    df = rename_input_columns(df)
    if "date" not in df.columns:
        raise KeyError("Existing CSV does not contain a 'date' column.")

    normalized = df.copy()
    parsed_dates = pd.to_datetime(normalized["date"], errors="coerce")
    normalized = normalized.loc[parsed_dates.notna()].copy()
    normalized["date"] = parsed_dates.loc[parsed_dates.notna()].dt.strftime("%Y-%m-%d")
    normalized = normalized.sort_values("date").drop_duplicates("date", keep="last")
    if "formula_note" in normalized.columns:
        normalized["formula_note"] = formula_note_text()
    normalized = normalized.reset_index(drop=True)
    return normalized


def load_existing_dataset(output_path: Path) -> pd.DataFrame:
    if not output_path.exists():
        return pd.DataFrame()
    df = pd.read_csv(output_path)
    return normalize_dataset(df)


def plan_fetch_dates(
    start_date: dt.date,
    end_date: dt.date,
    existing_df: pd.DataFrame,
    include_weekends: bool,
) -> list[dt.date]:
    requested_dates = iter_dates(
        start_date,
        end_date,
        include_weekends=include_weekends,
    )
    if existing_df.empty:
        return requested_dates

    existing_date_set = {
        date_value.isoformat()
        for date_value in pd.to_datetime(existing_df["date"]).dt.date
    }
    return [
        trade_date
        for trade_date in requested_dates
        if trade_date.isoformat() not in existing_date_set
    ]


def merge_datasets(existing_df: pd.DataFrame, new_df: pd.DataFrame) -> pd.DataFrame:
    frames = [df for df in (existing_df, new_df) if not df.empty]
    if not frames:
        return pd.DataFrame()
    combined = pd.concat(frames, ignore_index=True, sort=False)
    return normalize_dataset(combined)


def make_export_dataframe(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return df.copy()

    ordered_columns = [column for column in OUTPUT_COLUMN_ORDER if column in df.columns]
    export_df = df.loc[:, ordered_columns].copy()
    export_df = export_df.rename(columns=OUTPUT_COLUMN_LABELS)
    return export_df


def save_dataset(df: pd.DataFrame, output_path: Path, encoding: str) -> None:
    export_df = make_export_dataframe(df)
    export_df.to_csv(output_path, index=False, encoding=encoding)


def fetch_market_snapshot(
    trade_date: dt.date,
    commodity_config: dict[str, str],
    timeout: float,
    retries: int,
) -> dict[str, Any] | None:
    payload = {
        "queryType": "2",
        "marketCode": "0",
        "dateaddcnt": "",
        "commodity_id": commodity_config["market_code"],
        "commodity_id2": "",
        "queryDate": trade_date.strftime("%Y/%m/%d"),
        "MarketCode": "0",
        "commodity_idt": commodity_config["market_code"],
        "commodity_id2t": "",
        "commodity_id2t2": "",
    }
    html = post_html(MARKET_URL, payload, timeout, retries)
    try:
        tables = parse_html_tables(html)
    except ValueError:
        return None

    if not tables:
        return None

    df = normalize_table(tables[0])
    if table_has_no_data(df) or "契約" not in df.columns:
        return None

    contract_rows = df[df["契約"] == commodity_config["market_code"]].copy()
    if contract_rows.empty:
        return None

    front_row = contract_rows.iloc[0]
    summary_rows = df[df["契約"].isna()].copy()

    total_open_interest = None
    total_volume = None
    if not summary_rows.empty:
        total_open_interest = to_int(summary_rows["未沖銷契約量"].iloc[-1])
        total_volume = to_int(summary_rows["合計成交量"].iloc[-1])

    if total_open_interest is None:
        total_open_interest = int(
            contract_rows["未沖銷契約量"].map(lambda value: to_int(value) or 0).sum()
        )
    if total_volume is None:
        total_volume = int(
            contract_rows["合計成交量"].map(lambda value: to_int(value) or 0).sum()
        )

    last_price = to_float(front_row["最後成交價"])
    settlement_price = to_float(front_row["結算價"])

    return {
        "front_contract": normalize_contract_month(front_row["到期月份(週別)"]),
        "front_contract_close": last_price if last_price is not None else settlement_price,
        "front_contract_settlement": settlement_price,
        "front_contract_open_interest": to_int(front_row["未沖銷契約量"]),
        "total_volume": total_volume,
        "total_open_interest": total_open_interest,
    }


def fetch_institutional_snapshot(
    trade_date: dt.date,
    commodity_config: dict[str, str],
    timeout: float,
    retries: int,
) -> dict[str, Any] | None:
    payload = {
        "queryType": "1",
        "goDay": "",
        "doQuery": "1",
        "dateaddcnt": "",
        "queryDate": trade_date.strftime("%Y/%m/%d"),
        "commodityId": commodity_config["contracts_code"],
    }
    html = post_html(CONTRACTS_URL, payload, timeout, retries)
    try:
        tables = parse_html_tables(html)
    except ValueError:
        return None

    if not tables:
        return None

    df = normalize_table(tables[0])
    if table_has_no_data(df):
        return None

    product_rows = df[
        (df["商品名稱"] == commodity_config["name"])
        & (df["身份別"].isin(INSTITUTIONAL_IDENTITIES))
    ].copy()
    if product_rows.empty:
        return None

    long_open_interest = int(
        product_rows["未平倉餘額_多方_口數"].map(lambda value: to_int(value) or 0).sum()
    )
    short_open_interest = int(
        product_rows["未平倉餘額_空方_口數"].map(lambda value: to_int(value) or 0).sum()
    )

    identity_breakdown = {
        str(row["身份別"]): {
            "long_open_interest": to_int(row["未平倉餘額_多方_口數"]) or 0,
            "short_open_interest": to_int(row["未平倉餘額_空方_口數"]) or 0,
        }
        for _, row in product_rows.iterrows()
    }

    return {
        "institutional_long_open_interest": long_open_interest,
        "institutional_short_open_interest": short_open_interest,
        "dealer_long_open_interest": identity_breakdown.get("自營商", {}).get(
            "long_open_interest", 0
        ),
        "dealer_short_open_interest": identity_breakdown.get("自營商", {}).get(
            "short_open_interest", 0
        ),
        "investment_trust_long_open_interest": identity_breakdown.get("投信", {}).get(
            "long_open_interest", 0
        ),
        "investment_trust_short_open_interest": identity_breakdown.get("投信", {}).get(
            "short_open_interest", 0
        ),
        "foreign_long_open_interest": identity_breakdown.get("外資", {}).get(
            "long_open_interest", 0
        ),
        "foreign_short_open_interest": identity_breakdown.get("外資", {}).get(
            "short_open_interest", 0
        ),
    }


def fetch_day_record(
    trade_date: dt.date,
    commodity_config: dict[str, str],
    timeout: float,
    retries: int,
) -> tuple[str, dict[str, Any] | None]:
    market = fetch_market_snapshot(
        trade_date,
        commodity_config=commodity_config,
        timeout=timeout,
        retries=retries,
    )
    if market is None:
        return "no_data", None

    institutional = fetch_institutional_snapshot(
        trade_date,
        commodity_config=commodity_config,
        timeout=timeout,
        retries=retries,
    )
    if institutional is None:
        return "no_data", None

    total_open_interest = market["total_open_interest"]
    institutional_long_open_interest = institutional["institutional_long_open_interest"]
    institutional_short_open_interest = institutional["institutional_short_open_interest"]

    retail_long_est = total_open_interest - institutional_long_open_interest
    retail_short_est = total_open_interest - institutional_short_open_interest
    retail_net_open_interest = retail_long_est - retail_short_est
    ratio = None
    if total_open_interest:
        ratio = retail_net_open_interest / total_open_interest * 100.0

    record = {
        "date": trade_date.isoformat(),
        "front_contract": market["front_contract"],
        "front_contract_close": market["front_contract_close"],
        "front_contract_settlement": market["front_contract_settlement"],
        "front_contract_open_interest": market["front_contract_open_interest"],
        "total_open_interest": total_open_interest,
        "total_volume": market["total_volume"],
        "institutional_long_open_interest": institutional_long_open_interest,
        "institutional_short_open_interest": institutional_short_open_interest,
        "dealer_long_open_interest": institutional["dealer_long_open_interest"],
        "dealer_short_open_interest": institutional["dealer_short_open_interest"],
        "investment_trust_long_open_interest": institutional[
            "investment_trust_long_open_interest"
        ],
        "investment_trust_short_open_interest": institutional[
            "investment_trust_short_open_interest"
        ],
        "foreign_long_open_interest": institutional["foreign_long_open_interest"],
        "foreign_short_open_interest": institutional["foreign_short_open_interest"],
        "retail_long_est": retail_long_est,
        "retail_short_est": retail_short_est,
        "retail_net_open_interest": retail_net_open_interest,
        "retail_long_short_ratio_pct": ratio,
        "formula_note": formula_note_text(),
    }
    return "ok", record


def build_dataset_for_dates(
    dates: list[dt.date],
    commodity_config: dict[str, str],
    workers: int,
    timeout: float,
    retries: int,
) -> tuple[pd.DataFrame, dict[str, int], list[str]]:
    records: list[dict[str, Any]] = []
    errors: list[str] = []
    stats = {"requested_days": len(dates), "ok": 0, "no_data": 0, "error": 0}

    if not dates:
        return pd.DataFrame(), stats, errors

    with cf.ThreadPoolExecutor(max_workers=max(1, workers)) as executor:
        future_map = {
            executor.submit(
                fetch_day_record,
                trade_date,
                commodity_config,
                timeout,
                retries,
            ): trade_date
            for trade_date in dates
        }
        for index, future in enumerate(cf.as_completed(future_map), start=1):
            trade_date = future_map[future]
            try:
                status, record = future.result()
                stats[status] += 1
                if record is not None:
                    records.append(record)
            except Exception as exc:
                stats["error"] += 1
                errors.append(f"{trade_date.isoformat()}: {exc}")

            if index % 25 == 0 or index == len(future_map):
                print(f"Processed {index}/{len(future_map)} dates...")

    df = pd.DataFrame(records)
    if not df.empty:
        df = normalize_dataset(df)
    return df, stats, errors


def build_dataset(
    start_date: dt.date,
    end_date: dt.date,
    commodity_config: dict[str, str],
    workers: int,
    timeout: float,
    retries: int,
    include_weekends: bool,
) -> tuple[pd.DataFrame, dict[str, int], list[str]]:
    dates = iter_dates(start_date, end_date, include_weekends=include_weekends)
    return build_dataset_for_dates(
        dates=dates,
        commodity_config=commodity_config,
        workers=workers,
        timeout=timeout,
        retries=retries,
    )


def process_commodity(
    commodity_code: str,
    commodity_config: dict[str, str],
    args: argparse.Namespace,
    output_override: str | None,
) -> None:
    output_path = resolve_output_path(
        output_arg=output_override,
        output_dir_arg=args.output_dir,
        default_output_name=commodity_config["output_name"],
    )
    output_path.parent.mkdir(parents=True, exist_ok=True)

    existing_df = load_existing_dataset(output_path)
    start_date, end_date, mode = resolve_date_window(
        start_date_text=args.start_date,
        end_date_text=args.end_date,
        existing_df=existing_df,
        commodity_config=commodity_config,
    )
    if start_date > end_date:
        raise ValueError("start-date must be earlier than or equal to end-date.")

    requested_dates = iter_dates(
        start_date,
        end_date,
        include_weekends=args.include_weekends,
    )
    fetch_dates = plan_fetch_dates(
        start_date=start_date,
        end_date=end_date,
        existing_df=existing_df,
        include_weekends=args.include_weekends,
    )

    print()
    print(f"=== {commodity_code} {commodity_config['name']} ===")
    print(f"Output file: {output_path.resolve()}")
    print(f"Run mode: {mode}")
    print(f"Requested window: {start_date.isoformat()} -> {end_date.isoformat()}")
    if not existing_df.empty:
        print(
            "Existing stored range: "
            f"{existing_df.iloc[0]['date']} -> {existing_df.iloc[-1]['date']} "
            f"({len(existing_df)} rows)"
        )
    else:
        print("Existing stored range: none")

    print(f"Requested trading days to consider: {len(requested_dates)}")
    print(f"New dates to fetch: {len(fetch_dates)}")

    if fetch_dates:
        print(
            f"Fetch window: {fetch_dates[0].isoformat()} -> "
            f"{fetch_dates[-1].isoformat()}"
        )
        new_df, stats, errors = build_dataset_for_dates(
            dates=fetch_dates,
            commodity_config=commodity_config,
            workers=args.workers,
            timeout=args.timeout,
            retries=args.retries,
        )
    else:
        print("All requested dates are already covered by the existing file. Skip fetching.")
        new_df = pd.DataFrame()
        stats = {"requested_days": 0, "ok": 0, "no_data": 0, "error": 0}
        errors = []

    combined_df = merge_datasets(existing_df, new_df)

    if not combined_df.empty:
        save_dataset(combined_df, output_path=output_path, encoding=args.encoding)
        print(f"Saved {len(combined_df)} total rows to {output_path.resolve()}")
        print(
            "Saved date range: "
            f"{combined_df.iloc[0]['date']} -> {combined_df.iloc[-1]['date']}"
        )
    else:
        print("No rows available to save.")

    print(
        "Fetch stats: "
        f"requested_days={stats['requested_days']}, "
        f"ok={stats['ok']}, "
        f"no_data={stats['no_data']}, "
        f"errors={stats['error']}"
    )

    if errors:
        print("Errors:")
        for message in errors[:20]:
            print(f"  {message}")
        if len(errors) > 20:
            print(f"  ... {len(errors) - 20} more")


def main() -> None:
    args = parse_args()
    commodity_codes = parse_commodity_codes(args.commodities)

    if args.output and len(commodity_codes) > 1:
        raise ValueError(
            "--output can only be used when a single commodity is selected. "
            "Use --output-dir for multiple commodities."
        )

    for commodity_code in commodity_codes:
        commodity_config = COMMODITY_CONFIGS[commodity_code]
        output_override = args.output if len(commodity_codes) == 1 else None
        process_commodity(
            commodity_code=commodity_code,
            commodity_config=commodity_config,
            args=args,
            output_override=output_override,
        )


if __name__ == "__main__":
    main()
