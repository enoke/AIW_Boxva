from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
import json
import os
from pathlib import Path
from typing import Any, Callable, Iterable

import pandas as pd

import entry_modes as em
import kline_viewer as kv
import strategy_overlay as so


BASE_DIR = Path(__file__).resolve().parent
BOX_CONFIG_PATH = BASE_DIR / "stock_data" / "box_configs.json"
MARKET_STATE_NEW_HIGH = "new_high"
MARKET_STATE_NOT_NEW_HIGH = "not_new_high"
MARKET_STATE_VALUES = {MARKET_STATE_NEW_HIGH, MARKET_STATE_NOT_NEW_HIGH}
FORCED_ACTIVE_EXIT_REASONS = {"EOD_EXIT", "FORCED_LAST"}
RECENT_CLOSED_EXIT_RETENTION_DAYS = 7

RECENT_ENTRY_COLUMNS = [
    "status",
    "state",
    "product",
    "symbol",
    "strategy",
    "entry_mode",
    "market_state",
    "box_pct",
    "profit_factor",
    "side",
    "signal_date",
    "entry_date",
    "entry_price",
    "tp_level",
    "sl_level",
    "stop_loss_mode",
    "sl_level_source",
    "entry_reason",
    "trigger_week",
    "exit_date",
    "exit_reason",
    "pnl_pct",
    "floating_pnl_pct",
    "error",
    "window_start",
    "window_end",
    "box_anchor_date",
    "box_h",
    "box_size_mode",
    "initial_state",
]


def read_box_configs() -> dict[str, dict[str, Any]]:
    if not BOX_CONFIG_PATH.exists():
        return {}
    with BOX_CONFIG_PATH.open("r", encoding="utf-8") as f:
        payload = json.load(f)
    products = payload.get("products", payload)
    return products if isinstance(products, dict) else {}


def default_worker_count() -> int:
    cpu_count = os.cpu_count() or 1
    return max(1, min(cpu_count - 1, 20))


def resolve_worker_count(value: Any = "auto") -> int:
    if value is None:
        return 1
    if isinstance(value, str):
        raw = value.strip().lower()
        if raw in {"", "auto"}:
            return default_worker_count()
        if raw in {"serial", "single"}:
            return 1
        try:
            workers = int(float(raw))
        except ValueError as exc:
            raise ValueError("Workers must be Auto or a positive integer.") from exc
    else:
        workers = int(value)
    if workers < 1:
        raise ValueError("Workers must be greater than or equal to 1.")
    return workers


