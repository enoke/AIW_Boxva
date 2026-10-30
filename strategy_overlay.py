from __future__ import annotations

from contextlib import nullcontext
import inspect
import json
import os
import tempfile
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Iterable

import pandas as pd

from Box.Box_generator import BoxEngine
from Box.VA_detector import TurnDetector
from Box import BoxDay_strategy, BoxVA_strategy_boxloop, Box_reverse_strategy
from MVA.MVA_strategy import MVA_strategy, MVABacktestConfig
from SMA import SMA_strategy
from VA.VA_strategy import VA_strategy, VABacktestConfig
from VAS.VAS_strategy import VA_strategy as VASSupportRetestStrategy, VABacktestConfig as VASBacktestConfig
import entry_modes as em
import kline_viewer as kv
from strategy_v2.context import build_strategy_context_from_paths
from strategy_v2.contracts import (
    StrategyContext as StrategyV2Context,
    StrategyDataPaths,
)
from strategy_v2.registry import create_strategy


BASE_DIR = Path(__file__).resolve().parent
STRATEGY_NAMES = ("BOX", "BOX_day", "VA", "MVA", "BOX_reverse", "SMA")
STRATEGY_ENGINE_LEGACY = "legacy"
STRATEGY_ENGINE_V2 = "v2"
STRATEGY_ENGINES = (STRATEGY_ENGINE_V2, STRATEGY_ENGINE_LEGACY)
PARAM_DIRS = {
    "BOX": BASE_DIR / "BoxVA_para",
    "BOX_day": BASE_DIR / "BoxDay_para",
    "VA": BASE_DIR / "VA_para",
    "MVA": BASE_DIR / "MVA_para",
    "BOX_reverse": BASE_DIR / "BoxReverse_para",
    "SMA": BASE_DIR / "SMA_para",
}
STANDARD_COLUMNS = [
    "strategy",
    "product",
    "box_pct",
    "actual_product",
    "record_type",
    "signal_status",
    "state",
    "signal_date",
    "side",
    "entry_date",
    "entry_price",
    "entry_reason",
    "exit_date",
    "exit_price",
    "exit_reason",
    "pnl_pct",
    "floating_pnl_pct",
    "win",
    "box_id",
    "box_trend",
    "breakout_week",
    "reverse_trigger_week",
    "break_level",
    "reverse_level",
    "tp_level",
    "stop_loss_mode",
    "sl_level",
    "sl_level_date",
    "sl_level_source",
    "first_level",
    "first_level_date",
    "retest_date",
    "mva_level",
    "mva_level_type",
    "mva_turn_date",
    "mva_breakout_date",
    "dva_level",
    "dva_turn_date",
    "dva_c1_date",
    "dva_c2_date",
]
VA_ENTRY_MODE_ALIASES = {
    "breakout": "no_retest_strict",
    "no_retest": "no_retest_strict",
    "strict": "no_retest_strict",
    "retest": "va_retest",
    "body_retest": "breakout_body_retest",
    "new_extreme_breakout_else_retest": "va_retest",
    "new_high_breakout_else_retest": "va_retest",
}
NULL_TEXT_VALUES = {"", "nan", "none", "nat", "<na>"}


def normalize_strategy_engine(value: Any) -> str:
    engine = str(value or STRATEGY_ENGINE_LEGACY).strip().lower()
    if engine not in {STRATEGY_ENGINE_LEGACY, STRATEGY_ENGINE_V2}:
        raise ValueError(
            f"Unsupported strategy engine {value!r}; "
            f"choose {STRATEGY_ENGINE_V2!r} or {STRATEGY_ENGINE_LEGACY!r}."
        )
    return engine

STATE_WAITING_ENTRY = "等待進場"
STATE_OPEN = "持倉中"
STATE_TP = "TP"
STATE_SL = "SL"
STATE_CLOSED = "已出場"


def state_from_exit_reason(exit_reason: Any) -> str:
    reason = str(exit_reason or "").strip().upper()
    if "TP" in reason:
        return STATE_TP
    if "SL" in reason:
        return STATE_SL
    return STATE_CLOSED


def floating_pnl_pct(entry_price: Any, mark_price: Any, side: Any) -> float | Any:
    entry = pd.to_numeric(entry_price, errors="coerce")
    mark = pd.to_numeric(mark_price, errors="coerce")
    if pd.isna(entry) or pd.isna(mark) or float(entry) <= 0 or float(mark) <= 0:
        return pd.NA
    if _is_null_text(side):
        return pd.NA
    side_text = str(side).strip().lower()
    if side_text == "long":
        return (float(mark) / float(entry) - 1.0) * 100.0
    if side_text == "short":
        return (float(entry) / float(mark) - 1.0) * 100.0
    return pd.NA


@dataclass
class OverlayContext:
    product: str
    actual_product: str
    box_h: str
    box_size_mode: str
    daily_csv: Path
    weekly_csv: Path
    monthly_csv: Path | None
    data_end: pd.Timestamp | None
    boxes_day: list[Any]
    boxes_week: list[Any]
    daily_turns: pd.DataFrame
    weekly_turns: pd.DataFrame


@dataclass
class StrategyRunResult:
    strategy: str
    trades: pd.DataFrame
    error: str = ""


@dataclass(frozen=True)
class BoxSettings:
    anchor_date: str
    box_h: str
    box_size_mode: str
    initial_state: str


