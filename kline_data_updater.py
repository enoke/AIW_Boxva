from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import os
import re
from pathlib import Path
from typing import Any, Callable

import pandas as pd


BASE_DIR = Path(__file__).resolve().parent
DATA_DIR = BASE_DIR / "data_S"
STOCK_DATA_DIR = BASE_DIR / "stock_data"
ALL_TXT_PATH = STOCK_DATA_DIR / "ALL.txt"
REPORT_PATH = STOCK_DATA_DIR / "ALL_kline_update_report.csv"
BOX_CONFIG_PATH = STOCK_DATA_DIR / "box_configs.json"
SHIOAJI_CREDENTIAL_PATH = BASE_DIR / "shiaoji.txt"

DATA_PROVIDER_YFINANCE = "yfinance"
DATA_PROVIDER_SHIOAJI = "shioaji"
TW_FUTURES_PRODUCT = "TW"
TW_FUTURES_DEFAULT_CONTRACT = "TXFR1"
TW_FUTURES_DISABLED_MESSAGE = "TW futures updates are disabled in the active app; Shioaji is not used for TW/TXFR1."
TAIPEI_TIMEZONE = "Asia/Taipei"
MIN_UPDATE_TRADING_DAYS = 5
TW_FUTURES_DAY_START_MIN = 8 * 60 + 45
TW_FUTURES_DAY_END_MIN = 13 * 60 + 45
TW_FUTURES_NIGHT_START_MIN = 15 * 60
TW_FUTURES_NIGHT_END_MIN = 5 * 60
SHIOAJI_KBARS_CHUNK_DAYS = 14

OHLCV_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]
REPORT_COLUMNS = [
    "symbol",
    "yahoo_symbol",
    "dk_status",
    "wk_status",
    "mk_status",
    "h1_status",
    "h4_status",
    "old_dk_start",
    "old_dk_end",
    "new_dk_start",
    "new_dk_end",
    "rows",
    "error",
]


def read_symbols_from_all_txt(path: Path = ALL_TXT_PATH) -> list[str]:
    with path.open("r", encoding="utf-8-sig", errors="ignore") as f:
        return [
            line.strip()
            for line in f
            if line.strip() and not line.strip().startswith("#")
        ]


def normalize_yahoo_symbol(symbol: str) -> str:
    symbol = str(symbol).strip()
    if symbol.isdigit():
        return f"{symbol}.TW"
    return symbol


def is_tw_futures_symbol(symbol: str) -> bool:
    return str(symbol or "").strip().upper() == TW_FUTURES_PRODUCT


def raise_tw_futures_disabled() -> None:
    raise RuntimeError(TW_FUTURES_DISABLED_MESSAGE)


def read_box_config_products(base_dir: Path = BASE_DIR) -> dict[str, dict[str, Any]]:
    path = Path(base_dir) / "stock_data" / "box_configs.json"
    if not path.exists():
        return {}
    with path.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    products = payload.get("products", payload) if isinstance(payload, dict) else {}
    return products if isinstance(products, dict) else {}


def resolve_symbol_update_config(symbol: str, products: dict[str, dict[str, Any]] | None = None) -> dict[str, str]:
    symbol_text = str(symbol).strip()
    products = products or {}
    cfg = products.get(symbol_text)
    if cfg is None:
        cfg = next((value for key, value in products.items() if key.lower() == symbol_text.lower()), {})
    if not isinstance(cfg, dict):
        cfg = {}

    provider = str(cfg.get("data_provider", "")).strip().lower()
    if not provider:
        provider = DATA_PROVIDER_YFINANCE
    provider_symbol = str(cfg.get("provider_symbol", "")).strip()
    if not provider_symbol:
        provider_symbol = normalize_yahoo_symbol(symbol_text)

    return {
        "data_provider": provider,
        "provider_symbol": provider_symbol,
    }


def update_all_symbols(
    *,
    base_dir: Path = BASE_DIR,
    all_txt_path: Path | None = None,
    report_path: Path | None = None,
    symbols: list[str] | None = None,
    daily_lookback_days: int = 7,
    h1_lookback_days: int = 7,
    h4_lookback_days: int = 7,
    min_update_trading_days: int = MIN_UPDATE_TRADING_DAYS,
    max_workers: int = 3,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> dict[str, Any]:
    if max_workers < 1:
        raise ValueError("max_workers must be at least 1")

    base_dir = Path(base_dir)
    all_txt_path = all_txt_path or (base_dir / "stock_data" / "ALL.txt")
    report_path = report_path or (base_dir / "stock_data" / "ALL_kline_update_report.csv")
    symbols = _unique_symbols(symbols or read_symbols_from_all_txt(all_txt_path))
    box_products = read_box_config_products(base_dir)

    rows: list[dict[str, Any] | None] = [None] * len(symbols)
    success = 0
    failed = 0
    total = len(symbols)

    if total:
        worker_count = min(int(max_workers), total)
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="kline-symbol") as executor:
            future_positions = {
                executor.submit(
                    _update_one_symbol,
                    symbol,
                    base_dir=base_dir,
                    box_products=box_products,
                    daily_lookback_days=daily_lookback_days,
                    h1_lookback_days=h1_lookback_days,
                    h4_lookback_days=h4_lookback_days,
                    min_update_trading_days=min_update_trading_days,
                ): (position, symbol)
                for position, symbol in enumerate(symbols)
            }

            completed = 0
            for future in as_completed(future_positions):
                position, symbol = future_positions[future]
                try:
                    row = future.result()
                except Exception as exc:
                    row = _empty_report_row(symbol)
                    for status_column in ("dk_status", "wk_status", "mk_status", "h1_status", "h4_status"):
                        row[status_column] = "error"
                    row["error"] = f"Worker: {exc}"

                rows[position] = row
                completed += 1
                if _report_row_failed(row):
                    failed += 1
                else:
                    success += 1

                if progress_callback is not None:
                    progress_callback(
                        {
                            "symbol": symbol,
                            "index": completed,
                            "total": total,
                            "success": success,
                            "failed": failed,
                            "row": dict(row),
                        }
                    )

    ordered_rows = [row for row in rows if row is not None]
    report_path.parent.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(ordered_rows, columns=REPORT_COLUMNS).to_csv(report_path, index=False, encoding="utf-8-sig")
    return {
        "rows": ordered_rows,
        "report_path": str(report_path),
        "success": success,
        "failed": failed,
        "total": total,
    }


