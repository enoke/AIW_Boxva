from __future__ import annotations

import datetime as dt
import threading
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Callable, Sequence

import pandas as pd

import fetch_tw_margin_maintenance_monthly as fmm
import kline_data_updater as ku
import kline_viewer as kv


TWII_SYMBOL = "^TWII"
DAILY_CACHE_NAME = "tw_margin_maintenance_daily.csv"
DAILY_CACHE_COLUMNS = list(fmm.DAILY_OUTPUT_COLUMNS)
STOCK_MARGIN_CACHE_NAME = "tw_stock_margin_lots_daily.csv"
STOCK_MARGIN_CACHE_COLUMNS = [
    "trade_date",
    "symbol",
    "margin_lots",
    "market",
    "status",
    "source_note",
]
STOCK_MARGIN_MERGED_COLUMNS = [
    "date",
    "symbol",
    "stock_high",
    "stock_low",
    "stock_close",
    "stock_avg_price",
    "estimated_margin_cost_price",
    "estimated_margin_cost",
    "margin_lots",
    "margin_lots_delta",
    "estimated_margin_maintenance_ratio_pct",
    "market",
    "status",
    "source_note",
]
RETRY_UNAVAILABLE_LOOKBACK_DAYS = 14
ANALYSIS_HORIZONS = (20, 60, 120, 240)
THRESHOLD_SUMMARY_COLUMNS = [
    "horizon_days",
    "signals",
    "evaluable_signals",
    "avg_return_pct",
    "median_return_pct",
    "win_rate_pct",
    "avg_max_down_pct",
    "median_max_down_pct",
    "worst_max_down_pct",
    "best_return_pct",
    "worst_return_pct",
]
THRESHOLD_ENTRY_BASE_COLUMNS = [
    "signal_date",
    "signal_ratio_pct",
    "entry_date",
    "entry_open",
]
THRESHOLD_ENTRY_COLUMNS = THRESHOLD_ENTRY_BASE_COLUMNS + [
    column
    for horizon in ANALYSIS_HORIZONS
    for column in (
        f"exit_date_{horizon}d",
        f"return_{horizon}d_pct",
        f"max_down_{horizon}d_pct",
    )
]
MERGED_COLUMNS = [
    "date",
    "twii_open",
    "twii_high",
    "twii_low",
    "twii_close",
    "maintenance_ratio_pct",
    "total_collateral_value",
    "total_margin_balance_amount",
    "twse_collateral_value",
    "tpex_collateral_value",
    "twse_margin_balance_amount",
    "tpex_margin_balance_amount",
    "status",
    "source_note",
]

ProgressCallback = Callable[[dict[str, Any]], None]


def _normalize_date(value: dt.date | dt.datetime | pd.Timestamp | str) -> dt.date:
    if isinstance(value, dt.datetime):
        return value.date()
    if isinstance(value, dt.date):
        return value
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        raise ValueError(f"Invalid date: {value}")
    return pd.Timestamp(ts).date()


def _iter_dates(start_date: dt.date, end_date: dt.date) -> list[dt.date]:
    if start_date > end_date:
        raise ValueError("start_date must not be after end_date.")
    days: list[dt.date] = []
    cursor = start_date
    while cursor <= end_date:
        days.append(cursor)
        cursor += dt.timedelta(days=1)
    return days


def _cache_path(base_dir: Path | str) -> Path:
    return Path(base_dir) / "future_data" / DAILY_CACHE_NAME


def _stock_margin_cache_path(base_dir: Path | str) -> Path:
    return Path(base_dir) / "future_data" / STOCK_MARGIN_CACHE_NAME


def _twii_csv_path(base_dir: Path | str) -> Path:
    return Path(base_dir) / "data_S" / "DK" / f"{TWII_SYMBOL}.csv"


def _stock_csv_path(base_dir: Path | str, symbol: str) -> Path:
    return Path(base_dir) / "data_S" / "DK" / f"{symbol}.csv"


def _all_txt_path(base_dir: Path | str) -> Path:
    return Path(base_dir) / "stock_data" / "ALL.txt"


def _empty_cache_df() -> pd.DataFrame:
    return pd.DataFrame(columns=DAILY_CACHE_COLUMNS)