def make_overlay_cache_key(
    *,
    product: str,
    actual_product: str,
    anchor_date: str,
    box_h: str,
    box_size_mode: str,
    initial_state: str,
    strategy_param_products: dict[str, str] | None = None,
    strategy_config_overrides: dict[str, dict[str, Any]] | None = None,
    data_end: Any = None,
    engine: str = STRATEGY_ENGINE_LEGACY,
) -> tuple[Any, ...]:
    engine_name = normalize_strategy_engine(engine)
    items: list[Any] = [
        "engine",
        engine_name,
        product,
        actual_product,
        anchor_date,
        str(box_h),
        box_size_mode,
        initial_state,
        "data_end",
        _data_end_cache_key(data_end),
    ]

    for period in ("DK", "WK", "MK", "H4K"):
        try:
            _, csv_path = kv.resolve_csv_path(product, period)
            items.extend([period, str(csv_path), _mtime_ns(csv_path)])
        except Exception as exc:
            items.extend([period, "", type(exc).__name__, str(exc)])

    for strategy in STRATEGY_NAMES:
        param_product = _strategy_param_product(strategy, product, strategy_param_products)
        path = _param_path(strategy, param_product)
        items.extend([strategy, param_product, str(path), _mtime_ns(path)])
        if strategy_config_overrides and strategy in strategy_config_overrides:
            items.extend(["override", _config_fingerprint(strategy_config_overrides[strategy])])

    return tuple(items)


def load_strategy_overlays(
    *,
    product: str,
    actual_product: str,
    anchor_date: str,
    box_h: str,
    box_size_mode: str,
    initial_state: str,
    strategies: Iterable[str],
    strategy_param_products: dict[str, str] | None = None,
    strategy_config_overrides: dict[str, dict[str, Any]] | None = None,
    include_pending_signals: bool = False,
    workers: Any = 1,
    data_end: Any = None,
    engine: str = STRATEGY_ENGINE_LEGACY,
) -> dict[str, StrategyRunResult]:
    engine_name = normalize_strategy_engine(engine)
    requested = [s for s in strategies if s in STRATEGY_NAMES]
    results: dict[str, StrategyRunResult] = {}
    if not requested:
        return results

    worker_count = resolve_worker_count(workers)
    data_end_ts = _normalize_data_end(data_end)
    context_cache: dict[Any, Any] = {}

    temp_context = tempfile.TemporaryDirectory(prefix="kline_gui_asof_") if data_end_ts is not None else nullcontext(None)
    with temp_context as temp_name:
        data_temp_dir = Path(temp_name) if temp_name else None
        for strategy in requested:
            try:
                param_product = _strategy_param_product(strategy, product, strategy_param_products)
                config_override = (strategy_config_overrides or {}).get(strategy)
                cfg = _strategy_config(strategy, param_product, config_override)
                box_settings = box_settings_from_strategy_config(
                    cfg,
                    fallback_anchor_date=anchor_date,
                    fallback_box_h=box_h,
                    fallback_box_size_mode=box_size_mode,
                    fallback_initial_state=initial_state,
                )
                if engine_name == STRATEGY_ENGINE_V2:
                    max_gap_weeks = (
                        cfg.get("max_gap_weeks", 8) if strategy == "VA" else None
                    )
                    context_key = (box_settings, "max_gap_weeks", max_gap_weeks)
                    context_pair = context_cache.get(context_key)
                    if context_pair is None:
                        context_pair = _build_v2_context_pair(
                            product=product,
                            actual_product=actual_product,
                            anchor_date=box_settings.anchor_date,
                            box_h=box_settings.box_h,
                            box_size_mode=box_settings.box_size_mode,
                            initial_state=box_settings.initial_state,
                            max_gap_weeks=max_gap_weeks,
                            data_end=data_end_ts,
                        )
                        context_cache[context_key] = context_pair
                    context, v2_context = context_pair
                    trades = _run_v2_strategy(
                        strategy,
                        v2_context,
                        param_product,
                        cfg,
                        include_pending_signals=include_pending_signals,
                    )
                else:
                    context = context_cache.get(box_settings)
                    if context is None:
                        context = _build_context(
                            product=product,
                            actual_product=actual_product,
                            anchor_date=box_settings.anchor_date,
                            box_h=box_settings.box_h,
                            box_size_mode=box_settings.box_size_mode,
                            initial_state=box_settings.initial_state,
                            workers=worker_count,
                            data_end=data_end_ts,
                            data_temp_dir=data_temp_dir,
                        )
                        context_cache[box_settings] = context
                    if strategy == "BOX":
                        trades = _run_box_strategy(context, param_product, cfg, include_pending_signals=include_pending_signals)
                    elif strategy == "BOX_day":
                        trades = _run_box_day_strategy(context, param_product, cfg, include_pending_signals=include_pending_signals)
                    elif strategy == "VA":
                        trades = _run_va_strategy(context, param_product, cfg, include_pending_signals=include_pending_signals)
                    elif strategy == "MVA":
                        trades = _run_mva_strategy(context, param_product, cfg, include_pending_signals=include_pending_signals)
                    elif strategy == "BOX_reverse":
                        trades = _run_box_reverse_strategy(context, param_product, cfg, include_pending_signals=include_pending_signals)
                    elif strategy == "SMA":
                        trades = _run_sma_strategy(context, param_product, cfg, include_pending_signals=include_pending_signals)
                    else:
                        trades = _empty_trades()
                results[strategy] = StrategyRunResult(
                    strategy,
                    _normalize_trades(
                        strategy,
                        trades,
                        context=context,
                        include_pending_signals=include_pending_signals,
                    ),
                )
            except Exception as exc:
                results[strategy] = StrategyRunResult(strategy, _empty_trades(), str(exc))

    return results


