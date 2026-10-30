from __future__ import annotations

from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime
import json
from pathlib import Path
from typing import Any, Callable, Iterable

import pandas as pd

from Box import Day_trade_strategy as dts
import kline_viewer as kv


PERIOD_H1 = "H1K"
PERIOD_DAILY = "DK"
PERIOD_VALUES = (PERIOD_H1, PERIOD_DAILY)

BATCH_RESULT_COLUMNS = (
    "product",
    "strategy",
    "period1_trade_count",
    "period1_total_pnl",
    "period1_average_pnl",
    "period1_win_rate_pct",
    "period1_status",
    "period1_error",
    "period2_trade_count",
    "period2_total_pnl",
    "period2_average_pnl",
    "period2_win_rate_pct",
    "period2_status",
    "period2_error",
    "diff_trade_count",
    "diff_total_pnl",
    "diff_average_pnl",
    "diff_win_rate_pct",
    "status",
    "error",
)

DEFAULT_STRATEGIES = tuple(dts.BOX_INTERVAL_STRATEGY_VALUES)
RESULT_ROOT_DIR_NAME = "BoxInterval_batch_results"
RESULT_CSV_FILENAME = "batch_results.csv"
RESULT_METADATA_FILENAME = "metadata.json"


@dataclass(frozen=True)
class BoxIntervalBatchProduct:
    product: str
    csv_path: Path | None
    session_timezone: str = dts.TAIPEI_TIMEZONE
    box_session_mode: str = dts.BOX_INTERVAL_SESSION_MODE_FIXED
    box_session_start: str = dts.DEFAULT_BOX_SESSION_START
    box_session_end: str = dts.DEFAULT_BOX_SESSION_END
    box_market_session_timezone: str = dts.US_MARKET_TIMEZONE
    box_market_session_start: str = "09:30"
    box_market_session_end: str = "16:00"
    box_h1_alignment: str = dts.BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR
    backtest_session_mode: str = dts.BOX_INTERVAL_SESSION_MODE_FIXED
    backtest_session_start: str = dts.DEFAULT_TRADE_SESSION_START
    backtest_session_end: str = dts.DEFAULT_TRADE_SESSION_END
    backtest_market_session_timezone: str = dts.US_MARKET_TIMEZONE
    backtest_market_session_start: str = "09:30"
    backtest_market_session_end: str = "16:00"
    backtest_h1_alignment: str = dts.BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR
    configuration_error: str = ""


@dataclass(frozen=True)
class BoxIntervalBatchConfig:
    start_date: str
    end_date: str
    period: str = PERIOD_H1
    tp_mode: str = dts.BOX_INTERVAL_TP_MODE_BOX_EDGE
    same_bar_exit_priority: str = "sl_first"
    strategies: tuple[str, ...] = DEFAULT_STRATEGIES
    max_workers: int = 3
    second_start_date: str = ""
    second_end_date: str = ""


def run_box_interval_batch_backtest(
    products: Iterable[BoxIntervalBatchProduct],
    config: BoxIntervalBatchConfig,
    *,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    product_list = list(products)
    normalized = _normalize_config(config)
    strategies = normalized.strategies
    total = len(product_list) * len(strategies)
    if not product_list:
        return pd.DataFrame(columns=BATCH_RESULT_COLUMNS)

    product_order = {product.product: index for index, product in enumerate(product_list)}
    strategy_order = {strategy: index for index, strategy in enumerate(strategies)}
    rows: list[dict[str, Any]] = []
    completed = 0

    def emit(product_rows: list[dict[str, Any]]) -> None:
        nonlocal completed
        for row in product_rows:
            rows.append(row)
            completed += 1
            if progress_callback is not None:
                progress_callback(
                    {
                        "type": "result",
                        "row": dict(row),
                        "completed": completed,
                        "total": total,
                    }
                )

    worker_count = min(normalized.max_workers, len(product_list))
    with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="box-batch-product") as executor:
        futures = {
            executor.submit(
                _run_box_interval_batch_product,
                product,
                normalized,
                stop_requested=stop_requested,
            ): product
            for product in product_list
        }
        for future in as_completed(futures):
            product = futures[future]
            try:
                product_rows = future.result()
            except Exception as exc:
                product_rows = _error_rows(product.product, strategies, str(exc))
            emit(product_rows)

    rows.sort(
        key=lambda row: (
            product_order.get(str(row["product"]), len(product_order)),
            strategy_order.get(str(row["strategy"]), len(strategy_order)),
        )
    )
    return pd.DataFrame(rows, columns=BATCH_RESULT_COLUMNS)