def _unique_symbols(symbols: list[str]) -> list[str]:
    unique: list[str] = []
    seen: set[str] = set()
    for value in symbols:
        symbol = str(value).strip()
        key = symbol.casefold()
        if not symbol or key in seen:
            continue
        seen.add(key)
        unique.append(symbol)
    return unique


def _report_row_failed(row: dict[str, Any]) -> bool:
    return bool(row.get("error")) or row.get("dk_status") in ("error", "no_data")


def _update_one_symbol(
    symbol: str,
    *,
    base_dir: Path,
    box_products: dict[str, dict[str, Any]],
    daily_lookback_days: int,
    h1_lookback_days: int,
    h4_lookback_days: int,
    min_update_trading_days: int,
) -> dict[str, Any]:
    row = _empty_report_row(symbol)
    update_config = resolve_symbol_update_config(symbol, box_products)
    provider = update_config["data_provider"]
    provider_symbol = update_config["provider_symbol"]
    row["yahoo_symbol"] = provider_symbol if provider == DATA_PROVIDER_SHIOAJI else normalize_yahoo_symbol(symbol)
    errors: list[str] = []

    if provider == DATA_PROVIDER_SHIOAJI:
        row["dk_status"] = "error"
        row["h1_status"] = "error"
        row["h4_status"] = "error"
        errors.append(f"Shioaji disabled: {TW_FUTURES_DISABLED_MESSAGE}")
    else:
        try:
            dk_info = update_daily_symbol(
                symbol,
                base_dir=base_dir,
                lookback_days=daily_lookback_days,
                min_update_trading_days=min_update_trading_days,
            )
            row.update(dk_info)
        except Exception as exc:
            row["dk_status"] = "error"
            errors.append(f"DK: {exc}")

    try:
        row["wk_status"] = resample_weekly(symbol, base_dir=base_dir)
    except Exception as exc:
        row["wk_status"] = "error"
        errors.append(f"WK: {exc}")

    try:
        row["mk_status"] = resample_monthly(symbol, base_dir=base_dir)
    except Exception as exc:
        row["mk_status"] = "error"
        errors.append(f"MK: {exc}")

    if provider != DATA_PROVIDER_SHIOAJI:
        try:
            row["h1_status"] = update_1h_symbol(
                symbol,
                base_dir=base_dir,
                lookback_days=h1_lookback_days,
                min_update_trading_days=min_update_trading_days,
            )
        except Exception as exc:
            row["h1_status"] = "error"
            errors.append(f"H1: {exc}")

        try:
            row["h4_status"] = update_4h_symbol(
                symbol,
                base_dir=base_dir,
                lookback_days=h4_lookback_days,
                min_update_trading_days=min_update_trading_days,
            )
        except Exception as exc:
            row["h4_status"] = "error"
            errors.append(f"H4: {exc}")

    row["error"] = " | ".join(errors)
    return row