def _resolve_optional_csv_path(product: str, period: str) -> Path | None:
    try:
        _, path = kv.resolve_csv_path(product, period)
    except Exception:
        return None
    return path


def _build_v2_context_pair(
    *,
    product: str,
    actual_product: str,
    anchor_date: str,
    box_h: str,
    box_size_mode: str,
    initial_state: str,
    max_gap_weeks: Any = None,
    data_end: pd.Timestamp | None = None,
) -> tuple[OverlayContext, StrategyV2Context]:
    _, daily_csv = kv.resolve_csv_path(product, "DK")
    _, weekly_csv = kv.resolve_csv_path(product, "WK")
    monthly_csv = _resolve_optional_csv_path(product, "MK")
    h4_csv = _resolve_optional_csv_path(product, "H4K")
    parsed_max_gap = pd.to_numeric(
        pd.Series([max_gap_weeks]),
        errors="coerce",
    ).iloc[0]
    max_gap = int(parsed_max_gap) if pd.notna(parsed_max_gap) else None
    paths = StrategyDataPaths(
        daily_csv=daily_csv,
        weekly_csv=weekly_csv,
        monthly_csv=monthly_csv,
        h4_csv=h4_csv,
    )
    v2_context = build_strategy_context_from_paths(
        product=product,
        symbol=actual_product,
        paths=paths,
        anchor_date=anchor_date,
        box_h=box_h,
        initial_state=initial_state,
        box_size_mode=box_size_mode,
        max_gap_weeks=max_gap,
        data_end=data_end,
    )
    overlay_context = OverlayContext(
        product=product,
        actual_product=actual_product,
        box_h=str(box_h),
        box_size_mode=str(box_size_mode),
        daily_csv=daily_csv,
        weekly_csv=weekly_csv,
        monthly_csv=monthly_csv,
        data_end=data_end,
        boxes_day=v2_context.daily_boxes,
        boxes_week=v2_context.weekly_boxes,
        daily_turns=v2_context.daily_turns,
        weekly_turns=v2_context.weekly_turns,
    )
    return overlay_context, v2_context