def save_box_interval_batch_result(
    base_dir: Path,
    results_df: pd.DataFrame,
    config: BoxIntervalBatchConfig,
    products: Iterable[BoxIntervalBatchProduct | str],
    *,
    saved_at: Any = None,
) -> Path:
    saved_ts = _timestamp_for_filename(saved_at)
    output_dir = Path(base_dir) / RESULT_ROOT_DIR_NAME / saved_ts
    output_dir.mkdir(parents=True, exist_ok=False)
    result = normalize_batch_result_frame(results_df)
    result.to_csv(output_dir / RESULT_CSV_FILENAME, index=False, encoding="utf-8-sig")
    normalized_config = _normalize_config(config)
    metadata = {
        "saved_at": _timestamp_for_metadata(saved_at),
        "start_date": normalized_config.start_date,
        "end_date": normalized_config.end_date,
        "second_start_date": normalized_config.second_start_date,
        "second_end_date": normalized_config.second_end_date,
        "periods": [
            {
                "label": "period1",
                "start_date": normalized_config.start_date,
                "end_date": normalized_config.end_date,
            },
            {
                "label": "period2",
                "start_date": normalized_config.second_start_date,
                "end_date": normalized_config.second_end_date,
            },
        ],
        "period": normalized_config.period,
        "tp_mode": normalized_config.tp_mode,
        "same_bar_exit_priority": normalized_config.same_bar_exit_priority,
        "strategies": list(normalized_config.strategies),
        "products": [_product_name(product) for product in products],
        "product_session_configs": [_product_session_metadata(product) for product in products],
        "result_count": int(len(result)),
    }
    (output_dir / RESULT_METADATA_FILENAME).write_text(
        json.dumps(metadata, ensure_ascii=False, indent=2),
        encoding="utf-8",
    )
    return output_dir


def load_box_interval_batch_result(path: Path | str) -> tuple[pd.DataFrame, dict[str, Any]]:
    selected = Path(path)
    csv_path = selected / RESULT_CSV_FILENAME if selected.is_dir() else selected
    if not csv_path.exists():
        raise FileNotFoundError(f"找不到批次回測結果檔：{csv_path}")
    try:
        result = pd.read_csv(csv_path, encoding="utf-8-sig")
    except pd.errors.EmptyDataError as exc:
        raise ValueError(f"批次回測結果檔是空檔：{csv_path}") from exc
    except Exception as exc:
        raise ValueError(f"無法讀取批次回測結果檔：{csv_path} | {exc}") from exc
    if result.empty:
        raise ValueError(f"批次回測結果檔沒有資料列：{csv_path}")
    result = normalize_batch_result_frame(result)
    metadata_path = csv_path.parent / RESULT_METADATA_FILENAME
    metadata: dict[str, Any] = {}
    if metadata_path.exists():
        try:
            payload = json.loads(metadata_path.read_text(encoding="utf-8-sig"))
            if isinstance(payload, dict):
                metadata = payload
        except Exception as exc:
            raise ValueError(f"無法讀取批次回測 metadata：{metadata_path} | {exc}") from exc
    return result, metadata


def normalize_batch_result_frame(results_df: pd.DataFrame | None) -> pd.DataFrame:
    frame = results_df.copy() if isinstance(results_df, pd.DataFrame) else pd.DataFrame()
    frame = _migrate_legacy_batch_result_frame(frame)
    for column in BATCH_RESULT_COLUMNS:
        if column not in frame.columns:
            frame[column] = _default_result_column_value(column)
    return frame.loc[:, BATCH_RESULT_COLUMNS].reset_index(drop=True)