def scan_recent_entries(
    *,
    products: Iterable[str] | None = None,
    configs: dict[str, dict[str, Any]] | None = None,
    strategies: Iterable[str] = so.STRATEGY_NAMES,
    scan_items: Iterable[dict[str, Any]] | None = None,
    days: int = 14,
    scan_start: Any = None,
    scan_end: Any = None,
    workers: Any = 1,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
    strategy_engine: str = so.STRATEGY_ENGINE_LEGACY,
) -> pd.DataFrame:
    engine_name = so.normalize_strategy_engine(strategy_engine)
    configs = configs or read_box_configs()
    scan_window = _normalize_scan_window(scan_start, scan_end)
    item_list = _normalize_scan_items(scan_items)
    if not item_list:
        product_list = list(products) if products is not None else sorted(configs)
        all_strategy_list = [strategy for strategy in strategies if strategy in so.STRATEGY_NAMES]
        item_list = [
            {"product": product, "strategy": strategy}
            for product in product_list
            for strategy in all_strategy_list
            if _strategy_recent_entries_enabled(strategy, product)
        ]
    total = max(len(item_list), 1)
    done = 0
    rows: list[dict[str, Any]] = []
    worker_count = min(resolve_worker_count(workers), max(len(item_list), 1))

    def should_stop() -> bool:
        return stop_requested is not None and stop_requested()

    def progress(product: str, strategy: str, entry_mode: str, message: str) -> None:
        if progress_callback is not None:
            progress_callback(
                {
                    "done": done,
                    "total": total,
                    "product": product,
                    "strategy": strategy,
                    "entry_mode": entry_mode,
                    "message": message,
                }
            )

    if worker_count <= 1:
        for item in item_list:
            if should_stop():
                break
            product, strategy, entry_mode, _market_state, _box_pct, _profit_factor = _item_identity(item)
            progress(product, strategy, entry_mode, "running")
            rows.extend(
                _scan_recent_entry_item(
                    item,
                    configs=configs,
                    days=days,
                    scan_window=scan_window,
                    strategy_engine=engine_name,
                )
            )
            done += 1
            progress(product, strategy, entry_mode, "done")
    else:
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="recent-entry-item") as executor:
            pending_items = iter(item_list)
            future_map = {}

            def submit_next() -> bool:
                if should_stop():
                    return False
                try:
                    item = next(pending_items)
                except StopIteration:
                    return False
                product, strategy, entry_mode, _market_state, _box_pct, _profit_factor = _item_identity(item)
                progress(product, strategy, entry_mode, "running")
                future_map[
                    executor.submit(
                        _scan_recent_entry_item,
                        item,
                        configs=configs,
                        days=days,
                        scan_window=scan_window,
                        strategy_engine=engine_name,
                    )
                ] = item
                return True

            for _ in range(worker_count):
                if not submit_next():
                    break

            while future_map:
                done_futures, _pending = wait(future_map, return_when=FIRST_COMPLETED)
                for future in done_futures:
                    item = future_map.pop(future)
                    product, strategy, entry_mode, market_state, box_pct, profit_factor = _item_identity(item)
                    try:
                        rows.extend(future.result())
                    except Exception as exc:
                        rows.append(
                            _error_row(
                                product,
                                strategy,
                                str(exc),
                                configs.get(product, {}),
                                entry_mode=entry_mode,
                                market_state=market_state,
                                box_pct=box_pct,
                                profit_factor=profit_factor,
                            )
                        )
                    done += 1
                    progress(product, strategy, entry_mode, "done")
                while len(future_map) < worker_count and submit_next():
                    pass

    out = pd.DataFrame(rows, columns=RECENT_ENTRY_COLUMNS)
    if out.empty:
        return out
    sort_date = pd.to_datetime(out["signal_date"], errors="coerce").fillna(pd.Timestamp.min)
    out = out.assign(_sort_date=sort_date)
    out = out.sort_values(
        ["_sort_date", "product", "strategy", "entry_mode", "market_state"],
        ascending=[False, True, True, True, True],
    )
    return out.drop(columns=["_sort_date"]).reset_index(drop=True)


def _is_blank_date(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, str):
        return not value.strip()
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def _parse_scan_timestamp(value: Any, *, field_name: str, end_of_day: bool = False) -> pd.Timestamp:
    raw = "" if value is None else str(value).strip()
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        raise ValueError(f"Invalid {field_name} date: {raw}. Use a date like 2024-01-31.")
    ts = pd.Timestamp(ts)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    has_time = any(token in raw for token in (" ", "T", ":"))
    if end_of_day and not has_time:
        ts = ts + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return ts


def _normalize_scan_window(scan_start: Any, scan_end: Any) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    start_blank = _is_blank_date(scan_start)
    end_blank = _is_blank_date(scan_end)
    if start_blank and end_blank:
        return None
    if start_blank or end_blank:
        raise ValueError("Recent Entries scan_start and scan_end must both be set, or both be blank.")
    start_ts = _parse_scan_timestamp(scan_start, field_name="scan_start").normalize()
    end_ts = _parse_scan_timestamp(scan_end, field_name="scan_end", end_of_day=True)
    if start_ts > end_ts:
        raise ValueError("Recent Entries scan_start cannot be later than scan_end.")
    return start_ts, end_ts


def _inclusive_window_end(value: pd.Timestamp) -> pd.Timestamp:
    ts = pd.Timestamp(value)
    if ts == ts.normalize():
        return ts + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return ts


def _tp_sl_exit_mask(exit_reason: pd.Series) -> pd.Series:
    reason = exit_reason.fillna("").astype(str).str.strip().str.upper()
    return reason.eq("TP") | reason.str.startswith("TP_") | reason.eq("SL") | reason.str.startswith("SL_")


