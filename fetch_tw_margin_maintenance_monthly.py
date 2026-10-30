from __future__ import annotations

import argparse
import csv
import datetime as dt
import re
import time
from io import StringIO
from pathlib import Path
from typing import Any
from urllib.parse import quote
from urllib.request import Request, urlopen


FUTURE_DATA_DIR = Path("future_data")
DAILY_OUTPUT_NAME = "tw_margin_maintenance_daily.csv"
MONTHLY_OUTPUT_NAME = "tw_margin_maintenance_monthly.csv"
DEFAULT_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
        "AppleWebKit/537.36 (KHTML, like Gecko) "
        "Chrome/135.0.0.0 Safari/537.36"
    ),
    "Accept": "text/csv,text/html,application/xhtml+xml,application/xml;q=0.9,*/*;q=0.8",
}

MONTHLY_OUTPUT_COLUMNS = [
    "month",
    "trade_date",
    "twse_collateral_value",
    "tpex_collateral_value",
    "total_collateral_value",
    "twse_margin_balance_amount",
    "tpex_margin_balance_amount",
    "total_margin_balance_amount",
    "maintenance_ratio_pct",
    "status",
    "source_note",
]
DAILY_OUTPUT_COLUMNS = [column for column in MONTHLY_OUTPUT_COLUMNS if column != "month"]


class DataUnavailable(Exception):
    """Raised when an official source has no parseable data for a date."""


class SimpleResponse:
    def __init__(self, content: bytes) -> None:
        self.content = content