def _normalize_config(config: BoxIntervalBatchConfig) -> BoxIntervalBatchConfig:
    period = str(config.period or PERIOD_H1).strip().upper()
    if period not in PERIOD_VALUES:
        raise ValueError(f"period must be one of: {', '.join(PERIOD_VALUES)}")
    if int(config.max_workers) < 1:
        raise ValueError("max_workers must be at least 1.")
    start = kv.parse_cli_datetime(str(config.start_date), field_name="start")
    end = kv.parse_cli_datetime(str(config.end_date), field_name="end", end_of_day=True)
    if start > end:
        raise ValueError("Start date cannot be later than end date.")
    if not str(config.second_start_date or "").strip() or not str(config.second_end_date or "").strip():
        raise ValueError("Second period Start and End are required.")
    second_start = kv.parse_cli_datetime(str(config.second_start_date), field_name="second_start")
    second_end = kv.parse_cli_datetime(str(config.second_end_date), field_name="second_end", end_of_day=True)
    if second_start > second_end:
        raise ValueError("Second period Start date cannot be later than End date.")
    priority = str(config.same_bar_exit_priority or "sl_first").strip().lower()
    if priority not in {"sl_first", "tp_first"}:
        raise ValueError("same_bar_exit_priority must be 'sl_first' or 'tp_first'.")
    tp_mode = dts.normalize_box_interval_tp_mode(config.tp_mode)
    strategies = tuple(
        dict.fromkeys(
            dts.normalize_box_interval_backtest_strategy(strategy)
            for strategy in config.strategies
        )
    )
    if not strategies:
        raise ValueError("At least one BOX strategy is required.")
    return BoxIntervalBatchConfig(
        start_date=start.date().isoformat(),
        end_date=end.date().isoformat(),
        second_start_date=second_start.date().isoformat(),
        second_end_date=second_end.date().isoformat(),
        period=period,
        tp_mode=tp_mode,
        same_bar_exit_priority=priority,
        strategies=strategies,
        max_workers=int(config.max_workers),
    )


def _run_box_interval_batch_product(
    product: BoxIntervalBatchProduct,
    config: BoxIntervalBatchConfig,
    *,
    stop_requested: Callable[[], bool] | None,
) -> list[dict[str, Any]]:
    if _is_stopped(stop_requested):
        return _cancelled_rows(product.product, config.strategies)
    if product.configuration_error:
        return _error_rows(product.product, config.strategies, product.configuration_error)
    if product.csv_path is None:
        return _error_rows(product.product, config.strategies, "K-line CSV path is unavailable.")

    period_specs = _config_period_specs(config)
    try:
        data = kv.load_ohlcv(Path(product.csv_path))
        physical_start = min(spec["start"] for spec in period_specs).normalize() - pd.Timedelta(days=1)
        extension_days = 14 if config.period == PERIOD_DAILY else 4
        physical_end = (
            max(spec["end"] for spec in period_specs).normalize()
            + pd.Timedelta(days=extension_days)
            - pd.Timedelta(nanoseconds=1)
        )
        data = kv.filter_by_date(data, physical_start, physical_end)
    except Exception as exc:
        return _error_rows(product.product, config.strategies, str(exc))

    diagnostics: dict[str, Any] = {}
    diagnostic_errors: dict[str, str] = {}
    for spec in period_specs:
        if _is_stopped(stop_requested):
            return _cancelled_rows(product.product, config.strategies)
        try:
            if config.period == PERIOD_DAILY:
                diagnostics[spec["key"]] = dts.calculate_box_weekly_diagnostics(
                    data,
                    start_date=spec["start"],
                    end_date=spec["end"],
                )
            else:
                diagnostics[spec["key"]] = dts.calculate_box_interval_diagnostics(
                    data,
                    config=dts.BoxIntervalDiagnosticConfig(
                        display_timezone=product.session_timezone,
                        market_session_timezone=product.session_timezone,
                        market_session_start=product.box_session_start,
                        market_session_end=product.box_session_end,
                        box_session_mode=product.box_session_mode,
                        box_market_session_timezone=product.box_market_session_timezone,
                        box_market_session_start=product.box_market_session_start,
                        box_market_session_end=product.box_market_session_end,
                        box_h1_alignment=product.box_h1_alignment,
                    ),
                    start_date=spec["start"],
                    end_date=spec["end"],
                )
        except Exception as exc:
            diagnostic_errors[spec["key"]] = str(exc)

    rows: list[dict[str, Any]] = []
    for index, strategy in enumerate(config.strategies):
        if _is_stopped(stop_requested):
            rows.extend(_cancelled_rows(product.product, config.strategies[index:]))
            break
        row = _empty_comparison_row(product.product, strategy)
        for spec in period_specs:
            key = spec["key"]
            if key in diagnostic_errors:
                _apply_period_error(row, key, diagnostic_errors[key])
                continue
            try:
                diagnostic = diagnostics[key]
                if config.period == PERIOD_DAILY:
                    result = dts.backtest_box_weekly_strategies(
                        diagnostic.h1,
                        diagnostic.ranges,
                        strategy=strategy,
                        same_bar_exit_priority=config.same_bar_exit_priority,
                        tp_mode=config.tp_mode,
                    )
                else:
                    result = dts.backtest_box_interval_strategies(
                        diagnostic.h1,
                        diagnostic.ranges,
                        strategy=strategy,
                        same_bar_exit_priority=config.same_bar_exit_priority,
                        tp_mode=config.tp_mode,
                        backtest_session_start=product.backtest_session_start,
                        backtest_session_end=product.backtest_session_end,
                        backtest_session_mode=product.backtest_session_mode,
                        display_timezone=product.session_timezone,
                        backtest_market_session_timezone=product.backtest_market_session_timezone,
                        backtest_market_session_start=product.backtest_market_session_start,
                        backtest_market_session_end=product.backtest_market_session_end,
                        backtest_h1_alignment=product.backtest_h1_alignment,
                    )
                _apply_period_summary(row, key, result.summary)
            except Exception as exc:
                _apply_period_error(row, key, str(exc))
        _finalize_comparison_row(row)
        rows.append(row)
    return rows