def _empty_stock_margin_cache_df() -> pd.DataFrame:
    return pd.DataFrame(columns=STOCK_MARGIN_CACHE_COLUMNS)


def _empty_merged_df() -> pd.DataFrame:
    return pd.DataFrame(columns=MERGED_COLUMNS)


def _empty_stock_margin_merged_df() -> pd.DataFrame:
    return pd.DataFrame(columns=STOCK_MARGIN_MERGED_COLUMNS)


def _retry_unavailable_cutoff(end_date: dt.date) -> dt.date:
    return min(end_date, dt.date.today()) - dt.timedelta(days=RETRY_UNAVAILABLE_LOOKBACK_DAYS)


def _completed_cache_mask(df: pd.DataFrame, retry_from: dt.date) -> pd.Series:
    if df is None or df.empty:
        return pd.Series(dtype=bool)

    trade_dates = pd.to_datetime(df["trade_date"], errors="coerce").dt.date
    status = df["status"].fillna("").astype(str).str.strip().str.lower()
    source_note = df["source_note"].fillna("").astype(str).str.strip().str.lower()
    recent_retryable_unavailable = (
        status.ne("ok")
        & source_note.ne("weekend")
        & trade_dates.notna()
        & trade_dates.ge(retry_from)
    )
    return status.eq("ok") | source_note.eq("weekend") | ~recent_retryable_unavailable


def _normalize_financing_ratio(value: float | int | str | None) -> float:
    num = pd.to_numeric(value, errors="coerce")
    if pd.isna(num):
        return float("nan")
    ratio = float(num)
    if ratio > 1.0:
        ratio = ratio / 100.0
    return ratio if ratio > 0 else float("nan")


def _add_stock_margin_cost_price_columns(df: pd.DataFrame, financing_ratio: float) -> pd.DataFrame:
    if df is None or df.empty:
        return df

    out = df.sort_values(["date", "symbol"]).drop_duplicates(subset=["date", "symbol"], keep="last").reset_index(drop=True)
    lots_values = pd.to_numeric(out["margin_lots"], errors="coerce")
    avg_values = pd.to_numeric(out["stock_avg_price"], errors="coerce")

    deltas: list[float] = []
    cost_prices: list[float] = []
    prev_lots = 0.0
    prev_cost_price = float("nan")

    for lots_raw, avg_raw in zip(lots_values, avg_values):
        lots = float(lots_raw) if pd.notna(lots_raw) else float("nan")
        avg_price = float(avg_raw) if pd.notna(avg_raw) else float("nan")
        if not pd.notna(lots):
            deltas.append(float("nan"))
            cost_prices.append(float("nan"))
            continue

        delta = lots - prev_lots
        deltas.append(delta)

        if lots <= 0:
            cost_price = float("nan")
        elif prev_lots <= 0 or not pd.notna(prev_cost_price):
            cost_price = avg_price if pd.notna(avg_price) else float("nan")
        elif delta > 0:
            if pd.notna(avg_price):
                cost_price = ((prev_cost_price * prev_lots) + (delta * avg_price)) / lots
            else:
                cost_price = prev_cost_price
        else:
            cost_price = prev_cost_price

        cost_prices.append(cost_price)
        prev_lots = max(lots, 0.0)
        prev_cost_price = cost_price

    out["margin_lots_delta"] = deltas
    out["estimated_margin_cost_price"] = cost_prices
    out["estimated_margin_cost"] = (
        pd.to_numeric(out["margin_lots"], errors="coerce")
        * 1000.0
        * pd.to_numeric(out["estimated_margin_cost_price"], errors="coerce")
    )
    ratio = _normalize_financing_ratio(financing_ratio)
    if pd.notna(ratio):
        out["estimated_margin_maintenance_ratio_pct"] = (
            pd.to_numeric(out["stock_close"], errors="coerce")
            / (pd.to_numeric(out["estimated_margin_cost_price"], errors="coerce") * ratio)
            * 100.0
        )
    else:
        out["estimated_margin_maintenance_ratio_pct"] = pd.NA
    return out