def _run_v2_strategy(
    strategy: str,
    context: StrategyV2Context,
    param_product: str,
    config_override: dict[str, Any] | None = None,
    *,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    cfg = _strategy_config(strategy, param_product, config_override)
    entry_mode = em.config_entry_mode(strategy, cfg)
    if strategy in {"BOX", "BOX_day", "BOX_reverse", "VA"}:
        cfg["include_pending_signals"] = bool(include_pending_signals)
    instance = create_strategy(
        strategy,
        cfg,
        entry_mode=entry_mode,
        source=f"{context.product}:{strategy}:{param_product}",
    )
    result = instance.run(context)
    frames: list[pd.DataFrame] = []
    if result.trades is not None and not result.trades.empty:
        frames.append(result.trades.copy())
    if (
        include_pending_signals
        and result.pending_signals is not None
        and not result.pending_signals.empty
    ):
        frames.append(result.pending_signals.copy())
    if not frames:
        return pd.DataFrame()
    if len(frames) == 1:
        return frames[0].reset_index(drop=True)
    return pd.concat(
        [frame.dropna(axis=1, how="all") for frame in frames],
        ignore_index=True,
        sort=False,
    )


def _build_context(
    *,
    product: str,
    actual_product: str,
    anchor_date: str,
    box_h: str,
    box_size_mode: str,
    initial_state: str,
    workers: Any = 1,
    data_end: pd.Timestamp | None = None,
    data_temp_dir: Path | None = None,
) -> OverlayContext:
    if not str(anchor_date).strip() or not str(box_h).strip():
        raise ValueError("Missing BOX anchor date or Box H.")

    _, daily_csv = kv.resolve_csv_path(product, "DK")
    _, weekly_csv = kv.resolve_csv_path(product, "WK")
    monthly_csv: Path | None = None
    try:
        _, monthly_csv_path = kv.resolve_csv_path(product, "MK")
        monthly_csv = monthly_csv_path
    except Exception:
        monthly_csv = None

    if data_end is not None:
        if data_temp_dir is None:
            raise ValueError("data_temp_dir is required when data_end is set.")
        daily_csv = _truncate_ohlcv_csv(daily_csv, data_temp_dir / "DK.csv", data_end, period="DK", required=True)
        weekly_csv = _truncate_ohlcv_csv(weekly_csv, data_temp_dir / "WK.csv", data_end, period="WK", required=True)
        if monthly_csv is not None:
            monthly_csv = _truncate_ohlcv_csv(monthly_csv, data_temp_dir / "MK.csv", data_end, period="MK", required=False)

    worker_count = min(resolve_worker_count(workers), 4)
    if worker_count <= 1:
        boxes_day = _build_boxes(daily_csv, anchor_date, box_h, box_size_mode, initial_state)
        boxes_week = _build_boxes(weekly_csv, anchor_date, box_h, box_size_mode, initial_state)
        daily_turns = _detect_turns(daily_csv, "day")
        weekly_turns = _detect_turns(weekly_csv, "week")
    else:
        with ThreadPoolExecutor(max_workers=worker_count, thread_name_prefix="overlay-context") as executor:
            futures = {
                "boxes_day": executor.submit(_build_boxes, daily_csv, anchor_date, box_h, box_size_mode, initial_state),
                "boxes_week": executor.submit(_build_boxes, weekly_csv, anchor_date, box_h, box_size_mode, initial_state),
                "daily_turns": executor.submit(_detect_turns, daily_csv, "day"),
                "weekly_turns": executor.submit(_detect_turns, weekly_csv, "week"),
            }
            boxes_day = futures["boxes_day"].result()
            boxes_week = futures["boxes_week"].result()
            daily_turns = futures["daily_turns"].result()
            weekly_turns = futures["weekly_turns"].result()

    return OverlayContext(
        product=product,
        actual_product=actual_product,
        box_h=str(box_h),
        box_size_mode=str(box_size_mode),
        daily_csv=daily_csv,
        weekly_csv=weekly_csv,
        monthly_csv=monthly_csv,
        data_end=data_end,
        boxes_day=boxes_day,
        boxes_week=boxes_week,
        daily_turns=daily_turns,
        weekly_turns=weekly_turns,
    )


def default_worker_count() -> int:
    cpu_count = os.cpu_count() or 1
    return max(1, min(cpu_count - 1, 20))


def resolve_worker_count(value: Any = 1) -> int:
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


def _normalize_data_end(value: Any) -> pd.Timestamp | None:
    if value is None:
        return None
    if isinstance(value, str) and not value.strip():
        return None
    try:
        if bool(pd.isna(value)):
            return None
    except (TypeError, ValueError):
        pass
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        raise ValueError(f"Invalid data_end date: {value}. Use a date like 2024-01-31.")
    ts = pd.Timestamp(ts)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    return ts


def _data_end_cache_key(value: Any) -> str:
    ts = _normalize_data_end(value)
    return "" if ts is None else ts.isoformat()


def latest_close_from_ohlcv_csv(csv_path: str | Path, data_end: Any = None) -> float | Any:
    try:
        df = kv.load_ohlcv(Path(csv_path))
    except Exception:
        return pd.NA
    if df.empty:
        return pd.NA
    end_ts = _normalize_data_end(data_end)
    if end_ts is not None:
        df = df[df["Date"] <= end_ts].copy()
    if df.empty:
        return pd.NA
    close = pd.to_numeric(df.sort_values("Date", kind="mergesort")["Close"].iloc[-1], errors="coerce")
    return pd.NA if pd.isna(close) else float(close)


def _build_boxes(csv_path: Path, anchor_date: str, box_h: str, box_size_mode: str, initial_state: str) -> list[Any]:
    engine = BoxEngine(
        anchor_date=anchor_date,
        box_h=box_h,
        box_size_mode=box_size_mode,
        initial_state=initial_state,
    )
    boxes, _ = engine.build_from_csv(str(csv_path))
    return boxes


def _detect_turns(csv_path: Path, tf_name: str) -> pd.DataFrame:
    return TurnDetector().detect_from_csv(str(csv_path), tf_name=tf_name)


def _truncate_ohlcv_csv(
    source: Path,
    target: Path,
    data_end: pd.Timestamp,
    *,
    period: str,
    required: bool,
) -> Path | None:
    df = kv.load_ohlcv(source)
    out = df.loc[df["Date"] <= data_end].copy()
    if out.empty:
        if required:
            end_text = pd.Timestamp(data_end).strftime("%Y-%m-%d")
            raise ValueError(f"No {period} data on or before {end_text}: {source}")
        return None
    target.parent.mkdir(parents=True, exist_ok=True)
    out.to_csv(target, index=False, encoding="utf-8-sig")
    return target


def _run_box_strategy(
    context: OverlayContext,
    param_product: str,
    config_override: dict[str, Any] | None = None,
    *,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    cfg = _strategy_config("BOX", param_product, config_override)
    cfg = em.apply_entry_mode_config("BOX", cfg, em.config_entry_mode("BOX", cfg))
    cfg = _filter_kwargs(BoxVA_strategy_boxloop.backtest_box_va_retest_strategy_runtime, cfg)
    cfg["out_trades_path"] = None
    cfg["include_pending_signals"] = include_pending_signals
    return BoxVA_strategy_boxloop.backtest_box_va_retest_strategy_runtime(
        daily_csv=str(context.daily_csv),
        boxes=context.boxes_week,
        weekly_turns=context.weekly_turns,
        daily_turns=context.daily_turns,
        **cfg,
    )


def _run_box_reverse_strategy(
    context: OverlayContext,
    param_product: str,
    config_override: dict[str, Any] | None = None,
    *,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    cfg = _strategy_config("BOX_reverse", param_product, config_override)
    merged = dict(Box_reverse_strategy.DEFAULT_BOX_REVERSE_CONFIG)
    merged.update(cfg)
    merged = em.apply_entry_mode_config("BOX_reverse", merged, em.config_entry_mode("BOX_reverse", merged))
    merged = _filter_kwargs(Box_reverse_strategy.backtest_box_reverse_strategy_runtime, merged)
    merged["out_trades_path"] = None
    merged["include_pending_signals"] = include_pending_signals
    return Box_reverse_strategy.backtest_box_reverse_strategy_runtime(
        daily_csv=str(context.daily_csv),
        boxes=context.boxes_week,
        weekly_turns=context.weekly_turns,
        daily_turns=context.daily_turns,
        **merged,
    )


def _run_box_day_strategy(
    context: OverlayContext,
    param_product: str,
    config_override: dict[str, Any] | None = None,
    *,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    cfg = _strategy_config("BOX_day", param_product, config_override)
    merged = dict(BoxDay_strategy.DEFAULT_BOX_DAY_CONFIG)
    merged.update(cfg)
    merged = em.apply_entry_mode_config("BOX_day", merged, em.config_entry_mode("BOX_day", merged))
    merged = _filter_kwargs(BoxDay_strategy.backtest_box_day_va_retest_strategy_runtime, merged)
    merged["out_trades_path"] = None
    merged["include_pending_signals"] = include_pending_signals
    return BoxDay_strategy.backtest_box_day_va_retest_strategy_runtime(
        daily_csv=str(context.daily_csv),
        boxes=context.boxes_day,
        daily_turns=context.daily_turns,
        **merged,
    )


def _run_va_strategy(
    context: OverlayContext,
    param_product: str,
    config_override: dict[str, Any] | None = None,
    *,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    cfg = _strategy_config("VA", param_product, config_override)
    cfg = _normalize_va_config(cfg, context)

    with tempfile.TemporaryDirectory(prefix="kline_gui_va_boxes_") as tmp_dir:
        tmp_path = Path(tmp_dir)
        day_boxes_csv = tmp_path / "boxes_day.csv"
        week_boxes_csv = tmp_path / "boxes_week.csv"
        _boxes_to_dataframe(context.boxes_day).to_csv(day_boxes_csv, index=False, encoding="utf-8-sig")
        _boxes_to_dataframe(context.boxes_week).to_csv(week_boxes_csv, index=False, encoding="utf-8-sig")

        cfg["boxes_day_csv"] = str(day_boxes_csv)
        cfg["boxes_week_csv"] = str(week_boxes_csv)
        if (cfg.get("box_tf") or "week").strip().lower() == "day":
            cfg["boxes_csv"] = str(day_boxes_csv)
        else:
            cfg["boxes_csv"] = str(week_boxes_csv)
        if include_pending_signals:
            cfg["include_open_entries"] = True

        valid_fields = set(VABacktestConfig.__dataclass_fields__)
        cfg = {k: v for k, v in cfg.items() if k in valid_fields}
        va_engine = VA_strategy(VABacktestConfig(**cfg))
        trades, _, breakouts = va_engine.run(
            weekly_csv=str(context.weekly_csv),
            daily_csv=str(context.daily_csv),
            turns_df=context.weekly_turns,
        )
        if include_pending_signals:
            pending = _pending_va_breakouts(breakouts)
            if not pending.empty:
                if trades is None or trades.empty:
                    return pending
                pending_for_concat = pending.dropna(axis=1, how="all")
                return pd.concat([trades, pending_for_concat], ignore_index=True, sort=False)
        return trades


def _run_vas_strategy(context: OverlayContext) -> pd.DataFrame:
    cfg: dict[str, Any] = {
        "symbol": context.actual_product,
        "signal_tf": "week",
        "retest_tf": "day",
        "post_retest_lookahead_periods": 2,
        "retest_tol": 0.0,
        "exit_mode": "box",
        "tp_method": "touch",
        "sl_tf": "day",
        "show_summary": False,
    }

    with tempfile.TemporaryDirectory(prefix="kline_gui_vas_boxes_") as tmp_dir:
        boxes_csv = Path(tmp_dir) / "boxes_week.csv"
        _boxes_to_dataframe(context.boxes_week).to_csv(boxes_csv, index=False, encoding="utf-8-sig")
        cfg["boxes_csv"] = str(boxes_csv)

        valid_fields = set(VASBacktestConfig.__dataclass_fields__)
        vas_cfg = {key: value for key, value in cfg.items() if key in valid_fields}
        engine = VASSupportRetestStrategy(VASBacktestConfig(**vas_cfg))
        trades, _levels = engine.run(
            weekly_csv=str(context.weekly_csv),
            daily_csv=str(context.daily_csv),
            turns_df=context.weekly_turns,
        )
        return trades


def run_vas_overlay(
    *,
    product: str,
    actual_product: str,
    anchor_date: str,
    box_h: str,
    box_size_mode: str,
    initial_state: str,
    data_end: Any = None,
    workers: Any = 1,
) -> StrategyRunResult:
    data_end_ts = _normalize_data_end(data_end)
    try:
        temp_context = tempfile.TemporaryDirectory(prefix="kline_gui_vas_asof_") if data_end_ts is not None else nullcontext(None)
        with temp_context as temp_name:
            context = _build_context(
                product=product,
                actual_product=actual_product,
                anchor_date=anchor_date,
                box_h=box_h,
                box_size_mode=box_size_mode,
                initial_state=initial_state,
                workers=workers,
                data_end=data_end_ts,
                data_temp_dir=Path(temp_name) if temp_name else None,
            )
            trades = _run_vas_strategy(context)
            normalized = _normalize_trades("VAS", trades, context=context)
            return StrategyRunResult("VAS", normalized)
    except Exception as exc:
        return StrategyRunResult("VAS", _empty_trades(), str(exc))


def _run_mva_strategy(
    context: OverlayContext,
    param_product: str,
    config_override: dict[str, Any] | None = None,
    *,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    cfg = _strategy_config("MVA", param_product, config_override)
    cfg = _normalize_mva_config(cfg, context)

    with tempfile.TemporaryDirectory(prefix="kline_gui_mva_boxes_") as tmp_dir:
        day_boxes_csv = Path(tmp_dir) / "boxes_day.csv"
        _boxes_to_dataframe(context.boxes_day).to_csv(day_boxes_csv, index=False, encoding="utf-8-sig")
        cfg["boxes_day_csv"] = str(day_boxes_csv)
        cfg["boxes_csv"] = str(day_boxes_csv)

        valid_fields = set(MVABacktestConfig.__dataclass_fields__)
        cfg = {k: v for k, v in cfg.items() if k in valid_fields}
        engine = MVA_strategy(MVABacktestConfig(**cfg))
        return engine.run(
            daily_csv=str(context.daily_csv),
            monthly_csv=str(context.monthly_csv) if context.monthly_csv is not None else None,
            daily_turns=context.daily_turns,
        )


def _run_sma_strategy(
    context: OverlayContext,
    param_product: str,
    config_override: dict[str, Any] | None = None,
    *,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    cfg = _strategy_config("SMA", param_product, config_override)
    cfg = em.apply_entry_mode_config("SMA", cfg, em.config_entry_mode("SMA", cfg))
    valid_fields = set(SMA_strategy.WeeklyOnlyConfig.__dataclass_fields__)
    cfg = {k: v for k, v in cfg.items() if k in valid_fields}
    sma_cfg = SMA_strategy.WeeklyOnlyConfig(**cfg)
    with tempfile.TemporaryDirectory(prefix="kline_gui_sma_boxes_") as tmp_dir:
        boxes_csv = Path(tmp_dir) / "boxes_week.csv"
        _boxes_to_dataframe(context.boxes_week).to_csv(boxes_csv, index=False, encoding="utf-8-sig")
        wva_csv: Path | None = None
        if SMA_strategy.normalize_sl_mode(sma_cfg.sl_mode) == "weekly_va":
            wva_csv = Path(tmp_dir) / "W_VA.csv"
            context.weekly_turns.to_csv(wva_csv, index=False, encoding="utf-8-sig")
        return SMA_strategy.backtest_weekly_only(
            str(context.daily_csv),
            str(context.weekly_csv),
            sma_cfg,
            str(wva_csv) if wva_csv is not None else None,
            str(boxes_csv),
        )


def _normalize_va_config(cfg: dict[str, Any], context: OverlayContext) -> dict[str, Any]:
    cfg = dict(cfg)
    entry_mode = em.config_entry_mode("VA", cfg)
    if entry_mode:
        cfg = em.apply_entry_mode_config("VA", cfg, entry_mode)
        cfg["entry_mode"] = VA_ENTRY_MODE_ALIASES.get(cfg["entry_mode"], cfg["entry_mode"])
    cfg.pop("entry_modes", None)

    cfg["symbol"] = context.actual_product
    cfg["export_excel_path"] = None
    cfg["copy_price_csv_dir"] = None
    cfg["export_va_turns_csv"] = None
    cfg["export_va_levels_csv"] = None
    if context.monthly_csv is not None and (context.data_end is not None or not cfg.get("monthly_csv")):
        cfg["monthly_csv"] = str(context.monthly_csv)
    return cfg


def _normalize_mva_config(cfg: dict[str, Any], context: OverlayContext) -> dict[str, Any]:
    merged = {key: getattr(MVABacktestConfig(), key) for key in MVABacktestConfig.__dataclass_fields__}
    merged.update(dict(cfg))
    entry_mode = em.config_entry_mode("MVA", merged)
    if entry_mode:
        merged = em.apply_entry_mode_config("MVA", merged, entry_mode)
    merged["symbol"] = context.actual_product
    merged["exit_mode"] = "box"
    merged["box_tf"] = "day"
    merged["stop_loss_mode"] = "entry_dva_close"
    merged["sl_tf"] = "day"
    if context.monthly_csv is not None and (context.data_end is not None or not merged.get("monthly_csv")):
        merged["monthly_csv"] = str(context.monthly_csv)
    return merged


def _pending_va_breakouts(breakouts: pd.DataFrame | None) -> pd.DataFrame:
    if breakouts is None or breakouts.empty:
        return pd.DataFrame()

    out = breakouts.copy()
    status = _first_existing(out, ["signal_status"]).fillna("").astype(str).str.lower()
    record_type = _first_existing(out, ["record_type"]).fillna("").astype(str).str.lower()
    pending = status.str.contains("pending", na=False) | record_type.str.contains("pending", na=False)
    if "entry_found" in out.columns:
        pending &= ~out["entry_found"].fillna(False).astype(bool)
    if "entry_date" in out.columns:
        pending &= pd.to_datetime(out["entry_date"], errors="coerce").isna()
    out = out.loc[pending].copy()
    if out.empty:
        return out

    out["record_type"] = "pending_breakout"
    out["signal_status"] = out.get("signal_status", "pending_va_retest")
    out["entry_reason"] = "PENDING_VA_RETEST"
    out["entry_date"] = pd.NaT
    out["entry_price"] = pd.NA
    if "side" not in out.columns and "breakout_direction" in out.columns:
        out["side"] = out["breakout_direction"]
    return out


def _normalize_trades(
    strategy: str,
    trades: pd.DataFrame | None,
    *,
    context: OverlayContext | None = None,
    include_pending_signals: bool = False,
) -> pd.DataFrame:
    if trades is None or trades.empty:
        return _empty_trades()

    src = trades.copy()
    out = pd.DataFrame(index=src.index)
    out["strategy"] = strategy
    out["product"] = context.product if context is not None else ""
    if context is not None:
        if str(context.box_size_mode).strip().lower() == "percent":
            box_h = str(context.box_h).strip().removesuffix("%")
            out["box_pct"] = pd.to_numeric(pd.Series([box_h] * len(src), index=src.index), errors="coerce")
        else:
            out["box_pct"] = pd.Series([pd.NA] * len(src), index=src.index)
    else:
        out["box_pct"] = pd.to_numeric(_first_existing(src, ["box_pct"]), errors="coerce")
    out["actual_product"] = context.actual_product if context is not None else _first_existing(src, ["symbol"]).fillna("").astype(str)
    record_type = _first_existing(src, ["record_type"]).fillna("").astype(str)
    signal_status = _first_existing(src, ["signal_status"]).fillna("").astype(str)
    pending_mask = (
        record_type.str.lower().str.contains("pending", na=False)
        | signal_status.str.lower().str.contains("pending", na=False)
    )
    out["record_type"] = record_type
    out.loc[out["record_type"].str.strip().eq(""), "record_type"] = "trade"
    out.loc[pending_mask, "record_type"] = "pending_breakout"
    out["signal_status"] = signal_status
    out.loc[out["signal_status"].str.strip().eq("") & pending_mask, "signal_status"] = "pending"
    out.loc[out["signal_status"].str.strip().eq("") & ~pending_mask, "signal_status"] = "entry"
    out["side"] = _coalesce_nonblank_text(src, ["side", "direction", "breakout_direction"])
    out["entry_date"] = pd.to_datetime(_first_existing(src, ["entry_date"]), errors="coerce")
    out["entry_price"] = pd.to_numeric(_first_existing(src, ["entry_price"]), errors="coerce")
    out["entry_reason"] = _first_existing(src, ["entry_reason", "retest_mode"]).fillna("").astype(str)
    out["exit_date"] = pd.to_datetime(_first_existing(src, ["exit_date"]), errors="coerce")
    out["exit_price"] = pd.to_numeric(_first_existing(src, ["exit_price"]), errors="coerce")
    out["exit_reason"] = _first_existing(src, ["exit_reason"]).fillna("").astype(str)
    out["pnl_pct"] = pd.to_numeric(_first_existing(src, ["pnl_pct"]), errors="coerce")
    if strategy == "SMA":
        out["pnl_pct"] = out["pnl_pct"] * 100.0

    valid_trade = out["entry_date"].notna() & out["entry_price"].notna()
    record_text = out["record_type"].fillna("").astype(str).str.lower()
    status_text = out["signal_status"].fillna("").astype(str).str.lower()
    open_mask = valid_trade & ~pending_mask & (
        record_text.str.contains("open", na=False)
        | status_text.str.contains("open", na=False)
        | out["exit_date"].isna()
    )
    closed_mask = valid_trade & ~pending_mask & ~open_mask

    out["state"] = ""
    out.loc[pending_mask, "state"] = STATE_WAITING_ENTRY
    out.loc[open_mask, "state"] = STATE_OPEN
    out.loc[closed_mask, "state"] = out.loc[closed_mask, "exit_reason"].map(state_from_exit_reason)

    out["floating_pnl_pct"] = pd.NA
    mark_price = latest_close_from_ohlcv_csv(context.daily_csv, context.data_end) if context is not None else pd.NA
    if open_mask.any() and pd.notna(mark_price):
        out.loc[open_mask, "floating_pnl_pct"] = out.loc[open_mask].apply(
            lambda row: floating_pnl_pct(row.get("entry_price"), mark_price, row.get("side")),
            axis=1,
        )
    out.loc[pending_mask | open_mask, "pnl_pct"] = pd.NA

    win = _first_existing(src, ["win"])
    if win.isna().all():
        out["win"] = (out["pnl_pct"] > 0).where(out["pnl_pct"].notna(), pd.NA).astype("boolean")
    else:
        out["win"] = win.astype("boolean")
        out.loc[pending_mask | open_mask, "win"] = pd.NA

    out["box_id"] = _first_existing(src, ["box_id", "tp_box_id"])
    out["box_trend"] = _first_existing(src, ["box_trend", "tp_box_trend"]).fillna("").astype(str)
    out["breakout_week"] = pd.to_datetime(_first_existing(src, ["breakout_week"]), errors="coerce")
    out["reverse_trigger_week"] = pd.to_datetime(_first_existing(src, ["reverse_trigger_week"]), errors="coerce")
    out["break_level"] = pd.to_numeric(
        _first_existing(src, ["break_level", "turn_price", "level_price"]),
        errors="coerce",
    )
    out["reverse_level"] = pd.to_numeric(_first_existing(src, ["reverse_level", "break_level", "turn_price"]), errors="coerce")
    out["tp_level"] = pd.to_numeric(_first_existing(src, ["tp_level", "tp_price", "tp_target"]), errors="coerce")
    out["stop_loss_mode"] = _first_existing(src, ["stop_loss_mode"]).fillna("").astype(str)
    out["sl_level"] = pd.to_numeric(_first_existing(src, ["sl_level"]), errors="coerce")
    out["sl_level_date"] = pd.to_datetime(_first_existing(src, ["sl_level_date"]), errors="coerce")
    out["sl_level_source"] = _first_existing(src, ["sl_level_source"]).fillna("").astype(str)
    out["first_level"] = pd.to_numeric(
        _first_existing(
            src,
            ["sl_level", "first_level", "turn_price", "level_price"],
        ),
        errors="coerce",
    )
    out["first_level_date"] = pd.to_datetime(_first_existing(src, ["sl_level_date", "first_level_date", "turn_week_date"]), errors="coerce")
    retest_date = pd.to_datetime(_first_existing(src, ["retest_date"]), errors="coerce")
    out["retest_date"] = retest_date.fillna(out["entry_date"])
    out["signal_date"] = pd.to_datetime(
        _coalesce_existing(src, ["signal_date", "trigger_date", "reverse_trigger_week", "breakout_week", "entry_date"]),
        errors="coerce",
    )
    out["mva_level"] = pd.to_numeric(_first_existing(src, ["mva_level"]), errors="coerce")
    out["mva_level_type"] = _first_existing(src, ["mva_level_type"]).fillna("").astype(str)
    out["mva_turn_date"] = pd.to_datetime(_first_existing(src, ["mva_turn_date"]), errors="coerce")
    out["mva_breakout_date"] = pd.to_datetime(_first_existing(src, ["mva_breakout_date"]), errors="coerce")
    out["dva_level"] = pd.to_numeric(_first_existing(src, ["dva_level"]), errors="coerce")
    out["dva_turn_date"] = pd.to_datetime(_first_existing(src, ["dva_turn_date"]), errors="coerce")
    out["dva_c1_date"] = pd.to_datetime(_first_existing(src, ["dva_c1_date"]), errors="coerce")
    out["dva_c2_date"] = pd.to_datetime(_first_existing(src, ["dva_c2_date"]), errors="coerce")

    valid_pending = pending_mask & out["signal_date"].notna()
    if include_pending_signals:
        keep = valid_trade | valid_pending
    else:
        keep = valid_trade
    return out.loc[keep, STANDARD_COLUMNS].reset_index(drop=True)


def _first_existing(df: pd.DataFrame, columns: list[str]) -> pd.Series:
    for column in columns:
        if column in df.columns:
            return df[column]
    return pd.Series([pd.NA] * len(df), index=df.index)


def _coalesce_existing(df: pd.DataFrame, columns: list[str]) -> pd.Series:
    out = pd.Series([pd.NA] * len(df), index=df.index)
    for column in columns:
        if column in df.columns:
            out = out.where(out.notna(), df[column])
    return out


def _is_null_text(value: Any) -> bool:
    if value is None:
        return True
    try:
        if pd.isna(value):
            return True
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() in NULL_TEXT_VALUES


def _normalize_text_series(series: pd.Series) -> pd.Series:
    out = series.where(series.notna(), "").astype(str).str.strip()
    return out.mask(out.str.lower().isin(NULL_TEXT_VALUES), "")


def _coalesce_nonblank_text(df: pd.DataFrame, columns: list[str]) -> pd.Series:
    out = pd.Series([""] * len(df), index=df.index, dtype="object")
    for column in columns:
        if column in df.columns:
            candidate = _normalize_text_series(df[column])
            out = out.where(out.ne(""), candidate)
    return out.str.lower()


def _empty_trades() -> pd.DataFrame:
    return pd.DataFrame(columns=STANDARD_COLUMNS)


def _load_strategy_config(strategy: str, product: str) -> dict[str, Any]:
    path = _param_path(strategy, product)
    if not path.exists():
        raise FileNotFoundError(f"Missing {strategy} parameter file: {path}")
    with path.open("r", encoding="utf-8-sig") as f:
        payload = json.load(f)
    if not isinstance(payload, dict):
        raise ValueError(f"{strategy} parameter file must contain a JSON object: {path}")
    return payload


def _strategy_config(strategy: str, product: str, config_override: dict[str, Any] | None = None) -> dict[str, Any]:
    if config_override is not None:
        return dict(config_override)
    return _load_strategy_config(strategy, product)


def box_settings_from_strategy_config(
    cfg: dict[str, Any] | None,
    *,
    fallback_anchor_date: str,
    fallback_box_h: str,
    fallback_box_size_mode: str,
    fallback_initial_state: str,
) -> BoxSettings:
    cfg = cfg or {}
    box_h = str(cfg.get("box_h", "")).strip() or str(fallback_box_h).strip()
    box_size_mode = str(cfg.get("box_size_mode", "")).strip() or str(fallback_box_size_mode or "percent").strip() or "percent"
    return BoxSettings(
        anchor_date=str(fallback_anchor_date).strip(),
        box_h=box_h,
        box_size_mode=box_size_mode,
        initial_state=str(fallback_initial_state or "up").strip() or "up",
    )


def resolve_strategy_box_settings(
    *,
    strategy: str,
    param_product: str,
    fallback_anchor_date: str,
    fallback_box_h: str,
    fallback_box_size_mode: str,
    fallback_initial_state: str,
    config_override: dict[str, Any] | None = None,
) -> BoxSettings:
    cfg = _strategy_config(strategy, param_product, config_override)
    return box_settings_from_strategy_config(
        cfg,
        fallback_anchor_date=fallback_anchor_date,
        fallback_box_h=fallback_box_h,
        fallback_box_size_mode=fallback_box_size_mode,
        fallback_initial_state=fallback_initial_state,
    )


def _strategy_param_product(
    strategy: str,
    default_product: str,
    strategy_param_products: dict[str, str] | None,
) -> str:
    product = (strategy_param_products or {}).get(strategy, default_product)
    return kv.validate_product(str(product))


def _config_fingerprint(cfg: dict[str, Any]) -> str:
    return json.dumps(cfg, ensure_ascii=False, sort_keys=True, default=str)


def _filter_kwargs(func, cfg: dict[str, Any]) -> dict[str, Any]:
    skip = {"daily_csv", "boxes", "weekly_turns", "daily_turns"}
    params = inspect.signature(func).parameters
    allowed = {name for name in params if name not in skip}
    return {k: v for k, v in cfg.items() if k in allowed}


def _boxes_to_dataframe(boxes: list[Any]) -> pd.DataFrame:
    df = pd.DataFrame([box.__dict__ if hasattr(box, "__dict__") else dict(box) for box in boxes])
    if df.empty:
        return df
    for col in ("start_date", "end_date", "anchor_date", "break_confirm_date"):
        if col in df.columns:
            df[col] = pd.to_datetime(df[col], errors="coerce")
    return df


def _param_path(strategy: str, product: str) -> Path:
    return PARAM_DIRS[strategy] / f"{product}.txt"


def _mtime_ns(path: Path) -> int | None:
    try:
        return path.stat().st_mtime_ns
    except OSError:
        return None