def _normalize_market_state(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in MARKET_STATE_VALUES:
        return text
    return MARKET_STATE_NOT_NEW_HIGH


def _market_state_daily_frame(daily: pd.DataFrame) -> pd.DataFrame:
    if daily is None or daily.empty or "Date" not in daily.columns or "High" not in daily.columns:
        return pd.DataFrame(columns=["Date", "market_state"])
    out = daily.loc[:, ["Date", "High"]].copy()
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce").dt.normalize()
    out["High"] = pd.to_numeric(out["High"], errors="coerce")
    out = out.dropna(subset=["Date", "High"]).sort_values("Date").drop_duplicates("Date", keep="last")
    if out.empty:
        return pd.DataFrame(columns=["Date", "market_state"])
    out["previous_all_time_high"] = out["High"].cummax().shift(1)
    out["is_all_time_high_breakout"] = out["previous_all_time_high"].isna() | (out["High"] > out["previous_all_time_high"])
    out["recent_new_high_10d"] = (
        out["is_all_time_high_breakout"]
        .astype(int)
        .rolling(window=10, min_periods=1)
        .max()
        .astype(bool)
    )
    out["market_state"] = MARKET_STATE_NOT_NEW_HIGH
    out.loc[out["recent_new_high_10d"], "market_state"] = MARKET_STATE_NEW_HIGH
    return out.reset_index(drop=True)


def _market_state_by_date_from_daily(daily: pd.DataFrame) -> dict[pd.Timestamp, str]:
    frame = _market_state_daily_frame(daily)
    if frame.empty:
        return {}
    dates = pd.to_datetime(frame["Date"], errors="coerce").dt.normalize()
    states = frame["market_state"].map(_normalize_market_state)
    return {pd.Timestamp(date): state for date, state in zip(dates, states) if pd.notna(date)}


def _item_identity(item: dict[str, Any]) -> tuple[str, str, str, str, Any, Any]:
    product = str(item.get("product", "")).strip()
    strategy = str(item.get("strategy", "")).strip()
    entry_mode = str(item.get("entry_mode", "")).strip()
    market_state = _normalize_market_state(item.get("market_state"))
    box_pct = item.get("box_pct", "")
    profit_factor = item.get("profit_factor", "")
    return product, strategy, entry_mode, market_state, box_pct, profit_factor


def _scan_recent_entry_item(
    item: dict[str, Any],
    *,
    configs: dict[str, dict[str, Any]],
    days: int,
    scan_window: tuple[pd.Timestamp, pd.Timestamp] | None = None,
    strategy_engine: str = so.STRATEGY_ENGINE_LEGACY,
) -> list[dict[str, Any]]:
    product, strategy, entry_mode, market_state, box_pct, profit_factor = _item_identity(item)
    if not product or strategy not in so.STRATEGY_NAMES:
        return []
    cfg = configs.get(product, {})
    try:
        actual_product, daily_csv = kv.resolve_csv_path(product, "DK")
        daily = kv.load_ohlcv(daily_csv)
        market_state_by_date = _market_state_by_date_from_daily(daily)
        if scan_window is None:
            latest_date = pd.Timestamp(daily["Date"].max()).normalize()
            window_start = latest_date - pd.Timedelta(days=int(days))
            window_end = latest_date
            data_end = None
        else:
            window_start, window_end = scan_window
            data_end = window_end
        mark_price = so.latest_close_from_ohlcv_csv(daily_csv, window_end)
        scan_cfg = _scan_config_for_item(product, cfg, item)
        strategy_cfg = _strategy_config_for_scan(strategy, product, entry_mode, box_pct, item.get("strategy_config"))
        strategy_scan_cfg = _strategy_scan_config(strategy, product, scan_cfg, strategy_cfg)
    except Exception as exc:
        return [
            _error_row(
                product,
                strategy,
                str(exc),
                cfg,
                entry_mode=entry_mode,
                market_state=market_state,
                box_pct=box_pct,
                profit_factor=profit_factor,
            )
        ]

    try:
        results = so.load_strategy_overlays(
            product=product,
            actual_product=actual_product,
            anchor_date=scan_cfg["anchor_date"],
            box_h=scan_cfg["box_h"],
            box_size_mode=scan_cfg["box_size_mode"],
            initial_state=scan_cfg["initial_state"],
            strategies=[strategy],
            strategy_param_products={strategy: product},
            strategy_config_overrides={strategy: strategy_cfg},
            include_pending_signals=True,
            data_end=data_end,
            engine=strategy_engine,
        )
    except Exception as exc:
        results = {
            strategy: so.StrategyRunResult(strategy, pd.DataFrame(columns=so.STANDARD_COLUMNS), str(exc))
        }

    try:
        result = results.get(strategy)
        if result is None:
            raise RuntimeError(f"{strategy} did not return a result.")
        if result.error:
            return [
                _error_row(
                    product,
                    strategy,
                    result.error,
                    strategy_scan_cfg,
                    actual_product=actual_product,
                    entry_mode=entry_mode,
                    market_state=market_state,
                    box_pct=box_pct,
                    profit_factor=profit_factor,
                )
            ]
        return _recent_rows_from_trades(
            result.trades,
            product=product,
            actual_product=actual_product,
            strategy=strategy,
            entry_mode=entry_mode,
            market_state=market_state,
            box_pct=box_pct,
            profit_factor=profit_factor,
            window_start=window_start,
            window_end=window_end,
            cfg=strategy_scan_cfg,
            market_state_by_date=market_state_by_date,
            mark_price=mark_price,
        )
    except Exception as exc:
        return [
            _error_row(
                product,
                strategy,
                str(exc),
                strategy_scan_cfg,
                actual_product=actual_product,
                entry_mode=entry_mode,
                market_state=market_state,
                box_pct=box_pct,
                profit_factor=profit_factor,
            )
        ]


def _normalize_scan_items(scan_items: Iterable[dict[str, Any]] | None) -> list[dict[str, Any]]:
    out: list[dict[str, Any]] = []
    for raw in scan_items or []:
        if not isinstance(raw, dict):
            continue
        item = dict(raw)
        product = str(item.get("product", "")).strip()
        strategy = str(item.get("strategy", "")).strip()
        if not product or strategy not in so.STRATEGY_NAMES:
            continue
        item["product"] = kv.validate_product(product)
        item["strategy"] = strategy
        if item.get("entry_mode"):
            item["entry_mode"] = em.normalize_entry_mode(strategy, item.get("entry_mode"), allow_all=False)
        else:
            item["entry_mode"] = em.default_entry_mode(strategy)
        item["market_state"] = _normalize_market_state(item.get("market_state"))
        item["profit_factor"] = item.get("profit_factor", "")
        out.append(item)
    return out


def _scan_config(product: str, cfg: dict[str, Any]) -> dict[str, str]:
    anchor_date = "" if cfg.get("anchor_date") is None else str(cfg.get("anchor_date", "")).strip()
    box_h = "" if cfg.get("box_h") is None else str(cfg.get("box_h", "")).strip()
    if not anchor_date:
        raise ValueError(f"{product} missing anchor_date in box_configs.json")
    if not box_h:
        raise ValueError(f"{product} missing box_h in box_configs.json")
    return {
        "anchor_date": anchor_date,
        "box_h": box_h,
        "box_size_mode": ("" if cfg.get("box_size_mode") is None else str(cfg.get("box_size_mode", "percent")).strip()) or "percent",
        "initial_state": ("" if cfg.get("initial_state") is None else str(cfg.get("initial_state", "up")).strip()) or "up",
    }


def _scan_config_for_item(product: str, cfg: dict[str, Any], item: dict[str, Any]) -> dict[str, str]:
    merged = dict(cfg or {})
    item_scan_config = item.get("scan_config")
    if isinstance(item_scan_config, dict):
        for key in ("anchor_date", "box_h", "box_size_mode", "initial_state"):
            value = item_scan_config.get(key)
            if value is not None and str(value).strip():
                merged[key] = value
    return _scan_config(product, merged)


def _strategy_recent_entries_enabled(strategy: str, product: str) -> bool:
    path = so.PARAM_DIRS[strategy] / f"{kv.validate_product(product)}.txt"
    try:
        with path.open("r", encoding="utf-8-sig") as f:
            cfg = json.load(f)
    except Exception:
        return True
    if not isinstance(cfg, dict):
        return True
    return cfg.get("enabled", True) is not False


def _strategy_config_for_scan(
    strategy: str,
    product: str,
    entry_mode: str,
    box_pct: Any,
    strategy_config: Any = None,
) -> dict[str, Any]:
    cfg = dict(strategy_config) if isinstance(strategy_config, dict) else so._load_strategy_config(strategy, product)
    if entry_mode:
        cfg = em.apply_entry_mode_config(strategy, cfg, entry_mode)
    pct = pd.to_numeric(box_pct, errors="coerce")
    if pd.notna(pct):
        cfg["box_h"] = float(pct)
        cfg["box_size_mode"] = "percent"
    return cfg


def _strategy_scan_config(
    strategy: str,
    product: str,
    scan_cfg: dict[str, str],
    config_override: dict[str, Any] | None = None,
) -> dict[str, str]:
    try:
        settings = so.resolve_strategy_box_settings(
            strategy=strategy,
            param_product=product,
            fallback_anchor_date=scan_cfg["anchor_date"],
            fallback_box_h=scan_cfg["box_h"],
            fallback_box_size_mode=scan_cfg["box_size_mode"],
            fallback_initial_state=scan_cfg["initial_state"],
            config_override=config_override,
        )
    except Exception:
        return dict(scan_cfg)
    return {
        "anchor_date": settings.anchor_date,
        "box_h": settings.box_h,
        "box_size_mode": settings.box_size_mode,
        "initial_state": settings.initial_state,
    }


def _recent_rows_from_trades(
    trades: pd.DataFrame,
    *,
    product: str,
    actual_product: str,
    strategy: str,
    entry_mode: str,
    market_state: str,
    box_pct: Any,
    profit_factor: Any,
    window_start: pd.Timestamp,
    window_end: pd.Timestamp,
    cfg: dict[str, str],
    market_state_by_date: dict[pd.Timestamp, str] | None = None,
    mark_price: Any = pd.NA,
) -> list[dict[str, Any]]:
    if trades is None or trades.empty:
        return []

    target_market_state = _normalize_market_state(market_state)
    market_state_by_date = market_state_by_date or {}
    df = trades.copy()
    for column in so.STANDARD_COLUMNS:
        if column not in df.columns:
            df[column] = pd.NA

    record_type = df["record_type"].fillna("").astype(str).str.lower()
    signal_status = df["signal_status"].fillna("").astype(str).str.lower()
    pending = record_type.str.contains("pending", na=False) | signal_status.str.contains("pending", na=False)
    open_status = record_type.str.contains("open", na=False) | signal_status.str.contains("open", na=False)

    signal_date = pd.to_datetime(df["signal_date"], errors="coerce")
    entry_date = pd.to_datetime(df["entry_date"], errors="coerce")
    exit_date = pd.to_datetime(df["exit_date"], errors="coerce")
    exit_reason = df["exit_reason"].fillna("").astype(str).str.strip().str.upper()
    forced_active_exit = entry_date.notna() & exit_reason.isin(FORCED_ACTIVE_EXIT_REASONS) & ~pending
    open_entry = open_status | (entry_date.notna() & (exit_date.isna() | forced_active_exit) & ~pending)
    event_date = entry_date.mask(pending, signal_date)
    filter_start = pd.Timestamp(window_start).normalize()
    filter_end = _inclusive_window_end(pd.Timestamp(window_end))
    display_end = pd.Timestamp(window_end).normalize()
    in_window = (event_date >= filter_start) & (event_date <= filter_end)
    retained_exit_start = filter_end - pd.Timedelta(days=RECENT_CLOSED_EXIT_RETENTION_DAYS)
    recent_tp_sl_exit = (
        entry_date.notna()
        & exit_date.notna()
        & ~pending
        & ~open_entry
        & _tp_sl_exit_mask(exit_reason)
        & (exit_date >= retained_exit_start)
        & (exit_date <= filter_end)
    )
    mask = in_window | pending | open_entry | recent_tp_sl_exit
    df = df.loc[mask].copy()
    pending = pending.loc[df.index]
    open_entry = open_entry.loc[df.index]
    forced_active_exit = forced_active_exit.loc[df.index]
    signal_date = signal_date.loc[df.index]
    entry_date = entry_date.loc[df.index]
    event_date = event_date.loc[df.index]

    rows: list[dict[str, Any]] = []
    for idx, row in df.iterrows():
        state_date = pd.to_datetime(event_date.loc[idx], errors="coerce")
        if pd.isna(state_date):
            continue
        row_market_state = market_state_by_date.get(pd.Timestamp(state_date).normalize())
        if row_market_state not in MARKET_STATE_VALUES:
            continue
        if row_market_state != target_market_state:
            continue
        trigger_week = row.get("reverse_trigger_week", pd.NaT)
        if pd.isna(pd.to_datetime(trigger_week, errors="coerce")):
            trigger_week = row.get("breakout_week", pd.NaT)
        status = "pending" if bool(pending.loc[idx]) else "open" if bool(open_entry.loc[idx]) else "entry"
        is_forced_active = bool(forced_active_exit.loc[idx])
        if status == "pending":
            state = so.STATE_WAITING_ENTRY
        elif status == "open":
            state = so.STATE_OPEN
        else:
            state = so.state_from_exit_reason(row.get("exit_reason", ""))
        floating_pnl_pct = (
            so.floating_pnl_pct(row.get("entry_price", pd.NA), mark_price, row.get("side", ""))
            if status == "open"
            else pd.NA
        )
        rows.append(
            {
                "status": status,
                "state": state,
                "product": product,
                "symbol": actual_product,
                "strategy": strategy,
                "entry_mode": entry_mode,
                "market_state": row_market_state,
                "box_pct": box_pct,
                "profit_factor": profit_factor,
                "side": row.get("side", ""),
                "signal_date": signal_date.loc[idx],
                "entry_date": entry_date.loc[idx],
                "entry_price": row.get("entry_price", pd.NA),
                "tp_level": row.get("tp_level", pd.NA),
                "sl_level": row.get("sl_level", pd.NA),
                "stop_loss_mode": row.get("stop_loss_mode", ""),
                "sl_level_source": row.get("sl_level_source", ""),
                "entry_reason": row.get("entry_reason", ""),
                "trigger_week": trigger_week,
                "exit_date": pd.NaT if is_forced_active else row.get("exit_date", pd.NaT),
                "exit_reason": "" if is_forced_active else row.get("exit_reason", ""),
                "pnl_pct": pd.NA if status == "open" else row.get("pnl_pct", pd.NA),
                "floating_pnl_pct": floating_pnl_pct,
                "error": "",
                "window_start": filter_start,
                "window_end": display_end,
                "box_anchor_date": cfg["anchor_date"],
                "box_h": cfg["box_h"],
                "box_size_mode": cfg["box_size_mode"],
                "initial_state": cfg["initial_state"],
            }
        )
    return rows


def _error_row(
    product: str,
    strategy: str,
    error: str,
    cfg: dict[str, Any] | None = None,
    *,
    actual_product: str = "",
    entry_mode: str = "",
    market_state: str = "",
    box_pct: Any = "",
    profit_factor: Any = "",
) -> dict[str, Any]:
    scan_cfg = {
        "anchor_date": str((cfg or {}).get("anchor_date", "")),
        "box_h": str((cfg or {}).get("box_h", "")),
        "box_size_mode": str((cfg or {}).get("box_size_mode", "percent")),
        "initial_state": str((cfg or {}).get("initial_state", "up")),
    }
    return {
        "status": "error",
        "state": "錯誤",
        "product": product,
        "symbol": actual_product,
        "strategy": strategy,
        "entry_mode": entry_mode,
        "market_state": _normalize_market_state(market_state),
        "box_pct": box_pct,
        "profit_factor": profit_factor,
        "side": "",
        "signal_date": pd.NaT,
        "entry_date": pd.NaT,
        "entry_price": pd.NA,
        "tp_level": pd.NA,
        "sl_level": pd.NA,
        "stop_loss_mode": "",
        "sl_level_source": "",
        "entry_reason": "",
        "trigger_week": pd.NaT,
        "exit_date": pd.NaT,
        "exit_reason": "",
        "pnl_pct": pd.NA,
        "floating_pnl_pct": pd.NA,
        "error": " ".join(str(error).split()),
        "window_start": pd.NaT,
        "window_end": pd.NaT,
        "box_anchor_date": scan_cfg["anchor_date"],
        "box_h": scan_cfg["box_h"],
        "box_size_mode": scan_cfg["box_size_mode"],
        "initial_state": scan_cfg["initial_state"],
    }