def _empty_threshold_summary_df() -> pd.DataFrame:
    return pd.DataFrame(columns=THRESHOLD_SUMMARY_COLUMNS)


def _empty_threshold_entries_df() -> pd.DataFrame:
    return pd.DataFrame(columns=THRESHOLD_ENTRY_COLUMNS)


def _normalize_cache_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return _empty_cache_df()

    out = df.copy()
    for column in DAILY_CACHE_COLUMNS:
        if column not in out.columns:
            out[column] = ""
    out = out.loc[:, DAILY_CACHE_COLUMNS]
    out["trade_date"] = pd.to_datetime(out["trade_date"], errors="coerce").dt.date
    out = out.dropna(subset=["trade_date"])
    out["trade_date"] = out["trade_date"].map(lambda value: value.isoformat())
    out = out.drop_duplicates(subset=["trade_date"], keep="last")
    out = out.sort_values("trade_date").reset_index(drop=True)
    return out


def _normalize_stock_margin_cache_df(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return _empty_stock_margin_cache_df()

    out = df.copy()
    for column in STOCK_MARGIN_CACHE_COLUMNS:
        if column not in out.columns:
            out[column] = ""
    out = out.loc[:, STOCK_MARGIN_CACHE_COLUMNS]
    out["trade_date"] = pd.to_datetime(out["trade_date"], errors="coerce").dt.date
    out["symbol"] = out["symbol"].fillna("").astype(str).str.strip()
    out = out.dropna(subset=["trade_date"])
    out = out[out["symbol"].ne("")]
    out["trade_date"] = out["trade_date"].map(lambda value: value.isoformat())
    out["margin_lots"] = pd.to_numeric(out["margin_lots"], errors="coerce")
    out["market"] = out["market"].fillna("").astype(str).str.strip()
    out["status"] = out["status"].fillna("").astype(str).str.strip().replace("", "ok")
    out["source_note"] = out["source_note"].fillna("").astype(str).str.strip()
    out = out.drop_duplicates(subset=["trade_date", "symbol"], keep="last")
    out = out.sort_values(["trade_date", "symbol"]).reset_index(drop=True)
    return out


def load_margin_cache(base_dir: Path | str) -> pd.DataFrame:
    path = _cache_path(base_dir)
    if not path.exists():
        return _empty_cache_df()
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except pd.errors.EmptyDataError:
        return _empty_cache_df()
    return _normalize_cache_df(df)


def load_stock_margin_cache(base_dir: Path | str) -> pd.DataFrame:
    path = _stock_margin_cache_path(base_dir)
    if not path.exists():
        return _empty_stock_margin_cache_df()
    try:
        df = pd.read_csv(path, encoding="utf-8-sig")
    except pd.errors.EmptyDataError:
        return _empty_stock_margin_cache_df()
    return _normalize_stock_margin_cache_df(df)


def save_margin_cache(base_dir: Path | str, df: pd.DataFrame) -> Path:
    path = _cache_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = _normalize_cache_df(df)
    out.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def save_stock_margin_cache(base_dir: Path | str, df: pd.DataFrame) -> Path:
    path = _stock_margin_cache_path(base_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    out = _normalize_stock_margin_cache_df(df)
    out.to_csv(path, index=False, encoding="utf-8-sig")
    return path


def load_tw_stock_symbols(base_dir: Path | str) -> list[str]:
    path = _all_txt_path(base_dir)
    if not path.exists():
        return []

    symbols: list[str] = []
    seen: set[str] = set()
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        for line in f:
            symbol = line.strip()
            if not symbol or symbol.startswith("#") or not symbol.isdigit():
                continue
            if symbol in seen:
                continue
            seen.add(symbol)
            symbols.append(symbol)
    return symbols


def _unavailable_daily_row(trade_date: dt.date, note: str) -> dict[str, Any]:
    row = {column: "" for column in DAILY_CACHE_COLUMNS}
    row["trade_date"] = trade_date.isoformat()
    row["status"] = "unavailable"
    row["source_note"] = note
    return row


def _stock_margin_row(
    trade_date: dt.date,
    symbol: str,
    margin_lots: float | int | None,
    market: str,
    status: str,
    note: str,
) -> dict[str, Any]:
    return {
        "trade_date": trade_date.isoformat(),
        "symbol": str(symbol).strip(),
        "margin_lots": "" if margin_lots is None else round(float(margin_lots), 4),
        "market": market,
        "status": status,
        "source_note": note,
    }


def _unavailable_stock_margin_rows(
    trade_date: dt.date,
    symbols: Sequence[str],
    note: str,
) -> list[dict[str, Any]]:
    return [
        _stock_margin_row(trade_date, symbol, None, "", "unavailable", note)
        for symbol in symbols
    ]


def _emit(progress_callback: ProgressCallback | None, **payload: Any) -> None:
    if progress_callback is not None:
        progress_callback(payload)


def _cancelled(cancel_event: threading.Event | None) -> bool:
    return bool(cancel_event is not None and cancel_event.is_set())


def fetch_stock_margin_lots_for_date(
    trade_date: dt.date,
    symbols: Sequence[str],
    timeout: float = 20.0,
    retries: int = 3,
) -> list[dict[str, Any]]:
    target_symbols = [str(symbol).strip() for symbol in symbols if str(symbol).strip()]
    if not target_symbols:
        return []

    market_maps: list[tuple[str, dict[str, float], str]] = []
    errors: list[str] = []
    for market, urls in (
        ("TWSE", fmm.twse_margin_urls(trade_date)),
        ("TPEx", fmm.tpex_margin_urls(trade_date)),
    ):
        try:
            text, url = fmm.fetch_first_text(urls, timeout, retries)
            margin_map = fmm.parse_margin_share_table(text)
        except Exception as exc:
            errors.append(f"{market}: {exc}")
            continue
        market_maps.append((market, margin_map, url))

    if not market_maps:
        raise fmm.DataUnavailable("; ".join(errors) or "no stock margin rows")

    rows: list[dict[str, Any]] = []
    error_note = f"; partial errors: {' | '.join(errors)}" if errors else ""
    for symbol in target_symbols:
        matched = False
        for market, margin_map, url in market_maps:
            if symbol not in margin_map:
                continue
            rows.append(
                _stock_margin_row(
                    trade_date,
                    symbol,
                    margin_map[symbol],
                    market,
                    "ok",
                    f"{market}: margin={url}{error_note}",
                )
            )
            matched = True
            break
        if not matched:
            note = "not found in official margin rows"
            if errors:
                note = f"{note}; partial errors: {' | '.join(errors)}"
            rows.append(_stock_margin_row(trade_date, symbol, None, "", "unavailable", note))

    return rows


def update_stock_margin_lots_dataset(
    base_dir: Path | str,
    start_date: dt.date | dt.datetime | pd.Timestamp | str,
    end_date: dt.date | dt.datetime | pd.Timestamp | str,
    timeout: float = 20.0,
    retries: int = 3,
    progress_callback: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
    symbols: Sequence[str] | None = None,
) -> dict[str, Any]:
    """Update per-stock Taiwan margin balance lots cache for the selected symbols."""

    base_path = Path(base_dir)
    start = _normalize_date(start_date)
    end = min(_normalize_date(end_date), dt.date.today())
    if start > end:
        raise ValueError("start_date must not be after end_date.")

    target_symbols = list(symbols) if symbols is not None else load_tw_stock_symbols(base_path)
    target_symbols = [str(symbol).strip() for symbol in target_symbols if str(symbol).strip()]
    if not target_symbols:
        raise ValueError("No Taiwan stock symbols found in stock_data/ALL.txt.")
    target_set = set(target_symbols)

    cache = load_stock_margin_cache(base_path)
    cached_by_date: dict[str, set[str]] = {}
    if not cache.empty:
        complete_cache = cache.loc[_completed_cache_mask(cache, _retry_unavailable_cutoff(end))]
        for trade_date, group in complete_cache.groupby("trade_date"):
            cached_by_date[str(trade_date)] = set(group["symbol"].astype(str))

    target_dates = _iter_dates(start, end)
    missing_dates = [
        day
        for day in target_dates
        if not target_set.issubset(cached_by_date.get(day.isoformat(), set()))
    ]
    skipped = len(target_dates) - len(missing_dates)
    updated_dates = 0
    rows_written = 0
    errors = 0

    if not missing_dates:
        _emit(progress_callback, phase="done", message="Stock margin cache is already up to date.")

    for index, trade_date in enumerate(missing_dates, start=1):
        if _cancelled(cancel_event):
            break

        _emit(
            progress_callback,
            phase="fetch",
            date=trade_date.isoformat(),
            index=index,
            total=len(missing_dates),
            updated=updated_dates,
            rows=rows_written,
            errors=errors,
            message=f"Fetching stock margin {trade_date.isoformat()} ({index}/{len(missing_dates)})",
        )

        if trade_date.weekday() >= 5:
            rows = _unavailable_stock_margin_rows(trade_date, target_symbols, "weekend")
        else:
            try:
                rows = fetch_stock_margin_lots_for_date(
                    trade_date,
                    target_symbols,
                    timeout=float(timeout),
                    retries=int(retries),
                )
            except Exception as exc:
                errors += 1
                rows = _unavailable_stock_margin_rows(trade_date, target_symbols, str(exc))

        updated_dates += 1
        rows_written += len(rows)
        cache = _normalize_stock_margin_cache_df(pd.concat([cache, pd.DataFrame(rows)], ignore_index=True))
        save_stock_margin_cache(base_path, cache)

    status = "cancelled" if _cancelled(cancel_event) else "ok"
    cache_path = _stock_margin_cache_path(base_path)
    _emit(
        progress_callback,
        phase=status,
        updated=updated_dates,
        skipped=skipped,
        rows=rows_written,
        errors=errors,
        cache_path=str(cache_path),
        message=(
            f"Stock margin update {status}: {updated_dates} dates updated, "
            f"{skipped} cached, {rows_written} rows, {errors} errors."
        ),
    )
    return {
        "status": status,
        "updated": updated_dates,
        "skipped": skipped,
        "rows": rows_written,
        "errors": errors,
        "symbols": len(target_symbols),
        "cache_path": str(cache_path),
    }


def update_margin_maintenance_dataset(
    base_dir: Path | str,
    start_date: dt.date | dt.datetime | pd.Timestamp | str,
    end_date: dt.date | dt.datetime | pd.Timestamp | str,
    timeout: float = 20.0,
    retries: int = 3,
    progress_callback: ProgressCallback | None = None,
    cancel_event: threading.Event | None = None,
) -> dict[str, Any]:
    """Update ^TWII daily K data, fill missing margin-maintenance rows, and return a summary."""

    base_path = Path(base_dir)
    start = _normalize_date(start_date)
    end = min(_normalize_date(end_date), dt.date.today())
    if start > end:
        raise ValueError("start_date must not be after end_date.")

    _emit(progress_callback, phase="twii", message=f"Updating {TWII_SYMBOL} daily K...")
    twii_update: dict[str, Any] | None = None
    try:
        twii_update = ku.update_daily_symbol(TWII_SYMBOL, base_dir=base_path)
    except Exception as exc:
        twii_update = {"status": "failed", "error": str(exc)}
        _emit(progress_callback, phase="twii", message=f"{TWII_SYMBOL} update failed: {exc}")

    cache = load_margin_cache(base_path)
    if cache.empty:
        cached_dates: set[str] = set()
    else:
        complete_cache = cache.loc[_completed_cache_mask(cache, _retry_unavailable_cutoff(end))]
        cached_dates = set(complete_cache["trade_date"].astype(str))
    target_dates = _iter_dates(start, end)
    missing_dates = [day for day in target_dates if day.isoformat() not in cached_dates]
    skipped = len(target_dates) - len(missing_dates)
    rows: list[dict[str, Any]] = []
    errors = 0

    if not missing_dates:
        _emit(progress_callback, phase="done", message="Margin maintenance cache is already up to date.")
    args = SimpleNamespace(timeout=float(timeout), retries=int(retries))
    for index, trade_date in enumerate(missing_dates, start=1):
        if _cancelled(cancel_event):
            break

        _emit(
            progress_callback,
            phase="fetch",
            date=trade_date.isoformat(),
            index=index,
            total=len(missing_dates),
            updated=len(rows),
            errors=errors,
            message=f"Fetching {trade_date.isoformat()} ({index}/{len(missing_dates)})",
        )

        if trade_date.weekday() >= 5:
            row = _unavailable_daily_row(trade_date, "weekend")
        else:
            try:
                row = fmm.calculate_trade_date(trade_date, args)
            except Exception as exc:
                errors += 1
                row = _unavailable_daily_row(trade_date, str(exc))
        rows.append(row)
        cache = _normalize_cache_df(pd.concat([cache, pd.DataFrame([row])], ignore_index=True))
        save_margin_cache(base_path, cache)

    status = "cancelled" if _cancelled(cancel_event) else "ok"
    dataset = load_margin_maintenance_dataset(base_path, start, end)
    cache_path = _cache_path(base_path)
    _emit(
        progress_callback,
        phase=status,
        updated=len(rows),
        skipped=skipped,
        errors=errors,
        rows=len(dataset),
        cache_path=str(cache_path),
        message=f"Margin maintenance update {status}: {len(rows)} updated, {skipped} cached, {errors} errors.",
    )
    return {
        "status": status,
        "updated": len(rows),
        "skipped": skipped,
        "errors": errors,
        "rows": len(dataset),
        "cache_path": str(cache_path),
        "twii_update": twii_update,
    }


def load_margin_maintenance_dataset(
    base_dir: Path | str,
    start_date: dt.date | dt.datetime | pd.Timestamp | str,
    end_date: dt.date | dt.datetime | pd.Timestamp | str,
) -> pd.DataFrame:
    start = _normalize_date(start_date)
    end = _normalize_date(end_date)
    if start > end:
        raise ValueError("start_date must not be after end_date.")

    twii_path = _twii_csv_path(base_dir)
    if not twii_path.exists():
        return _empty_merged_df()

    margin = load_margin_cache(base_dir)
    if margin.empty:
        return _empty_merged_df()

    margin = margin[margin["status"].astype(str).str.lower().eq("ok")].copy()
    if margin.empty:
        return _empty_merged_df()

    margin["date"] = pd.to_datetime(margin["trade_date"], errors="coerce")
    margin = margin.dropna(subset=["date"])
    for column in DAILY_CACHE_COLUMNS:
        if column not in ("trade_date", "status", "source_note"):
            margin[column] = pd.to_numeric(margin[column], errors="coerce")

    twii = kv.load_ohlcv(twii_path)
    twii = twii.loc[:, ["Date", "Open", "High", "Low", "Close"]].copy()
    twii["date"] = pd.to_datetime(twii["Date"], errors="coerce")
    twii = twii.dropna(subset=["date"])
    twii["twii_open"] = pd.to_numeric(twii["Open"], errors="coerce")
    twii["twii_high"] = pd.to_numeric(twii["High"], errors="coerce")
    twii["twii_low"] = pd.to_numeric(twii["Low"], errors="coerce")
    twii["twii_close"] = pd.to_numeric(twii["Close"], errors="coerce")
    twii = twii.dropna(subset=["twii_open", "twii_high", "twii_low", "twii_close"])
    twii = twii.loc[:, ["date", "twii_open", "twii_high", "twii_low", "twii_close"]]

    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    merged = pd.merge(twii, margin, on="date", how="inner")
    merged = merged[(merged["date"] >= start_ts) & (merged["date"] <= end_ts)].copy()
    if merged.empty:
        return _empty_merged_df()

    for column in MERGED_COLUMNS:
        if column not in merged.columns:
            merged[column] = ""
    merged = merged.loc[:, MERGED_COLUMNS]
    merged = merged.sort_values("date").drop_duplicates(subset=["date"], keep="last").reset_index(drop=True)
    return merged


def load_stock_margin_lots_dataset(
    base_dir: Path | str,
    symbol: str,
    start_date: dt.date | dt.datetime | pd.Timestamp | str,
    end_date: dt.date | dt.datetime | pd.Timestamp | str,
    financing_ratio: float = 0.60,
) -> pd.DataFrame:
    start = _normalize_date(start_date)
    end = _normalize_date(end_date)
    if start > end:
        raise ValueError("start_date must not be after end_date.")

    symbol_text = str(symbol).strip()
    if not symbol_text:
        return _empty_stock_margin_merged_df()

    stock_path = _stock_csv_path(base_dir, symbol_text)
    if not stock_path.exists():
        return _empty_stock_margin_merged_df()

    margin = load_stock_margin_cache(base_dir)
    if margin.empty:
        return _empty_stock_margin_merged_df()

    margin = margin[
        margin["status"].astype(str).str.lower().eq("ok")
        & margin["symbol"].astype(str).eq(symbol_text)
    ].copy()
    if margin.empty:
        return _empty_stock_margin_merged_df()

    margin["date"] = pd.to_datetime(margin["trade_date"], errors="coerce")
    margin["margin_lots"] = pd.to_numeric(margin["margin_lots"], errors="coerce")
    margin = margin.dropna(subset=["date", "margin_lots"])
    margin = margin.loc[:, ["date", "symbol", "margin_lots", "market", "status", "source_note"]]

    stock = kv.load_ohlcv(stock_path)
    stock = stock.loc[:, ["Date", "High", "Low", "Close"]].copy()
    stock["date"] = pd.to_datetime(stock["Date"], errors="coerce")
    stock["stock_high"] = pd.to_numeric(stock["High"], errors="coerce")
    stock["stock_low"] = pd.to_numeric(stock["Low"], errors="coerce")
    stock["stock_close"] = pd.to_numeric(stock["Close"], errors="coerce")
    stock = stock.dropna(subset=["date", "stock_high", "stock_low", "stock_close"])
    stock["stock_avg_price"] = (stock["stock_high"] + stock["stock_low"] + stock["stock_close"]) / 3.0
    stock = stock.loc[:, ["date", "stock_high", "stock_low", "stock_close", "stock_avg_price"]]

    start_ts = pd.Timestamp(start)
    end_ts = pd.Timestamp(end)
    merged = pd.merge(stock, margin, on="date", how="inner")
    if merged.empty:
        return _empty_stock_margin_merged_df()

    merged = _add_stock_margin_cost_price_columns(merged, financing_ratio)
    merged = merged[(merged["date"] >= start_ts) & (merged["date"] <= end_ts)].copy()
    if merged.empty:
        return _empty_stock_margin_merged_df()

    for column in STOCK_MARGIN_MERGED_COLUMNS:
        if column not in merged.columns:
            merged[column] = ""
    merged = merged.loc[:, STOCK_MARGIN_MERGED_COLUMNS]
    merged = merged.sort_values("date").drop_duplicates(subset=["date", "symbol"], keep="last").reset_index(drop=True)
    return merged


def analyze_margin_maintenance_threshold(
    dataset: pd.DataFrame,
    threshold_pct: float,
    horizons: Sequence[int] = ANALYSIS_HORIZONS,
) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Analyze forward ^TWII returns after margin-maintenance ratio cross-down signals."""

    if dataset is None or dataset.empty:
        return _empty_threshold_summary_df(), _empty_threshold_entries_df()

    clean = dataset.copy()
    required_columns = ("date", "twii_open", "twii_low", "twii_close", "maintenance_ratio_pct")
    for column in required_columns:
        if column not in clean.columns:
            raise ValueError(f"Missing required column: {column}")

    clean["date"] = pd.to_datetime(clean["date"], errors="coerce")
    for column in ("twii_open", "twii_low", "twii_close", "maintenance_ratio_pct"):
        clean[column] = pd.to_numeric(clean[column], errors="coerce")
    clean = clean.dropna(subset=list(required_columns)).sort_values("date").reset_index(drop=True)
    if clean.empty:
        return _empty_threshold_summary_df(), _empty_threshold_entries_df()

    try:
        threshold = float(threshold_pct)
    except (TypeError, ValueError) as exc:
        raise ValueError("threshold_pct must be a number.") from exc
    if not pd.notna(threshold):
        raise ValueError("threshold_pct must be a number.")

    valid_horizons = tuple(int(horizon) for horizon in horizons if int(horizon) > 0)
    if not valid_horizons:
        raise ValueError("At least one positive horizon is required.")

    ratio = clean["maintenance_ratio_pct"]
    signal_mask = ratio.le(threshold) & ratio.shift(1).gt(threshold)
    rows: list[dict[str, Any]] = []

    for signal_idx in clean.index[signal_mask]:
        entry_idx = int(signal_idx) + 1
        if entry_idx >= len(clean):
            continue

        signal = clean.loc[int(signal_idx)]
        entry = clean.loc[entry_idx]
        entry_open = float(entry["twii_open"])
        row: dict[str, Any] = {
            "signal_date": pd.Timestamp(signal["date"]).date().isoformat(),
            "signal_ratio_pct": round(float(signal["maintenance_ratio_pct"]), 4),
            "entry_date": pd.Timestamp(entry["date"]).date().isoformat(),
            "entry_open": round(entry_open, 4),
        }

        for horizon in valid_horizons:
            exit_idx = entry_idx + horizon - 1
            exit_date_column = f"exit_date_{horizon}d"
            return_column = f"return_{horizon}d_pct"
            max_down_column = f"max_down_{horizon}d_pct"
            if exit_idx >= len(clean):
                row[exit_date_column] = pd.NA
                row[return_column] = pd.NA
                row[max_down_column] = pd.NA
                continue

            exit_row = clean.loc[exit_idx]
            window = clean.loc[entry_idx:exit_idx]
            exit_close = float(exit_row["twii_close"])
            min_low = float(window["twii_low"].min())
            return_pct = (exit_close / entry_open - 1.0) * 100.0
            max_down_pct = min((min_low / entry_open - 1.0) * 100.0, 0.0)
            row[exit_date_column] = pd.Timestamp(exit_row["date"]).date().isoformat()
            row[return_column] = round(return_pct, 4)
            row[max_down_column] = round(max_down_pct, 4)

        rows.append(row)

    entry_columns = THRESHOLD_ENTRY_BASE_COLUMNS + [
        column
        for horizon in valid_horizons
        for column in (
            f"exit_date_{horizon}d",
            f"return_{horizon}d_pct",
            f"max_down_{horizon}d_pct",
        )
    ]
    entries = pd.DataFrame(rows, columns=entry_columns) if rows else pd.DataFrame(columns=entry_columns)

    summary_rows: list[dict[str, Any]] = []
    signal_count = len(entries)
    for horizon in valid_horizons:
        returns = pd.to_numeric(entries.get(f"return_{horizon}d_pct", pd.Series(dtype=float)), errors="coerce")
        max_down = pd.to_numeric(entries.get(f"max_down_{horizon}d_pct", pd.Series(dtype=float)), errors="coerce")
        evaluable = returns.dropna()
        evaluable_down = max_down.loc[evaluable.index].dropna()
        if evaluable.empty:
            summary_rows.append(
                {
                    "horizon_days": horizon,
                    "signals": signal_count,
                    "evaluable_signals": 0,
                    "avg_return_pct": pd.NA,
                    "median_return_pct": pd.NA,
                    "win_rate_pct": pd.NA,
                    "avg_max_down_pct": pd.NA,
                    "median_max_down_pct": pd.NA,
                    "worst_max_down_pct": pd.NA,
                    "best_return_pct": pd.NA,
                    "worst_return_pct": pd.NA,
                }
            )
            continue

        summary_rows.append(
            {
                "horizon_days": horizon,
                "signals": signal_count,
                "evaluable_signals": int(evaluable.count()),
                "avg_return_pct": round(float(evaluable.mean()), 4),
                "median_return_pct": round(float(evaluable.median()), 4),
                "win_rate_pct": round(float((evaluable > 0).mean() * 100.0), 4),
                "avg_max_down_pct": round(float(evaluable_down.mean()), 4) if not evaluable_down.empty else pd.NA,
                "median_max_down_pct": round(float(evaluable_down.median()), 4) if not evaluable_down.empty else pd.NA,
                "worst_max_down_pct": round(float(evaluable_down.min()), 4) if not evaluable_down.empty else pd.NA,
                "best_return_pct": round(float(evaluable.max()), 4),
                "worst_return_pct": round(float(evaluable.min()), 4),
            }
        )

    summary = pd.DataFrame(summary_rows, columns=THRESHOLD_SUMMARY_COLUMNS)
    return summary, entries