def update_daily_symbol(
    symbol: str,
    *,
    base_dir: Path = BASE_DIR,
    lookback_days: int = 7,
    min_update_trading_days: int = MIN_UPDATE_TRADING_DAYS,
) -> dict[str, Any]:
    if is_tw_futures_symbol(symbol):
        raise_tw_futures_disabled()

    out_path = Path(base_dir) / "data_S" / "DK" / f"{symbol}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    old_df = _read_ohlcv_if_exists(out_path)
    old_start, old_end = _date_span(old_df)

    yahoo_symbol = normalize_yahoo_symbol(symbol)
    if old_df.empty:
        hist = _download_yahoo(yahoo_symbol, interval="1d", period="max")
    else:
        calendar_start = pd.Timestamp(old_end) - pd.Timedelta(days=int(lookback_days))
        trading_start = _daily_trading_lookback_start(old_df, min_update_trading_days)
        start_ts = _earliest_start_timestamp(calendar_start, trading_start) or calendar_start
        start = pd.Timestamp(start_ts).strftime("%Y-%m-%d")
        end = (pd.Timestamp.utcnow() + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
        hist = _download_yahoo(yahoo_symbol, interval="1d", start=start, end=end)

    new_df = _history_to_ohlcv(hist)
    if new_df.empty and old_df.empty:
        return _daily_report(
            status="no_data",
            old_start=old_start,
            old_end=old_end,
            new_start="",
            new_end="",
            rows=0,
        )

    merged = _merge_ohlcv(old_df, new_df, intraday=False)
    if merged.empty:
        return _daily_report(
            status="no_data",
            old_start=old_start,
            old_end=old_end,
            new_start="",
            new_end="",
            rows=0,
        )

    merged = _add_daily_indicators(merged)
    write_df = merged.copy()
    write_df["Date"] = pd.to_datetime(write_df["Date"], errors="coerce").dt.strftime("%Y-%m-%d")
    write_df.to_csv(out_path, index=False, encoding="utf-8-sig")
    new_start, new_end = _date_span(merged)
    status = "updated" if not new_df.empty else "recomputed_existing"
    return _daily_report(
        status=status,
        old_start=old_start,
        old_end=old_end,
        new_start=new_start,
        new_end=new_end,
        rows=len(merged),
    )


def update_4h_symbol(
    symbol: str,
    *,
    base_dir: Path = BASE_DIR,
    lookback_days: int = 7,
    keep_partial_last_4h: bool = True,
    min_update_trading_days: int = MIN_UPDATE_TRADING_DAYS,
) -> str:
    if is_tw_futures_symbol(symbol):
        raise_tw_futures_disabled()

    return _update_intraday_symbol(
        symbol,
        base_dir=base_dir,
        output_period="H4K",
        interval="4h",
        bar_hours=4,
        lookback_days=lookback_days,
        keep_partial_last_bar=keep_partial_last_4h,
        min_update_trading_days=min_update_trading_days,
    )


def update_1h_symbol(
    symbol: str,
    *,
    base_dir: Path = BASE_DIR,
    lookback_days: int = 7,
    keep_partial_last_1h: bool = True,
    min_update_trading_days: int = MIN_UPDATE_TRADING_DAYS,
) -> str:
    if is_tw_futures_symbol(symbol):
        raise_tw_futures_disabled()

    return _update_intraday_symbol(
        symbol,
        base_dir=base_dir,
        output_period="H1K",
        interval="1h",
        bar_hours=1,
        lookback_days=lookback_days,
        keep_partial_last_bar=keep_partial_last_1h,
        min_update_trading_days=min_update_trading_days,
    )


def update_tw_futures_symbol(
    symbol: str = TW_FUTURES_PRODUCT,
    contract_code: str = TW_FUTURES_DEFAULT_CONTRACT,
    *,
    base_dir: Path = BASE_DIR,
    lookback_days: int = 7,
    min_update_trading_days: int = MIN_UPDATE_TRADING_DAYS,
    max_history_days: int = 729,
    api: Any = None,
    now: pd.Timestamp | None = None,
) -> dict[str, Any]:
    raise_tw_futures_disabled()


def fetch_shioaji_kbars(
    *,
    contract_code: str,
    start: str,
    end: str,
    api: Any = None,
) -> pd.DataFrame:
    owns_api = api is None
    if api is None:
        api = create_shioaji_api()
    contract = resolve_shioaji_futures_contract(api, contract_code)
    try:
        frames: list[pd.DataFrame] = []
        start_date = pd.Timestamp(start).date()
        end_date = pd.Timestamp(end).date()
        chunk_days = _shioaji_kbars_chunk_days()
        cursor = start_date
        while cursor <= end_date:
            chunk_end = min(cursor + pd.Timedelta(days=chunk_days - 1), end_date)
            kbars = api.kbars(contract, start=cursor.isoformat(), end=chunk_end.isoformat())
            frame = shioaji_kbars_to_ohlcv(kbars)
            if not frame.empty:
                frames.append(frame)
            cursor = (pd.Timestamp(chunk_end) + pd.Timedelta(days=1)).date()
    finally:
        if owns_api and hasattr(api, "logout"):
            try:
                api.logout()
            except Exception:
                pass
    if not frames:
        return pd.DataFrame(columns=OHLCV_COLUMNS)
    return (
        pd.concat(frames, ignore_index=True)
        .sort_values("Date")
        .drop_duplicates("Date", keep="last")
        .reset_index(drop=True)
    )


def create_shioaji_api() -> Any:
    api_key, secret_key = load_shioaji_credentials()
    if not api_key or not secret_key:
        raise ValueError("Missing SHIOAJI_API_KEY/SHIOAJI_SECRET_KEY or shiaoji.txt credentials.")
    try:
        import shioaji as sj
    except ImportError as exc:
        raise ImportError("shioaji is required for TW futures updates.") from exc

    simulation_env = os.getenv("SHIOAJI_SIMULATION")
    if simulation_env is not None and simulation_env.strip():
        return _login_shioaji_api(sj, api_key, secret_key, _parse_env_bool(simulation_env))

    try:
        return _login_shioaji_api(sj, api_key, secret_key, False)
    except Exception as exc:
        if not _is_shioaji_production_permission_error(exc):
            raise
        return _login_shioaji_api(sj, api_key, secret_key, True)


def load_shioaji_credentials(credential_path: Path = SHIOAJI_CREDENTIAL_PATH) -> tuple[str, str]:
    api_key = os.getenv("SHIOAJI_API_KEY", "").strip()
    secret_key = os.getenv("SHIOAJI_SECRET_KEY", "").strip()
    if api_key and secret_key:
        return api_key, secret_key

    file_api_key, file_secret_key = read_shioaji_credentials_file(credential_path)
    return api_key or file_api_key, secret_key or file_secret_key


def read_shioaji_credentials_file(path: Path = SHIOAJI_CREDENTIAL_PATH) -> tuple[str, str]:
    path = Path(path)
    if not path.exists():
        return "", ""

    text = _read_text_with_fallback(path)
    api_key = ""
    secret_key = ""
    unlabeled: list[str] = []
    stripped = text.strip()

    if stripped.startswith("{"):
        try:
            payload = json.loads(stripped)
        except Exception:
            payload = {}
        if isinstance(payload, dict):
            for key, value in payload.items():
                norm = _normalize_credential_key(key)
                cleaned = _clean_credential_value(value)
                if "secret" in norm:
                    secret_key = cleaned
                elif "apikey" in norm or ("api" in norm and "key" in norm):
                    api_key = cleaned
            if api_key and secret_key:
                return api_key, secret_key

    for raw_line in text.splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue

        separator = "=" if "=" in line else ":" if ":" in line else ""
        if separator:
            key, value = line.split(separator, 1)
            norm = _normalize_credential_key(key)
            cleaned = _clean_credential_value(value)
            if "secret" in norm:
                secret_key = cleaned
            elif "apikey" in norm or ("api" in norm and "key" in norm):
                api_key = cleaned
            else:
                unlabeled.append(_clean_credential_value(line))
        else:
            unlabeled.append(_clean_credential_value(line))

    if (not api_key or not secret_key) and len(unlabeled) >= 2:
        api_key = api_key or unlabeled[0]
        secret_key = secret_key or unlabeled[1]
    return api_key, secret_key


def _login_shioaji_api(shioaji_module: Any, api_key: str, secret_key: str, simulation: bool) -> Any:
    api = shioaji_module.Shioaji(simulation=simulation)
    try:
        api.login(api_key=api_key, secret_key=secret_key)
    except Exception:
        if hasattr(api, "logout"):
            try:
                api.logout()
            except Exception:
                pass
        raise
    return api


def _is_shioaji_production_permission_error(exc: Exception) -> bool:
    message = str(exc).lower()
    return "production permission" in message or "doesn't have production" in message


def _parse_env_bool(value: str) -> bool:
    return str(value).strip().lower() in {"1", "true", "yes", "y", "on"}


def _shioaji_kbars_chunk_days() -> int:
    value = os.getenv("SHIOAJI_KBARS_CHUNK_DAYS", "").strip()
    if value:
        try:
            return max(1, int(value))
        except ValueError:
            pass
    return SHIOAJI_KBARS_CHUNK_DAYS


def _read_text_with_fallback(path: Path) -> str:
    for encoding in ("utf-8-sig", "utf-8", "cp950"):
        try:
            return path.read_text(encoding=encoding)
        except UnicodeDecodeError:
            continue
    return path.read_text()


def _normalize_credential_key(value: Any) -> str:
    return re.sub(r"[^a-z0-9]+", "", str(value).lower())


def _clean_credential_value(value: Any) -> str:
    text = str(value).strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in {"'", '"'}:
        return text[1:-1].strip()
    return text


def resolve_shioaji_futures_contract(api: Any, contract_code: str) -> Any:
    code = str(contract_code or TW_FUTURES_DEFAULT_CONTRACT).strip()
    futures = api.Contracts.Futures
    txf_group = getattr(futures, "TXF", None)
    candidates = [txf_group, futures]
    for candidate in candidates:
        if candidate is None:
            continue
        if hasattr(candidate, code):
            return getattr(candidate, code)
        try:
            return candidate[code]
        except Exception:
            pass
    raise KeyError(f"Shioaji futures contract not found: {code}")


def shioaji_kbars_to_ohlcv(kbars: Any) -> pd.DataFrame:
    if isinstance(kbars, pd.DataFrame):
        df = kbars.copy()
    elif isinstance(kbars, dict):
        df = pd.DataFrame(kbars)
    else:
        payload: dict[str, Any] = {}
        for key in ("ts", "Date", "Open", "High", "Low", "Close", "Volume", "volume"):
            if hasattr(kbars, key):
                payload[key] = getattr(kbars, key)
        df = pd.DataFrame(payload)

    if df.empty:
        return pd.DataFrame(columns=OHLCV_COLUMNS)

    date_col = _find_column(df, "Date", "Datetime", "ts", "Time")
    if date_col is None:
        raise ValueError("Shioaji Kbars missing timestamp column.")

    out = pd.DataFrame()
    parsed = pd.to_datetime(df[date_col], errors="coerce")
    if parsed.dt.tz is None:
        out["Date"] = parsed.dt.tz_localize(TAIPEI_TIMEZONE, ambiguous="NaT", nonexistent="shift_forward")
    else:
        out["Date"] = parsed.dt.tz_convert(TAIPEI_TIMEZONE)

    for column in ("Open", "High", "Low", "Close"):
        source_col = _find_column(df, column, column.lower())
        if source_col is None:
            raise ValueError(f"Shioaji Kbars missing {column} column.")
        out[column] = pd.to_numeric(df[source_col], errors="coerce")

    volume_col = _find_column(df, "Volume", "volume")
    out["Volume"] = pd.to_numeric(df[volume_col], errors="coerce").fillna(0) if volume_col else 0
    out = out.dropna(subset=["Date", "Open", "High", "Low", "Close"]).copy()
    out = _drop_invalid_ohlc(out)
    return out.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)