def _config_period_specs(config: BoxIntervalBatchConfig) -> tuple[dict[str, Any], dict[str, Any]]:
    return (
        {
            "key": "period1",
            "start": kv.parse_cli_datetime(config.start_date, field_name="start"),
            "end": kv.parse_cli_datetime(config.end_date, field_name="end", end_of_day=True),
        },
        {
            "key": "period2",
            "start": kv.parse_cli_datetime(config.second_start_date, field_name="second_start"),
            "end": kv.parse_cli_datetime(config.second_end_date, field_name="second_end", end_of_day=True),
        },
    )


def _summary_metrics(summary: pd.DataFrame) -> dict[str, Any]:
    frame = summary if isinstance(summary, pd.DataFrame) else pd.DataFrame()
    row = frame.iloc[0] if not frame.empty else {}
    return {
        "trade_count": _int_value(row.get("trade_count", 0)),
        "total_pnl": _float_value(row.get("total_pnl", 0.0)),
        "average_pnl": _float_value(row.get("average_pnl", 0.0)),
        "win_rate_pct": _float_value(row.get("win_rate_pct", 0.0)),
    }


def _error_row(product: str, strategy: str, error: str) -> dict[str, Any]:
    row = _empty_comparison_row(product, strategy)
    _apply_period_error(row, "period1", error)
    _apply_period_error(row, "period2", error)
    _finalize_comparison_row(row)
    return row


def _error_rows(
    product: str,
    strategies: Iterable[str],
    error: str,
) -> list[dict[str, Any]]:
    return [_error_row(product, strategy, error) for strategy in strategies]


def _cancelled_rows(
    product: str,
    strategies: Iterable[str],
) -> list[dict[str, Any]]:
    rows = []
    for strategy in strategies:
        row = _empty_comparison_row(product, strategy)
        _apply_period_cancelled(row, "period1")
        _apply_period_cancelled(row, "period2")
        _finalize_comparison_row(row)
        rows.append(row)
    return rows


def _empty_comparison_row(product: str, strategy: str) -> dict[str, Any]:
    row = {column: _default_result_column_value(column) for column in BATCH_RESULT_COLUMNS}
    row["product"] = product
    row["strategy"] = strategy
    return row


def _apply_period_summary(row: dict[str, Any], period_key: str, summary: pd.DataFrame) -> None:
    metrics = _summary_metrics(summary)
    for metric, value in metrics.items():
        row[f"{period_key}_{metric}"] = value
    row[f"{period_key}_status"] = "success"
    row[f"{period_key}_error"] = ""


def _apply_period_error(row: dict[str, Any], period_key: str, error: str) -> None:
    row[f"{period_key}_trade_count"] = 0
    row[f"{period_key}_total_pnl"] = 0.0
    row[f"{period_key}_average_pnl"] = 0.0
    row[f"{period_key}_win_rate_pct"] = 0.0
    row[f"{period_key}_status"] = "error"
    row[f"{period_key}_error"] = str(error)


def _apply_period_cancelled(row: dict[str, Any], period_key: str) -> None:
    row[f"{period_key}_trade_count"] = 0
    row[f"{period_key}_total_pnl"] = 0.0
    row[f"{period_key}_average_pnl"] = 0.0
    row[f"{period_key}_win_rate_pct"] = 0.0
    row[f"{period_key}_status"] = "cancelled"
    row[f"{period_key}_error"] = ""


def _finalize_comparison_row(row: dict[str, Any]) -> None:
    statuses = [str(row.get("period1_status", "")), str(row.get("period2_status", ""))]
    errors = [
        f"{period}: {row.get(f'{period}_error')}"
        for period in ("period1", "period2")
        if str(row.get(f"{period}_error", "")).strip()
    ]
    if "error" in statuses:
        row["status"] = "error"
    elif "cancelled" in statuses:
        row["status"] = "cancelled"
    elif all(status == "success" for status in statuses):
        row["status"] = "success"
    else:
        row["status"] = ""
    row["error"] = " | ".join(errors)
    if all(status == "success" for status in statuses):
        for metric in ("trade_count", "total_pnl", "average_pnl", "win_rate_pct"):
            row[f"diff_{metric}"] = _numeric_difference(
                row.get(f"period2_{metric}"),
                row.get(f"period1_{metric}"),
            )