def parse_args() -> argparse.Namespace:
    parser = argparse.ArgumentParser(
        description=(
            "Fetch official TWSE/TPEx data and calculate daily or monthly "
            "Taiwan stock market margin maintenance ratio."
        )
    )
    parser.add_argument(
        "--frequency",
        choices=("daily", "monthly"),
        default="daily",
        help="Output frequency. Defaults to daily.",
    )
    parser.add_argument(
        "--start-date",
        default="2000-01-01",
        help="Daily mode start date in YYYY-MM-DD format. Defaults to 2000-01-01.",
    )
    parser.add_argument(
        "--end-date",
        default=dt.date.today().isoformat(),
        help="Daily mode end date in YYYY-MM-DD format. Defaults to today.",
    )
    parser.add_argument(
        "--start-month",
        default="2000-01",
        help="Start month in YYYY-MM format. Defaults to 2000-01.",
    )
    parser.add_argument(
        "--end-month",
        default=dt.date.today().strftime("%Y-%m"),
        help="End month in YYYY-MM format. Defaults to current month.",
    )
    parser.add_argument(
        "--output-dir",
        default=str(FUTURE_DATA_DIR),
        help="Directory for output CSV files. Defaults to future_data.",
    )
    parser.add_argument(
        "--output",
        help=(
            "Output CSV file name or path. Relative file names are saved under "
            "output-dir. Defaults depend on frequency."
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
        "--lookback-days",
        type=int,
        default=10,
        help="Maximum calendar days to look back from month end. Defaults to 10.",
    )
    parser.add_argument(
        "--encoding",
        default="utf-8-sig",
        help="Output CSV encoding. Defaults to utf-8-sig.",
    )
    return parser.parse_args()


def parse_month(text: str) -> dt.date:
    return dt.datetime.strptime(text.strip(), "%Y-%m").date().replace(day=1)


def parse_date(text: str) -> dt.date:
    normalized = text.strip().replace("/", "-")
    return dt.datetime.strptime(normalized, "%Y-%m-%d").date()


def iter_dates(start_date: dt.date, end_date: dt.date) -> list[dt.date]:
    if start_date > end_date:
        raise ValueError("start-date must not be after end-date.")

    dates: list[dt.date] = []
    cursor = start_date
    while cursor <= end_date:
        dates.append(cursor)
        cursor += dt.timedelta(days=1)
    return dates


def iter_months(start_month: dt.date, end_month: dt.date) -> list[dt.date]:
    if start_month > end_month:
        raise ValueError("start-month must not be after end-month.")

    months: list[dt.date] = []
    cursor = start_month
    while cursor <= end_month:
        months.append(cursor)
        if cursor.month == 12:
            cursor = dt.date(cursor.year + 1, 1, 1)
        else:
            cursor = dt.date(cursor.year, cursor.month + 1, 1)
    return months


def month_end(month: dt.date) -> dt.date:
    if month.month == 12:
        next_month = dt.date(month.year + 1, 1, 1)
    else:
        next_month = dt.date(month.year, month.month + 1, 1)
    return next_month - dt.timedelta(days=1)


def ymd(value: dt.date) -> str:
    return value.strftime("%Y%m%d")


def roc_date(value: dt.date) -> str:
    return f"{value.year - 1911}/{value.month:02d}/{value.day:02d}"


def get_response(url: str, timeout: float, retries: int) -> SimpleResponse:
    last_error: Exception | None = None
    for attempt in range(1, retries + 1):
        try:
            request = Request(url, headers=DEFAULT_HEADERS)
            with urlopen(request, timeout=timeout) as response:
                content = response.read()
            if not content:
                raise DataUnavailable("empty response")
            return SimpleResponse(content)
        except Exception as exc:
            last_error = exc
            if attempt == retries:
                break
            time.sleep(0.6 * attempt)

    assert last_error is not None
    raise last_error


def decode_response(response: SimpleResponse) -> str:
    for encoding in ("utf-8-sig", "utf-8", "big5", "cp950"):
        try:
            text = response.content.decode(encoding)
        except UnicodeDecodeError:
            continue
        if "�" not in text:
            return text
    return response.content.decode("utf-8", errors="replace")


def fetch_first_text(urls: list[str], timeout: float, retries: int) -> tuple[str, str]:
    errors: list[str] = []
    for url in urls:
        try:
            response = get_response(url, timeout, retries)
            text = decode_response(response)
            if source_has_no_data(text):
                raise DataUnavailable("official source returned no data")
            return text, url
        except Exception as exc:
            errors.append(f"{url}: {exc}")
    raise DataUnavailable("; ".join(errors[-2:]))


def source_has_no_data(text: str) -> bool:
    compact = re.sub(r"\s+", "", text)
    no_data_markers = (
        "很抱歉",
        "查無資料",
        "無資料",
        "NoData",
        "nodata",
        "日期錯誤",
        "資料日期",
    )
    if "證券代號" in text or "代號" in text:
        return False
    return any(marker in compact for marker in no_data_markers)


def clean_cell(value: Any) -> str:
    text = "" if value is None else str(value)
    text = text.strip().strip('"').strip()
    if text.startswith("="):
        text = text[1:]
    text = text.strip().strip('"').strip()
    return text


def parse_number(value: Any) -> float | None:
    text = clean_cell(value)
    if not text or text in {"-", "--", "X", "除權", "除息"}:
        return None
    text = text.replace(",", "").replace("%", "").replace(" ", "")
    text = re.sub(r"[^\d.\-]", "", text)
    if text in {"", "-", ".", "-."}:
        return None
    try:
        return float(text)
    except ValueError:
        return None


def normalize_symbol(value: Any) -> str:
    return clean_cell(value).replace(" ", "")


def read_csv_rows(text: str) -> list[list[str]]:
    rows: list[list[str]] = []
    for row in csv.reader(StringIO(text)):
        cleaned = [clean_cell(cell) for cell in row]
        if any(cell for cell in cleaned):
            rows.append(cleaned)
    return rows


def build_header(rows: list[list[str]], header_index: int) -> list[str]:
    header = rows[header_index]
    if header_index == 0:
        return header

    group_row = rows[header_index - 1]
    if not any(cell for cell in group_row):
        return header
    if any("資料日期" in cell for cell in group_row):
        return header

    groups: list[str] = []
    current_group = ""
    for index in range(len(header)):
        if index < len(group_row) and group_row[index]:
            current_group = group_row[index]
        groups.append(current_group)

    combined: list[str] = []
    for group, column in zip(groups, header):
        if not group or group in {"股票", "證券"} or not column:
            combined.append(column)
        elif group in column:
            combined.append(column)
        else:
            combined.append(f"{group}{column}")
    return combined


def rows_to_table(rows: list[list[str]], header_predicate: Any) -> list[dict[str, str]]:
    header_index = None
    for index, row in enumerate(rows):
        if header_predicate(row):
            header_index = index
            break
    if header_index is None:
        raise DataUnavailable("table header not found")

    header = build_header(rows, header_index)
    width = len(header)
    data_rows: list[list[str]] = []
    for row in rows[header_index + 1 :]:
        if len(row) < 2:
            continue
        if len(row) != width:
            if data_rows:
                break
            continue
        data_rows.append(row)

    if not data_rows:
        raise DataUnavailable("table rows not found")
    return [dict(zip(header, row)) for row in data_rows]


def strip_html_to_csv_like(text: str) -> str:
    text = re.sub(r"(?is)<br\s*/?>", "\n", text)
    text = re.sub(r"(?is)</tr>", "\n", text)
    text = re.sub(r"(?is)</t[dh]>", ",", text)
    text = re.sub(r"(?is)<[^>]+>", "", text)
    return text.replace("&nbsp;", " ").replace("&amp;", "&")


def find_column(columns: list[str], required: list[str], excluded: list[str] | None = None) -> str | None:
    excluded = excluded or []
    for column in columns:
        normalized = re.sub(r"\s+", "", column)
        if all(token in normalized for token in required) and not any(
            token in normalized for token in excluded
        ):
            return column
    return None


def parse_stock_table(
    text: str,
    symbol_tokens: list[str],
    value_tokens: list[str],
    excluded_value_tokens: list[str] | None = None,
) -> dict[str, float]:
    rows = read_csv_rows(text)
    try:
        table = rows_to_table(
            rows,
            lambda row: any("證券代號" in cell or cell == "代號" for cell in row),
        )
    except DataUnavailable:
        table = rows_to_table(
            read_csv_rows(strip_html_to_csv_like(text)),
            lambda row: any("證券代號" in cell or cell == "代號" for cell in row),
        )

    columns = list(table[0].keys())
    symbol_col = find_column(columns, symbol_tokens)
    value_col = find_column(columns, value_tokens, excluded_value_tokens)
    if symbol_col is None or value_col is None:
        raise DataUnavailable(
            f"required columns not found: symbol={symbol_col}, value={value_col}"
        )

    out: dict[str, float] = {}
    for row in table:
        symbol = normalize_symbol(row.get(symbol_col))
        value = parse_number(row.get(value_col))
        if value is None:
            continue
        if not re.match(r"^\d{4,6}[A-Z]?$", symbol):
            continue
        out[symbol] = value

    if not out:
        raise DataUnavailable("stock rows were empty after parsing")
    return out


def parse_price_table(text: str) -> dict[str, float]:
    return parse_stock_table(text, ["代號"], ["收盤"])


def parse_margin_share_table(text: str) -> dict[str, float]:
    try:
        table = parse_stock_table(
            text,
            ["代號"],
            ["融資", "餘額"],
            excluded_value_tokens=["前日", "昨日", "限額", "比率", "使用率", "現金"],
        )
    except DataUnavailable:
        table = parse_stock_table(
            text,
            ["代號"],
            ["資餘額"],
            excluded_value_tokens=["前", "限額", "使用率"],
        )
    return {symbol: round(value) for symbol, value in table.items()}


def amount_multiplier(label: str) -> float:
    normalized = re.sub(r"\s+", "", label)
    if "億元" in normalized:
        return 100_000_000.0
    if "百萬元" in normalized:
        return 1_000_000.0
    if "萬元" in normalized:
        return 10_000.0
    if "仟元" in normalized or "千元" in normalized:
        return 1_000.0
    return 1.0


def parse_margin_balance_amount(text: str) -> float | None:
    rows = read_csv_rows(text) + read_csv_rows(strip_html_to_csv_like(text))
    best: float | None = None
    for row in rows:
        for index, cell in enumerate(row):
            normalized = re.sub(r"\s+", "", cell)
            if "融資" not in normalized:
                continue
            if not any(token in normalized for token in ("金額", "餘額", "融資金")):
                continue
            if any(token in normalized for token in ("限額", "比率", "使用率", "買進", "賣出")):
                continue
            window = row[index + 1 : index + 5]
            for candidate in window:
                number = parse_number(candidate)
                if number is None or number <= 0:
                    continue
                amount = number * amount_multiplier(cell)
                if best is None or amount > best:
                    best = amount

    return best


def calculate_collateral_value(price_map: dict[str, float], margin_map: dict[str, float]) -> float:
    total = 0.0
    for symbol, margin_balance_lots in margin_map.items():
        close = price_map.get(symbol)
        if close is None or margin_balance_lots <= 0 or close <= 0:
            continue
        total += margin_balance_lots * 1000.0 * close
    if total <= 0:
        raise DataUnavailable("no overlapping price/margin rows")
    return total


def twse_price_urls(trade_date: dt.date) -> list[str]:
    date = ymd(trade_date)
    return [
        f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={date}&type=ALLBUT0999&response=csv",
        f"https://www.twse.com.tw/exchangeReport/MI_INDEX?response=csv&date={date}&type=ALLBUT0999",
        f"https://www.twse.com.tw/rwd/zh/afterTrading/MI_INDEX?date={date}&type=ALL&response=csv",
        f"https://www.twse.com.tw/exchangeReport/MI_INDEX?response=csv&date={date}&type=ALL",
    ]


def twse_margin_urls(trade_date: dt.date) -> list[str]:
    date = ymd(trade_date)
    return [
        f"https://www.twse.com.tw/rwd/zh/marginTrading/MI_MARGN?date={date}&selectType=ALL&response=csv",
        f"https://www.twse.com.tw/exchangeReport/MI_MARGN?response=csv&date={date}&selectType=ALL",
    ]


def tpex_price_urls(trade_date: dt.date) -> list[str]:
    roc = quote(roc_date(trade_date), safe="")
    return [
        f"https://www.tpex.org.tw/www/zh-tw/afterTrading/otc?date={roc}&type=EW&response=csv",
        f"https://www.tpex.org.tw/web/stock/aftertrading/daily_close_quotes/stk_quote_result.php?l=zh-tw&o=csv&d={roc}&s=0,asc,0",
        f"https://hist.tpex.org.tw/hist/STOCK/AFTERTRADING/DAILY_CLOSE_QUOTES/RSTA3104_{trade_date.year - 1911:03d}{trade_date.month:02d}{trade_date.day:02d}.HTML",
    ]


def tpex_margin_urls(trade_date: dt.date) -> list[str]:
    roc = quote(roc_date(trade_date), safe="")
    return [
        f"https://www.tpex.org.tw/www/zh-tw/margin/marginBalance?date={roc}&id=&response=csv",
        f"https://www.tpex.org.tw/web/stock/margin_trading/margin_balance/margin_bal_result.php?d={roc}&l=zh-tw&o=csv&s=0",
        f"https://hist.tpex.org.tw/hist/STOCK/MARGIN_TRADING/MARGIN_BALANCE/RSTA3106_{trade_date.year - 1911:03d}{trade_date.month:02d}{trade_date.day:02d}.HTML",
    ]


def market_values(
    price_urls: list[str],
    margin_urls: list[str],
    timeout: float,
    retries: int,
) -> tuple[float, float, str]:
    price_text, price_url = fetch_first_text(price_urls, timeout, retries)
    margin_text, margin_url = fetch_first_text(margin_urls, timeout, retries)

    price_map = parse_price_table(price_text)
    margin_map = parse_margin_share_table(margin_text)
    collateral_value = calculate_collateral_value(price_map, margin_map)
    margin_amount = parse_margin_balance_amount(margin_text)
    if margin_amount is None or margin_amount <= 0:
        raise DataUnavailable("margin balance amount was not parseable from official data")
    return collateral_value, float(margin_amount), f"price={price_url}; margin={margin_url}"


def unavailable_row(month: dt.date, note: str) -> dict[str, Any]:
    return {
        "month": month.strftime("%Y-%m"),
        "trade_date": "",
        "twse_collateral_value": "",
        "tpex_collateral_value": "",
        "total_collateral_value": "",
        "twse_margin_balance_amount": "",
        "tpex_margin_balance_amount": "",
        "total_margin_balance_amount": "",
        "maintenance_ratio_pct": "",
        "status": "unavailable",
        "source_note": note,
    }


def valid_daily_row(
    trade_date: dt.date,
    twse_collateral: float,
    tpex_collateral: float,
    twse_amount: float,
    tpex_amount: float,
    note: str,
) -> dict[str, Any]:
    total_collateral = twse_collateral + tpex_collateral
    total_amount = twse_amount + tpex_amount
    ratio = total_collateral / total_amount * 100.0 if total_amount > 0 else None
    return {
        "trade_date": trade_date.isoformat(),
        "twse_collateral_value": round(twse_collateral, 2),
        "tpex_collateral_value": round(tpex_collateral, 2),
        "total_collateral_value": round(total_collateral, 2),
        "twse_margin_balance_amount": round(twse_amount, 2),
        "tpex_margin_balance_amount": round(tpex_amount, 2),
        "total_margin_balance_amount": round(total_amount, 2),
        "maintenance_ratio_pct": round(ratio, 4) if ratio is not None else "",
        "status": "ok",
        "source_note": note,
    }


def valid_monthly_row(month: dt.date, daily_row: dict[str, Any]) -> dict[str, Any]:
    return {"month": month.strftime("%Y-%m"), **daily_row}


def calculate_trade_date(trade_date: dt.date, args: argparse.Namespace) -> dict[str, Any]:
    twse_collateral, twse_amount, twse_note = market_values(
        twse_price_urls(trade_date),
        twse_margin_urls(trade_date),
        args.timeout,
        args.retries,
    )
    tpex_collateral, tpex_amount, tpex_note = market_values(
        tpex_price_urls(trade_date),
        tpex_margin_urls(trade_date),
        args.timeout,
        args.retries,
    )
    return valid_daily_row(
        trade_date,
        twse_collateral,
        tpex_collateral,
        twse_amount,
        tpex_amount,
        f"TWSE: {twse_note} | TPEx: {tpex_note}",
    )


def calculate_month(month: dt.date, args: argparse.Namespace) -> dict[str, Any]:
    latest = min(month_end(month), dt.date.today())
    errors: list[str] = []
    for offset in range(args.lookback_days + 1):
        trade_date = latest - dt.timedelta(days=offset)
        if trade_date.month != month.month:
            break
        if trade_date.weekday() >= 5:
            continue

        try:
            return valid_monthly_row(month, calculate_trade_date(trade_date, args))
        except Exception as exc:
            errors.append(f"{trade_date.isoformat()}: {exc}")

    note = "No complete official TWSE+TPEx data found within lookback window."
    if errors:
        note = f"{note} Last error: {errors[-1]}"
    return unavailable_row(month, note)


def calculate_daily_rows(start_date: dt.date, end_date: dt.date, args: argparse.Namespace) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for trade_date in iter_dates(start_date, end_date):
        if trade_date.weekday() >= 5:
            print(f"Skipping {trade_date.isoformat()} (weekend)")
            continue

        print(f"Processing {trade_date.isoformat()}...")
        try:
            rows.append(calculate_trade_date(trade_date, args))
        except Exception as exc:
            print(f"Skipping {trade_date.isoformat()} ({exc})")
    return rows


def calculate_monthly_rows(start_month: dt.date, end_month: dt.date, args: argparse.Namespace) -> list[dict[str, Any]]:
    rows: list[dict[str, Any]] = []
    for month in iter_months(start_month, end_month):
        print(f"Processing {month:%Y-%m}...")
        rows.append(calculate_month(month, args))
    return rows


def resolve_output_path(output_dir: str, output: str | None, frequency: str) -> Path:
    out_dir = Path(output_dir)
    if output:
        out_path = Path(output)
        if not out_path.is_absolute():
            out_path = out_dir / out_path
        return out_path
    if frequency == "monthly":
        return out_dir / MONTHLY_OUTPUT_NAME
    return out_dir / DAILY_OUTPUT_NAME


def main() -> None:
    args = parse_args()
    if args.frequency == "monthly":
        start_month = parse_month(args.start_month)
        end_month = parse_month(args.end_month)
        rows = calculate_monthly_rows(start_month, end_month, args)
        output_columns = MONTHLY_OUTPUT_COLUMNS
    else:
        start_date = parse_date(args.start_date)
        end_date = parse_date(args.end_date)
        rows = calculate_daily_rows(start_date, end_date, args)
        output_columns = DAILY_OUTPUT_COLUMNS

    output_path = resolve_output_path(args.output_dir, args.output, args.frequency)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with open(output_path, "w", newline="", encoding=args.encoding) as f:
        writer = csv.DictWriter(f, fieldnames=output_columns)
        writer.writeheader()
        writer.writerows(rows)
    print(f"Saved {len(rows)} rows to {output_path}")


if __name__ == "__main__":
    main()