def aggregate_tw_futures_intraday(minute_df: pd.DataFrame, *, freq_minutes: int) -> pd.DataFrame:
    session_df = attach_tw_futures_session_columns(minute_df)
    if session_df.empty:
        return pd.DataFrame(columns=OHLCV_COLUMNS)

    local_naive = session_df["Date"].dt.tz_convert(TAIPEI_TIMEZONE).dt.tz_localize(None)
    elapsed_minutes = ((local_naive - session_df["_session_base"]).dt.total_seconds() // 60).astype(int)
    bucket_minutes = (elapsed_minutes // int(freq_minutes)) * int(freq_minutes)
    session_df = session_df.copy()
    session_df["_bar_start"] = session_df["_session_base"] + pd.to_timedelta(bucket_minutes, unit="m")
    grouped = session_df.groupby("_bar_start", sort=True)
    out = grouped.agg(
        Date=("_bar_start", "first"),
        Open=("Open", "first"),
        High=("High", "max"),
        Low=("Low", "min"),
        Close=("Close", "last"),
        Volume=("Volume", "sum"),
    ).reset_index(drop=True)
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce").dt.tz_localize(TAIPEI_TIMEZONE)
    return out.loc[:, OHLCV_COLUMNS]


def aggregate_tw_futures_daily(minute_df: pd.DataFrame) -> pd.DataFrame:
    session_df = attach_tw_futures_session_columns(minute_df)
    if session_df.empty:
        return pd.DataFrame(columns=OHLCV_COLUMNS)

    grouped = session_df.groupby("_session_date", sort=True)
    out = grouped.agg(
        Date=("_session_date", "first"),
        Open=("Open", "first"),
        High=("High", "max"),
        Low=("Low", "min"),
        Close=("Close", "last"),
        Volume=("Volume", "sum"),
    ).reset_index(drop=True)
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce")
    return out.loc[:, OHLCV_COLUMNS]


def attach_tw_futures_session_columns(df: pd.DataFrame) -> pd.DataFrame:
    if df is None or df.empty:
        return pd.DataFrame(columns=list(OHLCV_COLUMNS) + ["_session_base", "_session_date"])
    out = df.copy()
    local_dt = pd.to_datetime(out["Date"], errors="coerce", utc=True).dt.tz_convert(TAIPEI_TIMEZONE)
    out["Date"] = local_dt
    local_naive = local_dt.dt.tz_localize(None)
    minutes = local_dt.dt.hour * 60 + local_dt.dt.minute

    day_mask = (minutes >= TW_FUTURES_DAY_START_MIN) & (minutes < TW_FUTURES_DAY_END_MIN)
    night_mask = minutes >= TW_FUTURES_NIGHT_START_MIN
    early_mask = minutes < TW_FUTURES_NIGHT_END_MIN
    in_session = day_mask | night_mask | early_mask

    session_base = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    session_date = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    normalized = local_naive.dt.normalize()
    session_base.loc[day_mask] = normalized.loc[day_mask] + pd.Timedelta(minutes=TW_FUTURES_DAY_START_MIN)
    session_base.loc[night_mask] = normalized.loc[night_mask] + pd.Timedelta(minutes=TW_FUTURES_NIGHT_START_MIN)
    session_base.loc[early_mask] = (
        normalized.loc[early_mask] - pd.Timedelta(days=1) + pd.Timedelta(minutes=TW_FUTURES_NIGHT_START_MIN)
    )
    session_date.loc[day_mask | night_mask] = normalized.loc[day_mask | night_mask]
    session_date.loc[early_mask] = normalized.loc[early_mask] - pd.Timedelta(days=1)

    out = out.loc[in_session].copy()
    out["_session_base"] = session_base.loc[in_session]
    out["_session_date"] = session_date.loc[in_session]
    return out.dropna(subset=["Date", "_session_base", "_session_date"]).reset_index(drop=True)


def _update_intraday_symbol(
    symbol: str,
    *,
    base_dir: Path,
    output_period: str,
    interval: str,
    bar_hours: int,
    lookback_days: int,
    keep_partial_last_bar: bool,
    min_update_trading_days: int,
) -> str:
    out_path = Path(base_dir) / "data_S" / output_period / f"{symbol}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    old_df = _read_ohlcv_if_exists(out_path, intraday=True)
    now_utc = pd.Timestamp.now(tz="UTC")
    yahoo_min_start = (now_utc - pd.Timedelta(days=729)).normalize()
    end = (now_utc + pd.Timedelta(days=1)).strftime("%Y-%m-%d")
    daily_start = _daily_symbol_trading_lookback_start(base_dir, symbol, min_update_trading_days)

    if old_df.empty:
        start_ts = yahoo_min_start
    else:
        last_dt = pd.to_datetime(old_df["Date"], errors="coerce", utc=True).dropna().max()
        if pd.isna(last_dt):
            start_ts = yahoo_min_start
        else:
            start_ts = max(yahoo_min_start, last_dt - pd.Timedelta(days=int(lookback_days)))
    start_ts = _earliest_start_timestamp(start_ts, daily_start) or start_ts
    start_ts = max(_normalized_start_timestamp(yahoo_min_start), _normalized_start_timestamp(start_ts))

    hist = _download_yahoo(
        normalize_yahoo_symbol(symbol),
        interval=interval,
        start=start_ts.strftime("%Y-%m-%d"),
        end=end,
    )
    new_df = _history_to_ohlcv(hist)
    if new_df.empty and old_df.empty:
        return "no_data"

    merged = _merge_ohlcv(old_df, new_df, intraday=True)
    if merged.empty:
        return "no_data"

    if not keep_partial_last_bar and not merged.empty:
        last_bar = pd.to_datetime(merged["Date"], errors="coerce", utc=True).max()
        if pd.notna(last_bar) and last_bar + pd.Timedelta(hours=int(bar_hours)) > pd.Timestamp.now(tz="UTC"):
            merged = merged[pd.to_datetime(merged["Date"], errors="coerce", utc=True) < last_bar]

    merged = _add_daily_indicators(merged)
    write_df = merged.copy()
    write_df["Date"] = (
        pd.to_datetime(write_df["Date"], errors="coerce", utc=True)
        .dt.tz_convert("Asia/Taipei")
        .dt.strftime("%Y-%m-%d %H:%M:%S%z")
    )
    write_df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return "updated" if not new_df.empty else "recomputed_existing"


def resample_weekly(symbol: str, *, base_dir: Path = BASE_DIR) -> str:
    return _resample_from_daily(
        symbol,
        base_dir=base_dir,
        output_period="WK",
        rule="W-FRI",
        label="right",
        closed="right",
    )


def resample_monthly(symbol: str, *, base_dir: Path = BASE_DIR) -> str:
    return _resample_from_daily(
        symbol,
        base_dir=base_dir,
        output_period="MK",
        rule="ME",
        label="right",
        closed="right",
    )


def _resample_from_daily(
    symbol: str,
    *,
    base_dir: Path,
    output_period: str,
    rule: str,
    label: str,
    closed: str,
) -> str:
    daily_path = Path(base_dir) / "data_S" / "DK" / f"{symbol}.csv"
    out_path = Path(base_dir) / "data_S" / output_period / f"{symbol}.csv"
    out_path.parent.mkdir(parents=True, exist_ok=True)

    daily = _read_ohlcv_if_exists(daily_path)
    if daily.empty:
        return "no_dk"

    daily = daily.set_index("Date").sort_index()
    out = daily.resample(rule, label=label, closed=closed).agg(
        {
            "Open": "first",
            "High": "max",
            "Low": "min",
            "Close": "last",
            "Volume": "sum",
        }
    )
    out = _drop_invalid_ohlc(out.reset_index())

    if not daily.empty and not out.empty and pd.Timestamp(out["Date"].iloc[-1]) < pd.Timestamp(daily.index[-1]):
        last_period = daily[daily.index > pd.Timestamp(out["Date"].iloc[-1])]
        if not last_period.empty:
            extra = pd.DataFrame(
                {
                    "Date": [pd.Timestamp(last_period.index[-1]).normalize()],
                    "Open": [last_period["Open"].iloc[0]],
                    "High": [last_period["High"].max()],
                    "Low": [last_period["Low"].min()],
                    "Close": [last_period["Close"].iloc[-1]],
                    "Volume": [last_period["Volume"].sum()],
                }
            )
            out = pd.concat([out, extra], ignore_index=True)
            out = _merge_ohlcv(pd.DataFrame(), out, intraday=False)

    out = _add_weekly_monthly_indicators(out)
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce").dt.strftime("%Y-%m-%d")
    out.to_csv(out_path, index=False, encoding="utf-8-sig")
    return "updated"


def _write_merged_ohlcv(out_path: Path, new_df: pd.DataFrame, *, intraday: bool) -> tuple[str, pd.DataFrame]:
    out_path.parent.mkdir(parents=True, exist_ok=True)
    old_df = _read_ohlcv_if_exists(out_path, intraday=intraday)
    if (new_df is None or new_df.empty) and old_df.empty:
        return "no_data", pd.DataFrame(columns=OHLCV_COLUMNS)

    merged = _merge_ohlcv(old_df, new_df if new_df is not None else pd.DataFrame(), intraday=intraday)
    if merged.empty:
        return "no_data", pd.DataFrame(columns=OHLCV_COLUMNS)

    merged = _add_daily_indicators(merged)
    write_df = merged.copy()
    if intraday:
        write_df["Date"] = (
            pd.to_datetime(write_df["Date"], errors="coerce", utc=True)
            .dt.tz_convert(TAIPEI_TIMEZONE)
            .dt.strftime("%Y-%m-%d %H:%M:%S%z")
        )
    else:
        write_df["Date"] = pd.to_datetime(write_df["Date"], errors="coerce").dt.strftime("%Y-%m-%d")
    write_df.to_csv(out_path, index=False, encoding="utf-8-sig")
    return ("updated" if new_df is not None and not new_df.empty else "recomputed_existing"), merged


def _normalized_start_timestamp(value: Any) -> pd.Timestamp | None:
    if value is None:
        return None
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return None
    timestamp = pd.Timestamp(ts).normalize()
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_localize(None)
    return timestamp


def _earliest_start_timestamp(*values: Any) -> pd.Timestamp | None:
    timestamps = [ts for ts in (_normalized_start_timestamp(value) for value in values) if ts is not None]
    if not timestamps:
        return None
    return min(timestamps)


def _daily_trading_dates(df: pd.DataFrame) -> pd.DatetimeIndex:
    if df is None or df.empty or "Date" not in df.columns:
        return pd.DatetimeIndex([])

    dates = pd.to_datetime(df["Date"], errors="coerce").dropna()
    if dates.empty:
        return pd.DatetimeIndex([])
    if getattr(dates.dt, "tz", None) is not None:
        dates = dates.dt.tz_localize(None)
    dates = dates.dt.normalize().drop_duplicates().sort_values()
    return pd.DatetimeIndex(dates)


def _daily_trading_lookback_start(df: pd.DataFrame, min_update_trading_days: int) -> pd.Timestamp | None:
    dates = _daily_trading_dates(df)
    if dates.empty:
        return None
    min_days = max(1, int(min_update_trading_days))
    start_index = max(0, len(dates) - min_days)
    return pd.Timestamp(dates[start_index]).normalize()


def _daily_symbol_trading_lookback_start(
    base_dir: Path,
    symbol: str,
    min_update_trading_days: int,
) -> pd.Timestamp | None:
    daily_path = Path(base_dir) / "data_S" / "DK" / f"{symbol}.csv"
    return _daily_trading_lookback_start(_read_ohlcv_if_exists(daily_path), min_update_trading_days)


def _tw_futures_update_start_date(
    *,
    base_dir: Path,
    symbol: str,
    lookback_days: int,
    min_update_trading_days: int,
    max_history_days: int,
    now: pd.Timestamp,
) -> str:
    paths = [
        Path(base_dir) / "data_S" / "H1K" / f"{symbol}.csv",
        Path(base_dir) / "data_S" / "H4K" / f"{symbol}.csv",
        Path(base_dir) / "data_S" / "DK" / f"{symbol}.csv",
    ]
    latest: pd.Timestamp | None = None
    for path in paths:
        df = _read_ohlcv_if_exists(path, intraday=path.parent.name in {"H1K", "H4K"})
        if df.empty:
            continue
        dates = pd.to_datetime(df["Date"], errors="coerce", utc=True).dropna()
        if dates.empty:
            continue
        candidate = dates.max()
        latest = candidate if latest is None or candidate > latest else latest

    history_floor = (now - pd.Timedelta(days=int(max_history_days))).normalize()
    history_floor = _normalized_start_timestamp(history_floor)
    daily_start = _daily_symbol_trading_lookback_start(base_dir, symbol, min_update_trading_days)
    if latest is None or pd.isna(latest):
        start_ts = daily_start or history_floor
    else:
        latest_taipei = latest.tz_convert(TAIPEI_TIMEZONE)
        calendar_start = latest_taipei - pd.Timedelta(days=int(lookback_days))
        start_ts = _earliest_start_timestamp(calendar_start, daily_start) or calendar_start
    start_ts = max(history_floor, _normalized_start_timestamp(start_ts))
    return pd.Timestamp(start_ts).date().isoformat()


def _download_yahoo(
    yahoo_symbol: str,
    *,
    interval: str,
    start: str | None = None,
    end: str | None = None,
    period: str | None = None,
) -> pd.DataFrame:
    import yfinance as yf

    ticker = yf.Ticker(yahoo_symbol)
    kwargs: dict[str, Any] = {"interval": interval, "auto_adjust": False}
    if period is not None:
        kwargs["period"] = period
    else:
        kwargs["start"] = start
        kwargs["end"] = end
    return ticker.history(**kwargs)


def _find_column(df: pd.DataFrame, *candidates: str) -> str | None:
    lookup = {str(column).strip().lower(): column for column in df.columns}
    for candidate in candidates:
        found = lookup.get(str(candidate).strip().lower())
        if found is not None:
            return found
    return None


def _history_to_ohlcv(history: pd.DataFrame | None) -> pd.DataFrame:
    if history is None or history.empty:
        return pd.DataFrame(columns=OHLCV_COLUMNS)

    df = history.reset_index()
    if "Date" not in df.columns:
        if "Datetime" in df.columns:
            df = df.rename(columns={"Datetime": "Date"})
        else:
            df = df.rename(columns={df.columns[0]: "Date"})

    for col in OHLCV_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    return df[OHLCV_COLUMNS].copy()


def _read_ohlcv_if_exists(path: Path, *, intraday: bool = False) -> pd.DataFrame:
    if not path.exists():
        return pd.DataFrame(columns=OHLCV_COLUMNS)
    df = pd.read_csv(path)
    if df.empty:
        return pd.DataFrame(columns=OHLCV_COLUMNS)

    if "Date" not in df.columns:
        first_col = df.columns[0]
        if str(first_col).lower() in ("date", "日期") or str(first_col).startswith("Unnamed"):
            df = df.rename(columns={first_col: "Date"})
        else:
            df = df.reset_index().rename(columns={"index": "Date"})

    for col in OHLCV_COLUMNS:
        if col not in df.columns:
            df[col] = pd.NA
    return _clean_ohlcv(df[OHLCV_COLUMNS], intraday=intraday)


def _merge_ohlcv(old_df: pd.DataFrame, new_df: pd.DataFrame, *, intraday: bool) -> pd.DataFrame:
    frames = []
    if old_df is not None and not old_df.empty:
        frames.append(old_df[OHLCV_COLUMNS].copy())
    if new_df is not None and not new_df.empty:
        frames.append(new_df[OHLCV_COLUMNS].copy())
    if not frames:
        return pd.DataFrame(columns=OHLCV_COLUMNS)
    merged = pd.concat(frames, ignore_index=True)
    return _clean_ohlcv(merged, intraday=intraday)


def _clean_ohlcv(df: pd.DataFrame, *, intraday: bool) -> pd.DataFrame:
    out = df.copy()
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce", utc=True)
    out = out.dropna(subset=["Date"])
    if intraday:
        out["Date"] = out["Date"].dt.tz_convert("Asia/Taipei")
    else:
        out["Date"] = out["Date"].dt.tz_convert("Asia/Taipei").dt.tz_localize(None).dt.normalize()

    for col in ["Open", "High", "Low", "Close", "Volume"]:
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out["Volume"] = out["Volume"].fillna(0)
    out = _drop_invalid_ohlc(out)
    out = out.drop_duplicates(subset=["Date"], keep="last")
    return out.sort_values("Date").reset_index(drop=True)


def _drop_invalid_ohlc(df: pd.DataFrame) -> pd.DataFrame:
    out = df.dropna(subset=["Open", "High", "Low", "Close"]).copy()
    return out[(out["Open"] != 0) & (out["High"] != 0) & (out["Low"] != 0) & (out["Close"] != 0)]


def _add_daily_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    close = out["Close"].astype(float)
    high = out["High"].astype(float)
    low = out["Low"].astype(float)
    volume = out["Volume"].astype(float)

    for window in (5, 10, 20, 40, 60, 80, 120, 150):
        out[f"Sma{window}"] = close.rolling(window).mean()
    for window in (5, 10, 20):
        out[f"Vol{window}"] = volume.rolling(window).mean()
    out["Rsi5"] = _rsi(close, 5)
    out["Rsi10"] = _rsi(close, 10)
    out["K9"], out["D9"] = _stoch(high, low, close, fastk_period=9, smooth_k=5, smooth_d=5)
    return out


def _add_weekly_monthly_indicators(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    close = out["Close"].astype(float)
    high = out["High"].astype(float)
    low = out["Low"].astype(float)

    for window in (5, 10, 20):
        out[f"Sma{window}"] = close.rolling(window).mean()
    out["K9"], out["D9"] = _stoch(high, low, close, fastk_period=9, smooth_k=3, smooth_d=3)
    out["Rsi5"] = _rsi(close, 5)
    out["Rsi10"] = _rsi(close, 10)
    return out


def _rsi(close: pd.Series, period: int) -> pd.Series:
    delta = close.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    avg_loss = loss.ewm(alpha=1 / period, adjust=False, min_periods=period).mean()
    rs = avg_gain / avg_loss.mask(avg_loss == 0)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(100).where(avg_gain.notna())


def _stoch(
    high: pd.Series,
    low: pd.Series,
    close: pd.Series,
    *,
    fastk_period: int,
    smooth_k: int,
    smooth_d: int,
) -> tuple[pd.Series, pd.Series]:
    lowest = low.rolling(fastk_period).min()
    highest = high.rolling(fastk_period).max()
    spread = (highest - lowest).mask((highest - lowest) == 0)
    raw_k = ((close - lowest) / spread) * 100
    k = raw_k.rolling(smooth_k).mean()
    d = k.rolling(smooth_d).mean()
    return k, d


def _date_span(df: pd.DataFrame) -> tuple[str, str]:
    if df is None or df.empty or "Date" not in df.columns:
        return "", ""
    dates = pd.to_datetime(df["Date"], errors="coerce").dropna()
    if dates.empty:
        return "", ""
    return dates.min().strftime("%Y-%m-%d"), dates.max().strftime("%Y-%m-%d")


def _daily_report(
    *,
    status: str,
    old_start: str,
    old_end: str,
    new_start: str,
    new_end: str,
    rows: int,
) -> dict[str, Any]:
    return {
        "dk_status": status,
        "old_dk_start": old_start,
        "old_dk_end": old_end,
        "new_dk_start": new_start,
        "new_dk_end": new_end,
        "rows": rows,
    }


def _empty_report_row(symbol: str) -> dict[str, Any]:
    return {col: "" for col in REPORT_COLUMNS} | {"symbol": symbol}