def _numeric_difference(left: Any, right: Any) -> int | float | str:
    left_number = pd.to_numeric(left, errors="coerce")
    right_number = pd.to_numeric(right, errors="coerce")
    if pd.isna(left_number) or pd.isna(right_number):
        return ""
    value = float(left_number) - float(right_number)
    if float(value).is_integer():
        return int(value)
    return value


def _migrate_legacy_batch_result_frame(frame: pd.DataFrame) -> pd.DataFrame:
    if frame.empty:
        return frame
    legacy_metrics = {
        "trade_count": "period1_trade_count",
        "total_pnl": "period1_total_pnl",
        "average_pnl": "period1_average_pnl",
        "win_rate_pct": "period1_win_rate_pct",
    }
    if any(column in frame.columns for column in legacy_metrics):
        frame = frame.copy()
        for legacy_column, new_column in legacy_metrics.items():
            if new_column not in frame.columns and legacy_column in frame.columns:
                frame[new_column] = frame[legacy_column]
        if "period1_status" not in frame.columns and "status" in frame.columns:
            frame["period1_status"] = frame["status"]
        if "period1_error" not in frame.columns and "error" in frame.columns:
            frame["period1_error"] = frame["error"]
    return frame


def _is_stopped(stop_requested: Callable[[], bool] | None) -> bool:
    return bool(stop_requested is not None and stop_requested())


def _timestamp_for_filename(value: Any = None) -> str:
    if value is None:
        return datetime.now().strftime("%Y%m%d_%H%M%S")
    if isinstance(value, datetime):
        return value.strftime("%Y%m%d_%H%M%S")
    text = str(value).strip()
    if not text:
        return datetime.now().strftime("%Y%m%d_%H%M%S")
    try:
        return pd.Timestamp(text).strftime("%Y%m%d_%H%M%S")
    except Exception:
        cleaned = "".join(char if char.isalnum() or char in {"_", "-"} else "_" for char in text)
        return cleaned.strip("_") or datetime.now().strftime("%Y%m%d_%H%M%S")


def _timestamp_for_metadata(value: Any = None) -> str:
    if value is None:
        return datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    if isinstance(value, datetime):
        return value.strftime("%Y-%m-%d %H:%M:%S")
    try:
        return pd.Timestamp(value).strftime("%Y-%m-%d %H:%M:%S")
    except Exception:
        return str(value)


def _product_name(product: BoxIntervalBatchProduct | str) -> str:
    return str(product.product if isinstance(product, BoxIntervalBatchProduct) else product).strip()


def _product_session_metadata(product: BoxIntervalBatchProduct | str) -> dict[str, Any]:
    if not isinstance(product, BoxIntervalBatchProduct):
        return {"product": str(product).strip()}
    return {
        "product": product.product,
        "session_timezone": product.session_timezone,
        "box_session_mode": product.box_session_mode,
        "box_session_start": product.box_session_start,
        "box_session_end": product.box_session_end,
        "box_market_session_timezone": product.box_market_session_timezone,
        "box_market_session_start": product.box_market_session_start,
        "box_market_session_end": product.box_market_session_end,
        "box_h1_alignment": product.box_h1_alignment,
        "backtest_session_mode": product.backtest_session_mode,
        "backtest_session_start": product.backtest_session_start,
        "backtest_session_end": product.backtest_session_end,
        "backtest_market_session_timezone": product.backtest_market_session_timezone,
        "backtest_market_session_start": product.backtest_market_session_start,
        "backtest_market_session_end": product.backtest_market_session_end,
        "backtest_h1_alignment": product.backtest_h1_alignment,
    }


def _default_result_column_value(column: str) -> Any:
    if column in {"product", "strategy", "status", "error"}:
        return ""
    if column.endswith("_status") or column.endswith("_error"):
        return ""
    if column.startswith("period") or column.startswith("diff_"):
        return ""
    return ""


def _int_value(value: Any) -> int:
    number = pd.to_numeric(value, errors="coerce")
    return 0 if pd.isna(number) else int(number)


def _float_value(value: Any) -> float:
    number = pd.to_numeric(value, errors="coerce")
    return 0.0 if pd.isna(number) else float(number)
