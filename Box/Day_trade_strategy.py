from __future__ import annotations

from concurrent.futures import FIRST_COMPLETED, ProcessPoolExecutor, wait
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
import os
from pathlib import Path
from typing import Any, Callable

import numpy as np
import pandas as pd
from dateutil import tz

try:
    from Box.VA_detector import TurnDetector
except ImportError:  # pragma: no cover - supports package imports in tests.
    from .VA_detector import TurnDetector


SESSION_TEMPLATE_MANUAL = "manual"
SESSION_TEMPLATE_US_EQUITY_REGULAR = "us_equity_regular"
SESSION_TEMPLATE_TW_EQUITY_REGULAR = "tw_equity_regular"
SESSION_TEMPLATE_TW_FUTURES_FULL = "tw_futures_full"
SESSION_TEMPLATE_VALUES = (
    SESSION_TEMPLATE_MANUAL,
    SESSION_TEMPLATE_US_EQUITY_REGULAR,
    SESSION_TEMPLATE_TW_EQUITY_REGULAR,
    SESSION_TEMPLATE_TW_FUTURES_FULL,
)
TAIPEI_TIMEZONE = "Asia/Taipei"
US_MARKET_TIMEZONE = "America/New_York"
DEFAULT_BOX_SESSION_START = "21:00"
DEFAULT_BOX_SESSION_END = "03:00"
DEFAULT_TRADE_SESSION_START = "04:00"
DEFAULT_TRADE_SESSION_END = "03:00"
BOX_INTERVAL_TP_MODE_BOX_EDGE = "box_edge"
BOX_INTERVAL_TP_MODE_SESSION_CLOSE = "session_close"
BOX_INTERVAL_TP_MODE_VALUES = (
    BOX_INTERVAL_TP_MODE_BOX_EDGE,
    BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
)
BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE = "false_break_inside"
BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE = "false_break_outside"
BOX_INTERVAL_STRATEGY_OUTSIDE_RETURN = "outside_return"
BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST = "breakout_retest"
BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST = "session_open_outside_retest"
BOX_INTERVAL_STRATEGY_FALSE_BREAK_RETURN_LEGACY = "false_break_return"
BOX_INTERVAL_STRATEGY_FALSE_BREAK_REVERSE_LEGACY = "false_break_reverse"
BOX_INTERVAL_STRATEGY_VALUES = (
    BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
    BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
    BOX_INTERVAL_STRATEGY_OUTSIDE_RETURN,
    BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST,
    BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST,
    BOX_INTERVAL_STRATEGY_FALSE_BREAK_RETURN_LEGACY,
    BOX_INTERVAL_STRATEGY_FALSE_BREAK_REVERSE_LEGACY,
)
BOX_INTERVAL_FALSE_BREAK_STRATEGIES = frozenset(
    {
        BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
        BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
        BOX_INTERVAL_STRATEGY_FALSE_BREAK_RETURN_LEGACY,
        BOX_INTERVAL_STRATEGY_FALSE_BREAK_REVERSE_LEGACY,
    }
)
DEFAULT_DAY_SESSION_START = "08:45"
DEFAULT_DAY_SESSION_END = "13:45"
DEFAULT_NIGHT_SESSION_START = "15:00"
DEFAULT_NIGHT_SESSION_END = "05:00"
BOX_INTERVAL_SESSION_MODE_FIXED = "fixed"
BOX_INTERVAL_SESSION_MODE_MARKET = "market"
BOX_INTERVAL_SESSION_MODE_VALUES = (
    BOX_INTERVAL_SESSION_MODE_FIXED,
    BOX_INTERVAL_SESSION_MODE_MARKET,
)
BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR = "containing_bar"
BOX_INTERVAL_H1_ALIGNMENT_VALUES = (BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,)
BOX_INTERVAL_MARKET_WINDOW_LOOKAHEAD_DAYS = 10


class DayTradeAnalysisCancelled(Exception):
    """Raised when a day-trade analysis is cooperatively cancelled."""


def _check_analysis_cancelled(stop_requested: Callable[[], bool] | None) -> None:
    if stop_requested is not None and bool(stop_requested()):
        raise DayTradeAnalysisCancelled("當日交易分析已停止")


def _report_analysis_progress(
    callback: Callable[[dict[str, Any]], None] | None,
    *, phase: str, current: int, total: int, percent: float, message: str,
) -> None:
    if callback is not None:
        callback({
            "phase": phase, "current": int(current), "total": int(total),
            "percent": max(0.0, min(100.0, float(percent))), "message": str(message),
        })
TW_FUTURES_DAY_START_MIN = 8 * 60 + 45
TW_FUTURES_DAY_END_MIN = 13 * 60 + 45
TW_FUTURES_NIGHT_START_MIN = 15 * 60
TW_FUTURES_NIGHT_END_MIN = 5 * 60
SESSION_TEMPLATE_DEFAULTS = {
    SESSION_TEMPLATE_US_EQUITY_REGULAR: {
        "market_session_timezone": US_MARKET_TIMEZONE,
        "market_session_start": "09:30",
        "market_session_end": "16:00",
    },
    SESSION_TEMPLATE_TW_EQUITY_REGULAR: {
        "market_session_timezone": TAIPEI_TIMEZONE,
        "market_session_start": "09:00",
        "market_session_end": "13:30",
    },
    SESSION_TEMPLATE_TW_FUTURES_FULL: {
        "market_session_timezone": TAIPEI_TIMEZONE,
        "market_session_start": "08:45",
        "market_session_end": "05:00",
    },
}

DEFAULT_DAY_TRADE_CONFIG: dict[str, Any] = {
    "enabled": True,
    "entry_mode": "both",
    "session_template": SESSION_TEMPLATE_MANUAL,
    "session_timezone": TAIPEI_TIMEZONE,
    "box_session_start": DEFAULT_BOX_SESSION_START,
    "box_session_end": DEFAULT_BOX_SESSION_END,
    "trade_session_start": DEFAULT_TRADE_SESSION_START,
    "trade_session_end": DEFAULT_TRADE_SESSION_END,
    "day_session_start": DEFAULT_DAY_SESSION_START,
    "day_session_end": DEFAULT_DAY_SESSION_END,
    "night_session_start": DEFAULT_NIGHT_SESSION_START,
    "night_session_end": DEFAULT_NIGHT_SESSION_END,
    "market_session_timezone": "",
    "market_session_start": "",
    "market_session_end": "",
    "breakout_buffer_pct": 0.0,
    "pierce_buffer_pct": 0.0,
    "sl_buffer_pct": 0.0,
    "same_bar_exit_priority": "sl_first",
    "force_session_close_exit": True,
    "higher_timeframe_strategy": "Off",
    "higher_timeframe_entry_mode": "",
    "higher_timeframe_level_mode": "direction_only",
    "workers": "Auto",
}

STATE_WAITING_ENTRY = "等待進場"
STATE_OPEN = "持倉中"
STATE_TP = "TP"
STATE_SL = "SL"
STATE_CLOSED = "已出場"

TRADE_COLUMNS = [
    "record_type",
    "signal_status",
    "state",
    "symbol",
    "entry_mode",
    "signal_type",
    "side",
    "direction",
    "direction_filter_side",
    "direction_signal_date",
    "direction_strategy",
    "direction_entry_mode",
    "tp_sl_source",
    "htf_signal_date",
    "htf_entry_date",
    "htf_exit_date",
    "htf_tp_level",
    "htf_sl_level",
    "htf_sl_level_source",
    "range_session_date",
    "trade_session_date",
    "signal_date",
    "entry_date",
    "entry_price",
    "entry_reason",
    "exit_date",
    "exit_price",
    "exit_reason",
    "pnl",
    "pnl_pct",
    "floating_pnl_pct",
    "win",
    "range_high",
    "range_low",
    "range_width",
    "tp_level",
    "sl_level",
    "tp_sl_update_count",
    "tp_sl_range_session_date",
    "tp_sl_trade_session_date",
    "break_level",
    "first_level",
    "first_level_date",
    "holding_hours",
    "session_id",
    "session_type",
]

RANGE_COLUMNS = [
    "trade_session_date",
    "range_session_date",
    "range_high",
    "range_low",
    "range_width",
    "range_start",
    "range_end",
    "source_start",
    "source_end",
    "resistance_count",
    "support_count",
    "session_id",
    "session_type",
    "session_start",
    "session_end",
    "box_id",
]

BOX_INTERVAL_DIAGNOSTIC_COLUMNS = [
    "market_date",
    "display_start",
    "display_end",
    "bar_count",
    "bullish_bar_count",
    "bearish_bar_count",
    "resistance_turn_count",
    "support_turn_count",
    "range_high_turn_time",
    "range_low_turn_time",
    "box_render_mode",
    "reference_level",
    "range_high",
    "range_low",
    "range_width",
    "session_volume",
    "volume_share_pct",
    "avg_bar_volume",
    "rolling_volume_rank_pct",
    "complete",
]

BOX_INTERVAL_BACKTEST_COLUMNS = [
    "strategy",
    "box_index",
    "market_date",
    "display_start",
    "display_end",
    "trade_start",
    "trade_end",
    "side",
    "signal_boundary",
    "signal_pattern",
    "signal_level",
    "entry_date",
    "entry_price",
    "exit_date",
    "exit_price",
    "tp_level",
    "sl_level",
    "exit_reason",
    "pnl",
    "pnl_pct",
]

EVENT_COLUMNS = [
    "event_id",
    "box_id",
    "path_id",
    "previous_path_id",
    "path_level",
    "box_event_index",
    "event_type",
    "event_key",
    "occurrence_index",
    "event_type_index",
    "event_time",
    "event_price",
    "boundary_price",
    "direction",
    "session_id",
    "session_type",
    "trade_session_date",
    "session_start",
    "session_end",
    "range_high",
    "range_low",
    "range_width",
    "related_break_event_id",
    "related_break_failure_points",
    "followup_status",
    "has_retest",
    "has_false_break",
    "previous_event_id",
    "preceding_path",
    "path_text",
    "source_bar_index",
]

EVENT_PERFORMANCE_COLUMNS = [
    "event_id",
    "session_complete",
    "evaluation_status",
    "evaluation_bars",
    "exit_time",
    "exit_price",
    "return_points",
    "return_pct",
    "return_box_multiple",
    "mfe_points",
    "mae_points",
    "mfe_box_multiple",
    "mae_box_multiple",
    "win",
]

PATH_COLUMNS = [
    "path_id",
    "box_id",
    "previous_path_id",
    "start_time",
    "end_time",
    "start_session_type",
    "end_session_type",
    "cross_session",
    "session_scope",
    "session_sequence",
    "contains_retest",
    "contains_false_break",
    "event_count",
    "last_level",
    "full_path",
    "terminal_event_id",
    "closed_reason",
    "is_closed",
    "censored",
    *[f"E{level}" for level in range(11)],
]

SUMMARY_METRIC_COLUMNS = [
    "total_samples",
    "evaluable_samples",
    "wins",
    "win_rate",
    "average_return_pct",
    "median_return_pct",
    "average_win_pct",
    "average_loss_pct",
    "average_mfe_points",
    "average_mae_points",
]


@dataclass
class DayTradeBacktestResult:
    trades: pd.DataFrame
    ranges: pd.DataFrame
    h1: pd.DataFrame
    events: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=EVENT_COLUMNS))
    event_performance: pd.DataFrame = field(
        default_factory=lambda: pd.DataFrame(columns=EVENT_PERFORMANCE_COLUMNS)
    )
    event_paths: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=PATH_COLUMNS))
    event_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    occurrence_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    path_prefix_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    path_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    condition_summary: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass
class BoxIntervalBacktestResult:
    """Trades and summary produced by the BOX-only H1 backtest."""

    trades: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=BOX_INTERVAL_BACKTEST_COLUMNS))
    summary: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass
class DayTradeEventAnalysisResult:
    events: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=EVENT_COLUMNS))
    event_performance: pd.DataFrame = field(
        default_factory=lambda: pd.DataFrame(columns=EVENT_PERFORMANCE_COLUMNS)
    )
    event_paths: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=PATH_COLUMNS))
    event_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    occurrence_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    path_prefix_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    path_summary: pd.DataFrame = field(default_factory=pd.DataFrame)
    condition_summary: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass(frozen=True)
class SessionTemplateSpec:
    template: str
    display_timezone: str
    market_timezone: str
    market_start: str
    market_end: str
    display_start: str
    display_end: str


@dataclass(frozen=True)
class BoxIntervalDiagnosticConfig:
    session_template: str = SESSION_TEMPLATE_US_EQUITY_REGULAR
    display_timezone: str = TAIPEI_TIMEZONE
    market_session_timezone: str = US_MARKET_TIMEZONE
    market_session_start: str = "09:30"
    market_session_end: str = "16:00"
    box_session_mode: str = BOX_INTERVAL_SESSION_MODE_FIXED
    box_market_session_timezone: str = US_MARKET_TIMEZONE
    box_market_session_start: str = "09:30"
    box_market_session_end: str = "16:00"
    box_h1_alignment: str = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR
    rolling_rank_sessions: int = 20


@dataclass
class BoxIntervalDiagnosticResult:
    ranges: pd.DataFrame = field(default_factory=lambda: pd.DataFrame(columns=BOX_INTERVAL_DIAGNOSTIC_COLUMNS))
    h1: pd.DataFrame = field(default_factory=pd.DataFrame)


def normalize_entry_mode(value: Any) -> str:
    raw = str(value or "").strip().lower()
    aliases = {
        "": "both",
        "all": "both",
        "both": "both",
        "breakout": "breakout",
        "true_breakout": "breakout",
        "false": "false_breakout",
        "fake": "false_breakout",
        "fake_breakout": "false_breakout",
        "false_breakout": "false_breakout",
    }
    mode = aliases.get(raw, raw)
    if mode not in {"both", "breakout", "false_breakout"}:
        raise ValueError("entry_mode must be one of: both, breakout, false_breakout")
    return mode


def normalize_higher_timeframe_level_mode(value: Any) -> str:
    raw = str(value or "").strip().lower()
    aliases = {
        "": "direction_only",
        "off": "direction_only",
        "direction": "direction_only",
        "direction_only": "direction_only",
        "filter": "direction_only",
        "tp_sl": "tp_sl",
        "tpsl": "tp_sl",
        "levels": "tp_sl",
        "higher_timeframe": "tp_sl",
        "htf": "tp_sl",
    }
    mode = aliases.get(raw, raw)
    if mode not in {"direction_only", "tp_sl"}:
        raise ValueError("higher_timeframe_level_mode must be one of: direction_only, tp_sl")
    return mode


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


def normalize_session_template(value: Any) -> str:
    raw = str(value or "").strip().lower()
    aliases = {
        "": SESSION_TEMPLATE_MANUAL,
        "manual": SESSION_TEMPLATE_MANUAL,
        "custom": SESSION_TEMPLATE_MANUAL,
        "auto_us": SESSION_TEMPLATE_US_EQUITY_REGULAR,
        "us": SESSION_TEMPLATE_US_EQUITY_REGULAR,
        "us_regular": SESSION_TEMPLATE_US_EQUITY_REGULAR,
        "us_equity": SESSION_TEMPLATE_US_EQUITY_REGULAR,
        "us_equity_regular": SESSION_TEMPLATE_US_EQUITY_REGULAR,
        "auto_tw": SESSION_TEMPLATE_TW_EQUITY_REGULAR,
        "tw": SESSION_TEMPLATE_TW_EQUITY_REGULAR,
        "taiwan": SESSION_TEMPLATE_TW_EQUITY_REGULAR,
        "tw_equity": SESSION_TEMPLATE_TW_EQUITY_REGULAR,
        "tw_equity_regular": SESSION_TEMPLATE_TW_EQUITY_REGULAR,
        "tx": SESSION_TEMPLATE_TW_FUTURES_FULL,
        "txf": SESSION_TEMPLATE_TW_FUTURES_FULL,
        "tw_futures": SESSION_TEMPLATE_TW_FUTURES_FULL,
        "tw_futures_full": SESSION_TEMPLATE_TW_FUTURES_FULL,
    }
    template = aliases.get(raw, raw)
    if template not in SESSION_TEMPLATE_VALUES:
        supported = ", ".join(SESSION_TEMPLATE_VALUES)
        raise ValueError(f"session_template must be one of: {supported}")
    return template


def is_taiwan_session_product(product: Any, symbol: Any = "") -> bool:
    product_text = str(product or "").strip().upper()
    symbol_text = str(symbol or "").strip().upper()
    if product_text == "^TWII" or symbol_text == "^TWII":
        return True
    if product_text.isdigit() or symbol_text.isdigit():
        return True
    return symbol_text.endswith((".TW", ".TWO"))


def product_session_config(
    product: Any,
    *,
    symbol: Any = "",
    reference_date: Any = None,
    display_timezone: str = TAIPEI_TIMEZONE,
) -> dict[str, str]:
    return {
        "session_template": SESSION_TEMPLATE_MANUAL,
        "session_timezone": str(display_timezone or TAIPEI_TIMEZONE).strip(),
        "box_session_start": DEFAULT_BOX_SESSION_START,
        "box_session_end": DEFAULT_BOX_SESSION_END,
        "trade_session_start": DEFAULT_TRADE_SESSION_START,
        "trade_session_end": DEFAULT_TRADE_SESSION_END,
        "market_session_timezone": "",
        "market_session_start": "",
        "market_session_end": "",
    }


def session_config_for_template(
    session_template: Any,
    *,
    reference_date: Any = None,
    display_timezone: str = TAIPEI_TIMEZONE,
    market_session_timezone: str = "",
    market_session_start: str = "",
    market_session_end: str = "",
) -> dict[str, str]:
    spec = resolve_session_template_spec(
        session_template,
        reference_date=reference_date,
        display_timezone=display_timezone,
        market_session_timezone=market_session_timezone,
        market_session_start=market_session_start,
        market_session_end=market_session_end,
    )
    return {
        "session_template": spec.template,
        "session_timezone": spec.display_timezone,
        "box_session_start": spec.display_start,
        "box_session_end": spec.display_end,
        "trade_session_start": spec.display_start,
        "trade_session_end": spec.display_end,
        "market_session_timezone": spec.market_timezone,
        "market_session_start": spec.market_start,
        "market_session_end": spec.market_end,
    }


def refresh_session_display_config(cfg: dict[str, Any], *, reference_date: Any = None) -> dict[str, Any]:
    out = dict(cfg)
    template = normalize_session_template(out.get("session_template", SESSION_TEMPLATE_MANUAL))
    if template == SESSION_TEMPLATE_MANUAL:
        out["session_template"] = SESSION_TEMPLATE_MANUAL
        return out
    display_timezone = str(out.get("session_timezone") or TAIPEI_TIMEZONE).strip()
    refreshed = session_config_for_template(
        template,
        reference_date=reference_date,
        display_timezone=display_timezone,
        market_session_timezone=str(out.get("market_session_timezone", "")).strip(),
        market_session_start=str(out.get("market_session_start", "")).strip(),
        market_session_end=str(out.get("market_session_end", "")).strip(),
    )
    out.update(refreshed)
    return out


def resolve_session_template_spec(
    session_template: Any,
    *,
    reference_date: Any = None,
    display_timezone: str = TAIPEI_TIMEZONE,
    market_session_timezone: str = "",
    market_session_start: str = "",
    market_session_end: str = "",
) -> SessionTemplateSpec:
    template = normalize_session_template(session_template)
    if template == SESSION_TEMPLATE_MANUAL:
        raise ValueError("manual session_template does not have automatic market session defaults.")
    defaults = SESSION_TEMPLATE_DEFAULTS[template]
    market_timezone = str(market_session_timezone or defaults["market_session_timezone"]).strip()
    market_start = str(market_session_start or defaults["market_session_start"]).strip()
    market_end = str(market_session_end or defaults["market_session_end"]).strip()
    display_timezone = str(display_timezone or TAIPEI_TIMEZONE).strip()
    display_start, display_end = session_times_for_reference_date(
        market_timezone=market_timezone,
        market_session_start=market_start,
        market_session_end=market_end,
        reference_date=reference_date,
        display_timezone=display_timezone,
    )
    return SessionTemplateSpec(
        template=template,
        display_timezone=display_timezone,
        market_timezone=market_timezone,
        market_start=market_start,
        market_end=market_end,
        display_start=display_start,
        display_end=display_end,
    )


def session_times_for_reference_date(
    *,
    market_timezone: str,
    market_session_start: str,
    market_session_end: str,
    reference_date: Any = None,
    display_timezone: str = TAIPEI_TIMEZONE,
) -> tuple[str, str]:
    ref_date = _coerce_reference_date(reference_date)
    market_tz = _get_timezone(market_timezone, "market_session_timezone")
    display_tz = _get_timezone(display_timezone, "session_timezone")
    start_time = _parse_session_clock(market_session_start, "market_session_start")
    end_time = _parse_session_clock(market_session_end, "market_session_end")
    start_dt = datetime.combine(ref_date, start_time, tzinfo=market_tz).astimezone(display_tz)
    end_dt = datetime.combine(ref_date, end_time, tzinfo=market_tz).astimezone(display_tz)
    return start_dt.strftime("%H:%M"), end_dt.strftime("%H:%M")


def normalize_box_interval_session_mode(value: Any) -> str:
    raw = str(value or BOX_INTERVAL_SESSION_MODE_FIXED).strip().lower()
    aliases = {
        "": BOX_INTERVAL_SESSION_MODE_FIXED,
        "manual": BOX_INTERVAL_SESSION_MODE_FIXED,
        "local": BOX_INTERVAL_SESSION_MODE_FIXED,
        "fixed": BOX_INTERVAL_SESSION_MODE_FIXED,
        "market": BOX_INTERVAL_SESSION_MODE_MARKET,
        "timezone": BOX_INTERVAL_SESSION_MODE_MARKET,
        "tz": BOX_INTERVAL_SESSION_MODE_MARKET,
    }
    mode = aliases.get(raw, raw)
    if mode not in BOX_INTERVAL_SESSION_MODE_VALUES:
        raise ValueError("session mode must be 'fixed' or 'market'.")
    return mode


def normalize_box_interval_h1_alignment(value: Any) -> str:
    raw = str(value or BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR).strip().lower()
    aliases = {
        "": BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
        "containing": BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
        "containing_bar": BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
        "include_bar": BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
    }
    alignment = aliases.get(raw, raw)
    if alignment not in BOX_INTERVAL_H1_ALIGNMENT_VALUES:
        raise ValueError("H1 alignment must be 'containing_bar'.")
    return alignment


def backtest_day_trade_h1_va_strategy(
    h1_csv: str | Path,
    *,
    enabled: bool = True,
    symbol: str = "",
    entry_mode: str = "both",
    session_template: str = SESSION_TEMPLATE_MANUAL,
    session_timezone: str = "",
    box_session_start: str = DEFAULT_BOX_SESSION_START,
    box_session_end: str = DEFAULT_BOX_SESSION_END,
    trade_session_start: str = DEFAULT_TRADE_SESSION_START,
    trade_session_end: str = DEFAULT_TRADE_SESSION_END,
    day_session_start: str | None = None,
    day_session_end: str | None = None,
    night_session_start: str | None = None,
    night_session_end: str | None = None,
    market_session_timezone: str = "",
    market_session_start: str = "",
    market_session_end: str = "",
    breakout_buffer_pct: float = 0.0,
    pierce_buffer_pct: float = 0.0,
    sl_buffer_pct: float = 0.0,
    same_bar_exit_priority: str = "sl_first",
    force_session_close_exit: bool = True,
    start_date: Any = None,
    end_date: Any = None,
    as_of: Any = None,
    encoding: str | None = None,
    direction_events: pd.DataFrame | None = None,
    higher_timeframe_level_mode: str = "direction_only",
    workers: Any = 1,
    stop_requested: Callable[[], bool] | None = None,
    progress_callback: Callable[[dict[str, Any]], None] | None = None,
) -> DayTradeBacktestResult:
    _check_analysis_cancelled(stop_requested)
    _report_analysis_progress(progress_callback, phase="prepare", current=0, total=1, percent=0, message="準備分析資料")
    if not bool(enabled):
        return DayTradeBacktestResult(
            trades=pd.DataFrame(columns=TRADE_COLUMNS),
            ranges=pd.DataFrame(columns=RANGE_COLUMNS),
            h1=pd.DataFrame(),
        )

    mode = normalize_entry_mode(entry_mode)
    priority = str(same_bar_exit_priority or "sl_first").strip().lower()
    if priority not in {"sl_first", "tp_first"}:
        raise ValueError("same_bar_exit_priority must be 'sl_first' or 'tp_first'.")
    level_mode = normalize_higher_timeframe_level_mode(higher_timeframe_level_mode)
    worker_count = resolve_worker_count(workers)

    day_night_values = (
        day_session_start,
        day_session_end,
        night_session_start,
        night_session_end,
    )
    use_day_night_sessions = any(value is not None for value in day_night_values)
    if use_day_night_sessions and not all(value is not None and str(value).strip() for value in day_night_values):
        raise ValueError("day/night session mode requires all four session times.")

    template = normalize_session_template(session_template)
    if template == SESSION_TEMPLATE_MANUAL:
        display_timezone = str(session_timezone or TAIPEI_TIMEZONE).strip()
        box_start_min = _parse_session_time(box_session_start, "box_session_start")
        box_end_min = _parse_session_time(box_session_end, "box_session_end")
        trade_start_min = _parse_session_time(trade_session_start, "trade_session_start")
        trade_end_min = _parse_session_time(trade_session_end, "trade_session_end")
        if box_start_min == box_end_min:
            raise ValueError("box_session_start and box_session_end cannot be the same time.")
        if not use_day_night_sessions and trade_start_min == trade_end_min:
            raise ValueError("trade_session_start and trade_session_end cannot be the same time.")

        h1 = load_h1_ohlcv(h1_csv, session_timezone=display_timezone, encoding=encoding)
    else:
        spec = resolve_session_template_spec(
            template,
            reference_date=start_date,
            display_timezone=str(session_timezone or TAIPEI_TIMEZONE).strip(),
            market_session_timezone=market_session_timezone,
            market_session_start=market_session_start,
            market_session_end=market_session_end,
        )
        h1 = load_h1_ohlcv(h1_csv, session_timezone=spec.display_timezone, encoding=encoding)
        box_start_min = _parse_session_time(spec.display_start, "box_session_start")
        box_end_min = _parse_session_time(spec.display_end, "box_session_end")
        trade_start_min = box_start_min
        trade_end_min = box_end_min
        if box_start_min == box_end_min:
            raise ValueError("box_session_start and box_session_end cannot be the same time.")

    _check_analysis_cancelled(stop_requested)
    _report_analysis_progress(progress_callback, phase="prepare", current=1, total=1, percent=15, message="資料準備完成")
    h1 = attach_day_trade_session_columns(
        h1,
        box_start_min=box_start_min,
        box_end_min=box_end_min,
        trade_start_min=trade_start_min,
        trade_end_min=trade_end_min,
    )
    if use_day_night_sessions:
        day_start_min = _parse_session_time(day_session_start, "day_session_start")
        day_end_min = _parse_session_time(day_session_end, "day_session_end")
        night_start_min = _parse_session_time(night_session_start, "night_session_start")
        night_end_min = _parse_session_time(night_session_end, "night_session_end")
        h1 = attach_day_night_session_columns(
            h1,
            day_start_min=day_start_min,
            day_end_min=day_end_min,
            night_start_min=night_start_min,
            night_end_min=night_end_min,
        )
    analysis_as_of = _resolved_analysis_as_of(end_date=end_date, as_of=as_of)
    causal_h1 = completed_h1_bars_as_of(h1, as_of=analysis_as_of) if use_day_night_sessions else h1
    range_h1 = causal_h1[causal_h1["in_box_session"] & causal_h1["box_session_date"].notna()].copy()
    range_h1["session_date"] = range_h1["box_session_date"]
    range_h1 = range_h1.sort_values(["session_date", "Date"]).reset_index(drop=True)
    execution_h1 = causal_h1[
        causal_h1["in_trade_session"] & causal_h1["trade_session_date"].notna()
    ].copy()
    execution_h1["session_date"] = execution_h1["trade_session_date"]
    execution_h1 = execution_h1.sort_values(["session_date", "Date"]).reset_index(drop=True)

    _check_analysis_cancelled(stop_requested)
    _report_analysis_progress(progress_callback, phase="box", current=0, total=max(1, len(range_h1)), percent=20, message="建立 Box 區間")
    if use_day_night_sessions:
        ranges = build_locked_day_night_ranges(
            range_h1,
            execution_h1=execution_h1,
            box_start_min=box_start_min,
            box_end_min=box_end_min,
            workers=worker_count,
            stop_requested=stop_requested,
        )
    else:
        ranges = build_yesterday_va_ranges(
            range_h1,
            execution_h1=execution_h1,
            workers=worker_count,
            stop_requested=stop_requested,
        )
    _check_analysis_cancelled(stop_requested)
    _report_analysis_progress(progress_callback, phase="box", current=len(range_h1), total=max(1, len(range_h1)), percent=40, message="Box 區間建立完成")
    direction_by_session = build_session_direction_filter(execution_h1, direction_events)
    analysis = DayTradeEventAnalysisResult()
    if use_day_night_sessions:
        _report_analysis_progress(progress_callback, phase="events", current=0, total=max(1, len(execution_h1)), percent=42, message="分析突破與回測事件")
        analysis = analyze_day_trade_events(
            execution_h1,
            ranges,
            start_date=start_date,
            end_date=end_date,
            as_of=analysis_as_of,
            stop_requested=stop_requested,
        )
        _check_analysis_cancelled(stop_requested)
        _report_analysis_progress(progress_callback, phase="events", current=len(execution_h1), total=max(1, len(execution_h1)), percent=70, message="事件分析完成")
        _report_analysis_progress(progress_callback, phase="simulate", current=0, total=max(1, len(analysis.events)), percent=72, message="模擬交易結果")
        trades = simulate_day_trades_from_events(
            execution_h1,
            ranges,
            analysis.events,
            symbol=symbol,
            entry_mode=mode,
            sl_buffer_pct=float(sl_buffer_pct),
            same_bar_exit_priority=priority,
            force_session_close_exit=bool(force_session_close_exit),
            start_date=start_date,
            end_date=end_date,
            as_of=analysis_as_of,
            direction_by_session=direction_by_session,
            higher_timeframe_level_mode=level_mode,
            stop_requested=stop_requested,
        )
    else:
        _report_analysis_progress(progress_callback, phase="simulate", current=0, total=max(1, len(execution_h1)), percent=42, message="模擬交易結果")
        trades = simulate_day_trades(
            execution_h1,
            ranges,
            symbol=symbol,
            entry_mode=mode,
            breakout_buffer_pct=float(breakout_buffer_pct),
            pierce_buffer_pct=float(pierce_buffer_pct),
            sl_buffer_pct=float(sl_buffer_pct),
            same_bar_exit_priority=priority,
            force_session_close_exit=bool(force_session_close_exit),
            start_date=start_date,
            end_date=end_date,
            direction_by_session=direction_by_session,
            higher_timeframe_level_mode=level_mode,
            workers=worker_count,
            stop_requested=stop_requested,
        )

    _check_analysis_cancelled(stop_requested)
    simulation_total = len(analysis.events) if use_day_night_sessions else len(execution_h1)
    _report_analysis_progress(progress_callback, phase="simulate", current=simulation_total, total=max(1, simulation_total), percent=90, message="交易模擬完成")
    _report_analysis_progress(progress_callback, phase="summary", current=0, total=1, percent=92, message="整理統計結果")

    if use_day_night_sessions:
        display_h1 = _filter_by_trade_session_date(
            execution_h1,
            start_date=start_date,
            end_date=end_date,
        )
        display_ranges = _filter_by_trade_session_date(
            ranges,
            start_date=start_date,
            end_date=end_date,
        )
    else:
        start_ts = _date_bound(start_date, end_of_day=False)
        end_ts = _date_bound(end_date, end_of_day=True)
        display_h1 = h1.copy()
        if start_ts is not None:
            display_h1 = display_h1[display_h1["Date"] >= start_ts]
        if end_ts is not None:
            display_h1 = display_h1[display_h1["Date"] <= end_ts]
        display_h1 = display_h1.reset_index(drop=True)
        display_ranges = ranges

    _check_analysis_cancelled(stop_requested)
    result = DayTradeBacktestResult(
        trades=_ensure_columns(trades, TRADE_COLUMNS),
        ranges=_ensure_columns(display_ranges, RANGE_COLUMNS),
        h1=display_h1,
        events=analysis.events,
        event_performance=analysis.event_performance,
        event_paths=analysis.event_paths,
        event_summary=analysis.event_summary,
        occurrence_summary=analysis.occurrence_summary,
        path_prefix_summary=analysis.path_prefix_summary,
        path_summary=analysis.path_summary,
        condition_summary=analysis.condition_summary,
    )
    _report_analysis_progress(progress_callback, phase="summary", current=1, total=1, percent=100, message="分析完成")
    return result


def load_h1_ohlcv(h1_csv: str | Path, *, session_timezone: str, encoding: str | None = None) -> pd.DataFrame:
    path = Path(h1_csv)
    if not path.exists():
        raise FileNotFoundError(f"Missing H1K CSV: {path}")
    df = pd.read_csv(path, encoding=encoding)
    missing = {"Date", "Open", "High", "Low", "Close"} - set(df.columns)
    if missing:
        raise ValueError(f"H1K CSV missing required columns: {sorted(missing)}")

    out = df.copy()
    local_dt = _parse_local_datetime_series(out["Date"], session_timezone)
    out["Date"] = local_dt.dt.tz_localize(None)
    for col in ("Open", "High", "Low", "Close", "Volume"):
        if col not in out.columns:
            out[col] = 0
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["Date", "Open", "High", "Low", "Close"]).copy()
    out = out[(out["Open"] != 0) & (out["High"] != 0) & (out["Low"] != 0) & (out["Close"] != 0)]
    return out.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)


def calculate_box_interval_diagnostics(
    h1: pd.DataFrame,
    *,
    config: BoxIntervalDiagnosticConfig | None = None,
    start_date: Any = None,
    end_date: Any = None,
) -> BoxIntervalDiagnosticResult:
    cfg = config or BoxIntervalDiagnosticConfig()
    template = normalize_session_template(cfg.session_template)
    if template != SESSION_TEMPLATE_US_EQUITY_REGULAR:
        raise ValueError("BOX interval diagnostic currently supports us_equity_regular only.")
    display_timezone = str(cfg.display_timezone or TAIPEI_TIMEZONE).strip()
    box_session_mode = normalize_box_interval_session_mode(cfg.box_session_mode)
    if box_session_mode == BOX_INTERVAL_SESSION_MODE_MARKET:
        market_timezone = str(cfg.box_market_session_timezone or US_MARKET_TIMEZONE).strip()
        market_start = _parse_session_clock(cfg.box_market_session_start, "box_market_session_start")
        market_end = _parse_session_clock(cfg.box_market_session_end, "box_market_session_end")
        h1_alignment = normalize_box_interval_h1_alignment(cfg.box_h1_alignment)
    else:
        market_timezone = str(cfg.market_session_timezone or display_timezone).strip()
        market_start = _parse_session_clock(cfg.market_session_start, "market_session_start")
        market_end = _parse_session_clock(cfg.market_session_end, "market_session_end")
        h1_alignment = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR
    market_tz = _get_timezone(market_timezone, "market_session_timezone")
    display_tz = _get_timezone(display_timezone, "session_timezone")
    if market_start == market_end:
        raise ValueError("market_session_start and market_session_end cannot be the same time.")

    normalized_h1 = _prepare_box_interval_h1(h1, display_timezone=display_timezone, market_tz=market_tz)
    if normalized_h1.empty:
        return BoxIntervalDiagnosticResult(
            ranges=pd.DataFrame(columns=BOX_INTERVAL_DIAGNOSTIC_COLUMNS),
            h1=normalized_h1,
        )

    start_market_date = _coerce_market_date_filter(start_date)
    end_market_date = _coerce_market_date_filter(end_date)
    market_dates = sorted(date_value for date_value in normalized_h1["_market_date"].dropna().unique())
    if start_market_date is not None:
        market_dates = [date_value for date_value in market_dates if date_value >= start_market_date]
    if end_market_date is not None:
        market_dates = [date_value for date_value in market_dates if date_value <= end_market_date]

    cadence = _infer_box_interval_bar_cadence(normalized_h1["Date"])
    rows: list[dict[str, Any]] = []
    for market_date in market_dates:
        if box_session_mode == BOX_INTERVAL_SESSION_MODE_MARKET:
            display_start, display_end = _box_interval_market_display_bounds(
                market_date,
                market_tz=market_tz,
                display_tz=display_tz,
                market_start=market_start,
                market_end=market_end,
                h1_alignment=h1_alignment,
            )
        else:
            display_start, display_end = _box_interval_display_bounds(
                market_date,
                market_tz=market_tz,
                display_tz=display_tz,
                market_start=market_start,
                market_end=market_end,
            )
        # The BOX may cross midnight. Filter the complete H1 sequence first,
        # otherwise the after-midnight candles are lost to calendar-day grouping.
        all_dates = pd.to_datetime(normalized_h1["Date"], errors="coerce")
        session_bars = normalized_h1[
            (all_dates >= display_start)
            & (all_dates <= display_end)
        ].copy()
        day_end = display_start + pd.Timedelta(days=1)
        day_bars = normalized_h1[(all_dates >= display_start) & (all_dates < day_end)]
        bar_count = int(len(session_bars))
        if box_session_mode == BOX_INTERVAL_SESSION_MODE_MARKET and bar_count == 0:
            continue
        total_day_volume = pd.to_numeric(day_bars.get("Volume", pd.Series(0, index=day_bars.index)), errors="coerce").fillna(0).sum()
        session_volume = pd.to_numeric(
            session_bars.get("Volume", pd.Series(0, index=session_bars.index)),
            errors="coerce",
        ).fillna(0).sum()
        if bar_count:
            open_prices = pd.to_numeric(session_bars["Open"], errors="coerce")
            close_prices = pd.to_numeric(session_bars["Close"], errors="coerce")
            bullish_bar_count = int((close_prices > open_prices).sum())
            bearish_bar_count = int((close_prices < open_prices).sum())
            resistance_turns, support_turns = _box_interval_body_turns(session_bars)
            resistance_turn_count = len(resistance_turns)
            support_turn_count = len(support_turns)
            if resistance_turns and support_turns:
                range_high, range_high_turn_time = max(resistance_turns, key=lambda item: item[0])
                range_low, range_low_turn_time = min(support_turns, key=lambda item: item[0])
                box_render_mode = "support_resistance"
                reference_level = pd.NA
            elif resistance_turns:
                reference_level, range_high_turn_time = max(resistance_turns, key=lambda item: item[0])
                range_high = pd.NA
                range_low = pd.NA
                range_low_turn_time = pd.NaT
                box_render_mode = "resistance_reference"
            elif support_turns:
                reference_level, range_low_turn_time = min(support_turns, key=lambda item: item[0])
                range_high = pd.NA
                range_low = pd.NA
                range_high_turn_time = pd.NaT
                box_render_mode = "support_reference"
            else:
                range_high = pd.NA
                range_low = pd.NA
                box_render_mode = "none"
                reference_level = pd.NA
                range_high_turn_time = pd.NaT
                range_low_turn_time = pd.NaT
            avg_bar_volume = float(session_volume) / float(bar_count)
        else:
            range_high = pd.NA
            range_low = pd.NA
            bullish_bar_count = 0
            bearish_bar_count = 0
            resistance_turn_count = 0
            support_turn_count = 0
            range_high_turn_time = pd.NaT
            range_low_turn_time = pd.NaT
            box_render_mode = "none"
            reference_level = pd.NA
            avg_bar_volume = pd.NA
        if pd.notna(range_high) and pd.notna(range_low):
            range_width = float(range_high) - float(range_low)
        else:
            range_width = pd.NA
        volume_share_pct = (
            float(session_volume) / float(total_day_volume) * 100.0
            if float(total_day_volume) > 0
            else pd.NA
        )
        complete = _box_interval_session_complete(session_bars, display_start, display_end, cadence)
        rows.append(
            {
                "market_date": pd.Timestamp(market_date).strftime("%Y-%m-%d"),
                "display_start": display_start,
                "display_end": display_end,
                "bar_count": bar_count,
                "bullish_bar_count": bullish_bar_count,
                "bearish_bar_count": bearish_bar_count,
                "resistance_turn_count": resistance_turn_count,
                "support_turn_count": support_turn_count,
                "range_high_turn_time": range_high_turn_time,
                "range_low_turn_time": range_low_turn_time,
                "box_render_mode": box_render_mode,
                "reference_level": reference_level,
                "range_high": range_high,
                "range_low": range_low,
                "range_width": range_width,
                "session_volume": float(session_volume),
                "volume_share_pct": volume_share_pct,
                "avg_bar_volume": avg_bar_volume,
                "rolling_volume_rank_pct": pd.NA,
                "complete": bool(complete),
            }
        )

    ranges = pd.DataFrame(rows, columns=BOX_INTERVAL_DIAGNOSTIC_COLUMNS)
    if not ranges.empty:
        ranges["rolling_volume_rank_pct"] = _rolling_box_interval_volume_rank(
            ranges["session_volume"],
            window=cfg.rolling_rank_sessions,
        )
    display_h1 = normalized_h1.drop(columns=["_market_date", "_display_dt_aware"], errors="ignore").reset_index(drop=True)
    return BoxIntervalDiagnosticResult(
        ranges=_ensure_columns(ranges, BOX_INTERVAL_DIAGNOSTIC_COLUMNS),
        h1=display_h1,
    )


def calculate_box_weekly_diagnostics(
    dk: pd.DataFrame,
    *,
    start_date: Any = None,
    end_date: Any = None,
    as_of: Any = None,
    rolling_rank_weeks: int = 20,
) -> BoxIntervalDiagnosticResult:
    """Build Monday-Friday BOX diagnostics from daily OHLCV bars."""
    data = _prepare_box_interval_backtest_h1(dk)
    if data.empty:
        return BoxIntervalDiagnosticResult(
            ranges=pd.DataFrame(columns=BOX_INTERVAL_DIAGNOSTIC_COLUMNS),
            h1=data,
        )
    data["Date"] = pd.to_datetime(data["Date"], errors="coerce").dt.normalize()
    data = data[data["Date"].dt.weekday < 5].copy()
    if data.empty:
        return BoxIntervalDiagnosticResult(
            ranges=pd.DataFrame(columns=BOX_INTERVAL_DIAGNOSTIC_COLUMNS),
            h1=data,
        )
    data["_week_start"] = data["Date"] - pd.to_timedelta(data["Date"].dt.weekday, unit="D")
    start_filter = _coerce_market_date_filter(start_date)
    end_filter = _coerce_market_date_filter(end_date)
    effective_as_of = pd.Timestamp(as_of).normalize() if as_of is not None else pd.Timestamp.today().normalize()
    latest_data_date = pd.Timestamp(data["Date"].max()).normalize()
    rows: list[dict[str, Any]] = []
    for week_start_value, week_bars in data.groupby("_week_start", sort=True):
        week_start = pd.Timestamp(week_start_value).normalize()
        week_end = week_start + pd.Timedelta(days=4)
        if start_filter is not None and week_start.date() < start_filter:
            continue
        if end_filter is not None and week_start.date() > end_filter:
            continue
        week_bars = week_bars.sort_values("Date").copy()
        open_prices = pd.to_numeric(week_bars["Open"], errors="coerce")
        close_prices = pd.to_numeric(week_bars["Close"], errors="coerce")
        resistance_turns, support_turns = _box_interval_body_turns(week_bars)
        if resistance_turns and support_turns:
            range_high, range_high_turn_time = max(resistance_turns, key=lambda item: item[0])
            range_low, range_low_turn_time = min(support_turns, key=lambda item: item[0])
            render_mode = "support_resistance"
            reference_level = pd.NA
        elif resistance_turns:
            reference_level, range_high_turn_time = max(resistance_turns, key=lambda item: item[0])
            range_high, range_low, range_low_turn_time = pd.NA, pd.NA, pd.NaT
            render_mode = "resistance_reference"
        elif support_turns:
            reference_level, range_low_turn_time = min(support_turns, key=lambda item: item[0])
            range_high, range_low, range_high_turn_time = pd.NA, pd.NA, pd.NaT
            render_mode = "support_reference"
        else:
            range_high, range_low = pd.NA, pd.NA
            range_high_turn_time, range_low_turn_time = pd.NaT, pd.NaT
            render_mode, reference_level = "none", pd.NA
        volume = pd.to_numeric(
            week_bars.get("Volume", pd.Series(0, index=week_bars.index)),
            errors="coerce",
        ).fillna(0)
        session_volume = float(volume.sum())
        bar_count = int(len(week_bars))
        complete = bool(latest_data_date >= week_end or effective_as_of > week_end)
        rows.append(
            {
                "market_date": week_start.strftime("%Y-%m-%d"),
                "display_start": week_start,
                "display_end": week_end,
                "bar_count": bar_count,
                "bullish_bar_count": int((close_prices > open_prices).sum()),
                "bearish_bar_count": int((close_prices < open_prices).sum()),
                "resistance_turn_count": len(resistance_turns),
                "support_turn_count": len(support_turns),
                "range_high_turn_time": range_high_turn_time,
                "range_low_turn_time": range_low_turn_time,
                "box_render_mode": render_mode,
                "reference_level": reference_level,
                "range_high": range_high,
                "range_low": range_low,
                "range_width": (
                    float(range_high) - float(range_low)
                    if pd.notna(range_high) and pd.notna(range_low)
                    else pd.NA
                ),
                "session_volume": session_volume,
                "volume_share_pct": 100.0 if session_volume > 0 else pd.NA,
                "avg_bar_volume": session_volume / bar_count if bar_count else pd.NA,
                "rolling_volume_rank_pct": pd.NA,
                "complete": complete,
            }
        )
    ranges = pd.DataFrame(rows, columns=BOX_INTERVAL_DIAGNOSTIC_COLUMNS)
    if not ranges.empty:
        ranges["rolling_volume_rank_pct"] = _rolling_box_interval_volume_rank(
            ranges["session_volume"],
            window=max(1, int(rolling_rank_weeks)),
        )
    return BoxIntervalDiagnosticResult(
        ranges=_ensure_columns(ranges, BOX_INTERVAL_DIAGNOSTIC_COLUMNS),
        h1=data.drop(columns=["_week_start"], errors="ignore").reset_index(drop=True),
    )


def _box_interval_body_turns(bars: pd.DataFrame) -> tuple[list[tuple[float, pd.Timestamp]], list[tuple[float, pd.Timestamp]]]:
    """Return resistance and support levels made by adjacent non-doji bodies."""
    resistance_turns: list[tuple[float, pd.Timestamp]] = []
    support_turns: list[tuple[float, pd.Timestamp]] = []
    previous_color = ""
    previous_close = pd.NA
    for _, bar in bars.sort_values("Date").iterrows():
        open_price = pd.to_numeric(bar.get("Open"), errors="coerce")
        close_price = pd.to_numeric(bar.get("Close"), errors="coerce")
        turn_time = pd.to_datetime(bar.get("Date"), errors="coerce")
        if pd.isna(open_price) or pd.isna(close_price) or pd.isna(turn_time):
            continue
        if float(close_price) > float(open_price):
            color = "bullish"
        elif float(close_price) < float(open_price):
            color = "bearish"
        else:
            # A doji does not create a turn and does not interrupt the last
            # non-doji direction used to identify the next turn.
            continue
        if previous_color == "bullish" and color == "bearish":
            resistance_turns.append((max(float(previous_close), float(open_price)), pd.Timestamp(turn_time)))
        elif previous_color == "bearish" and color == "bullish":
            support_turns.append((min(float(previous_close), float(open_price)), pd.Timestamp(turn_time)))
        previous_color = color
        previous_close = float(close_price)
    return resistance_turns, support_turns


def _fixed_box_interval_backtest_window(
    source_end: Any,
    *,
    backtest_session_start: str | int = DEFAULT_TRADE_SESSION_START,
    backtest_session_end: str | int = DEFAULT_TRADE_SESSION_END,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    source_end_ts = pd.to_datetime(source_end, errors="coerce")
    if pd.isna(source_end_ts):
        raise ValueError("source_end must be a valid datetime.")
    source_end_ts = pd.Timestamp(source_end_ts)
    if isinstance(backtest_session_start, str):
        start_min = _parse_session_time(backtest_session_start, "backtest_session_start")
    else:
        start_min = int(backtest_session_start)
    if isinstance(backtest_session_end, str):
        end_min = _parse_session_time(backtest_session_end, "backtest_session_end")
    else:
        end_min = int(backtest_session_end)
    if not (0 <= start_min < 24 * 60) or not (0 <= end_min < 24 * 60):
        raise ValueError("backtest session minutes must be between 00:00 and 23:59.")

    completed_at = source_end_ts + pd.Timedelta(hours=1)
    trade_start = completed_at.normalize() + pd.Timedelta(minutes=start_min)
    if trade_start < completed_at:
        trade_start += pd.Timedelta(days=1)
    trade_end = trade_start.normalize() + pd.Timedelta(minutes=end_min)
    if trade_end <= trade_start:
        trade_end += pd.Timedelta(days=1)
    return trade_start, trade_end


def iter_box_interval_backtest_windows(
    source_end: Any,
    *,
    backtest_session_start: str | int = DEFAULT_TRADE_SESSION_START,
    backtest_session_end: str | int = DEFAULT_TRADE_SESSION_END,
    backtest_session_mode: str = BOX_INTERVAL_SESSION_MODE_FIXED,
    display_timezone: str = TAIPEI_TIMEZONE,
    backtest_market_session_timezone: str = US_MARKET_TIMEZONE,
    backtest_market_session_start: str = "09:30",
    backtest_market_session_end: str = "16:00",
    backtest_h1_alignment: str = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
    lookahead_days: int = BOX_INTERVAL_MARKET_WINDOW_LOOKAHEAD_DAYS,
) -> list[tuple[pd.Timestamp, pd.Timestamp]]:
    """Return candidate backtest windows after a finished BOX source bar."""
    mode = normalize_box_interval_session_mode(backtest_session_mode)
    if mode == BOX_INTERVAL_SESSION_MODE_FIXED:
        return [
            _fixed_box_interval_backtest_window(
                source_end,
                backtest_session_start=backtest_session_start,
                backtest_session_end=backtest_session_end,
            )
        ]

    source_end_ts = pd.to_datetime(source_end, errors="coerce")
    if pd.isna(source_end_ts):
        raise ValueError("source_end must be a valid datetime.")
    source_end_ts = pd.Timestamp(source_end_ts)
    if source_end_ts.tzinfo is not None:
        source_end_ts = source_end_ts.tz_convert(display_timezone).tz_localize(None)
    completed_at = source_end_ts + pd.Timedelta(hours=1)

    display_tz = _get_timezone(display_timezone, "session_timezone")
    market_tz = _get_timezone(backtest_market_session_timezone, "backtest_market_session_timezone")
    market_start = _parse_session_clock(backtest_market_session_start, "backtest_market_session_start")
    market_end = _parse_session_clock(backtest_market_session_end, "backtest_market_session_end")
    if market_start == market_end:
        raise ValueError("backtest_market_session_start and backtest_market_session_end cannot be the same time.")
    h1_alignment = normalize_box_interval_h1_alignment(backtest_h1_alignment)
    source_aware = source_end_ts.tz_localize(display_tz)
    first_market_date = source_aware.tz_convert(market_tz).date()
    windows: list[tuple[pd.Timestamp, pd.Timestamp]] = []
    for offset in range(max(0, int(lookahead_days)) + 1):
        market_date = first_market_date + timedelta(days=offset)
        trade_start, trade_end = _box_interval_market_display_bounds(
            market_date,
            market_tz=market_tz,
            display_tz=display_tz,
            market_start=market_start,
            market_end=market_end,
            h1_alignment=h1_alignment,
        )
        if trade_start >= completed_at:
            windows.append((trade_start, trade_end))
    return windows


def box_interval_backtest_window(
    source_end: Any,
    *,
    backtest_session_start: str | int = DEFAULT_TRADE_SESSION_START,
    backtest_session_end: str | int = DEFAULT_TRADE_SESSION_END,
    backtest_session_mode: str = BOX_INTERVAL_SESSION_MODE_FIXED,
    display_timezone: str = TAIPEI_TIMEZONE,
    backtest_market_session_timezone: str = US_MARKET_TIMEZONE,
    backtest_market_session_start: str = "09:30",
    backtest_market_session_end: str = "16:00",
    backtest_h1_alignment: str = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    """Return the next complete backtest window after a finished BOX source bar."""
    windows = iter_box_interval_backtest_windows(
        source_end,
        backtest_session_start=backtest_session_start,
        backtest_session_end=backtest_session_end,
        backtest_session_mode=backtest_session_mode,
        display_timezone=display_timezone,
        backtest_market_session_timezone=backtest_market_session_timezone,
        backtest_market_session_start=backtest_market_session_start,
        backtest_market_session_end=backtest_market_session_end,
        backtest_h1_alignment=backtest_h1_alignment,
    )
    if not windows:
        raise ValueError("No candidate backtest window found within lookahead days.")
    return windows[0]


def _box_interval_complete_backtest_window_from_prepared(
    data: pd.DataFrame,
    source_end: Any,
    *,
    backtest_session_start: str | int = DEFAULT_TRADE_SESSION_START,
    backtest_session_end: str | int = DEFAULT_TRADE_SESSION_END,
    backtest_session_mode: str = BOX_INTERVAL_SESSION_MODE_FIXED,
    display_timezone: str = TAIPEI_TIMEZONE,
    backtest_market_session_timezone: str = US_MARKET_TIMEZONE,
    backtest_market_session_start: str = "09:30",
    backtest_market_session_end: str = "16:00",
    backtest_h1_alignment: str = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
    cadence: pd.Timedelta | None = None,
) -> tuple[pd.Timestamp, pd.Timestamp, pd.DataFrame] | None:
    if data.empty:
        return None
    source_end_ts = pd.to_datetime(source_end, errors="coerce")
    if pd.isna(source_end_ts):
        return None
    source_end_ts = pd.Timestamp(source_end_ts)
    if source_end_ts.tzinfo is not None:
        source_end_ts = source_end_ts.tz_convert(display_timezone).tz_localize(None)
    if not bool((data["Date"] == source_end_ts).any()):
        return None

    normalized_mode = normalize_box_interval_session_mode(backtest_session_mode)
    cadence = cadence if cadence is not None else _infer_box_interval_bar_cadence(data["Date"])
    candidate_windows = iter_box_interval_backtest_windows(
        source_end_ts,
        backtest_session_start=backtest_session_start,
        backtest_session_end=backtest_session_end,
        backtest_session_mode=normalized_mode,
        display_timezone=display_timezone,
        backtest_market_session_timezone=backtest_market_session_timezone,
        backtest_market_session_start=backtest_market_session_start,
        backtest_market_session_end=backtest_market_session_end,
        backtest_h1_alignment=backtest_h1_alignment,
    )
    for candidate_start, candidate_end in candidate_windows:
        candidate_bars = data[
            (data["Date"] >= candidate_start)
            & (data["Date"] <= candidate_end)
        ].reset_index(drop=True)
        if candidate_bars.empty:
            continue
        if normalized_mode == BOX_INTERVAL_SESSION_MODE_MARKET:
            if not _box_interval_session_complete(
                candidate_bars,
                candidate_start,
                candidate_end,
                cadence,
            ):
                continue
        elif pd.Timestamp(candidate_bars.iloc[-1]["Date"]) != candidate_end:
            continue
        return candidate_start, candidate_end, candidate_bars
    return None


def complete_box_interval_backtest_window(
    h1: pd.DataFrame,
    source_end: Any,
    *,
    backtest_session_start: str | int = DEFAULT_TRADE_SESSION_START,
    backtest_session_end: str | int = DEFAULT_TRADE_SESSION_END,
    backtest_session_mode: str = BOX_INTERVAL_SESSION_MODE_FIXED,
    display_timezone: str = TAIPEI_TIMEZONE,
    backtest_market_session_timezone: str = US_MARKET_TIMEZONE,
    backtest_market_session_start: str = "09:30",
    backtest_market_session_end: str = "16:00",
    backtest_h1_alignment: str = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
) -> tuple[pd.Timestamp, pd.Timestamp] | None:
    """Return the first data-complete backtest window after a BOX source bar."""
    data = _prepare_box_interval_backtest_h1(h1)
    found = _box_interval_complete_backtest_window_from_prepared(
        data,
        source_end,
        backtest_session_start=backtest_session_start,
        backtest_session_end=backtest_session_end,
        backtest_session_mode=backtest_session_mode,
        display_timezone=display_timezone,
        backtest_market_session_timezone=backtest_market_session_timezone,
        backtest_market_session_start=backtest_market_session_start,
        backtest_market_session_end=backtest_market_session_end,
        backtest_h1_alignment=backtest_h1_alignment,
    )
    if found is None:
        return None
    trade_start, trade_end, _ = found
    return trade_start, trade_end


def normalize_box_interval_tp_mode(value: Any) -> str:
    raw = str(value or BOX_INTERVAL_TP_MODE_BOX_EDGE).strip().lower()
    aliases = {
        "edge": BOX_INTERVAL_TP_MODE_BOX_EDGE,
        "box": BOX_INTERVAL_TP_MODE_BOX_EDGE,
        "box_edge": BOX_INTERVAL_TP_MODE_BOX_EDGE,
        "session": BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
        "close": BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
        "session_close": BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
    }
    mode = aliases.get(raw, raw)
    if mode not in BOX_INTERVAL_TP_MODE_VALUES:
        raise ValueError("tp_mode must be 'box_edge' or 'session_close'.")
    return mode


def normalize_box_interval_backtest_strategy(value: Any) -> str:
    raw = str(value or BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE).strip().lower()
    aliases = {
        "inside": BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
        "false_break_inside": BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
        "outside": BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
        "false_break_outside": BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
        "outside_reentry": BOX_INTERVAL_STRATEGY_OUTSIDE_RETURN,
        "outside_return": BOX_INTERVAL_STRATEGY_OUTSIDE_RETURN,
        "retest": BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST,
        "breakout_retest": BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST,
        "session_open_retest": BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST,
        "session_open_outside_retest": BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST,
        "legacy_false_break": BOX_INTERVAL_STRATEGY_FALSE_BREAK_RETURN_LEGACY,
        "false_break_return": BOX_INTERVAL_STRATEGY_FALSE_BREAK_RETURN_LEGACY,
        "legacy_false_break_reverse": BOX_INTERVAL_STRATEGY_FALSE_BREAK_REVERSE_LEGACY,
        "false_break_reverse": BOX_INTERVAL_STRATEGY_FALSE_BREAK_REVERSE_LEGACY,
    }
    normalized = aliases.get(raw, raw)
    if normalized not in BOX_INTERVAL_STRATEGY_VALUES:
        raise ValueError(
            "strategy must be one of: " + ", ".join(BOX_INTERVAL_STRATEGY_VALUES)
        )
    return normalized


def backtest_box_interval_strategies(
    h1: pd.DataFrame,
    ranges: pd.DataFrame,
    *,
    false_break_enabled: bool = True,
    false_break_reverse_enabled: bool = False,
    breakout_retest_enabled: bool = False,
    session_open_outside_retest_enabled: bool = False,
    outside_reentry_enabled: bool = True,
    same_bar_exit_priority: str = "sl_first",
    tp_mode: str = BOX_INTERVAL_TP_MODE_BOX_EDGE,
    backtest_session_start: str = DEFAULT_TRADE_SESSION_START,
    backtest_session_end: str = DEFAULT_TRADE_SESSION_END,
    backtest_session_mode: str = BOX_INTERVAL_SESSION_MODE_FIXED,
    display_timezone: str = TAIPEI_TIMEZONE,
    backtest_market_session_timezone: str = US_MARKET_TIMEZONE,
    backtest_market_session_start: str = "09:30",
    backtest_market_session_end: str = "16:00",
    backtest_h1_alignment: str = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
    strategy: str | None = None,
    _weekly_mode: bool = False,
    _as_of: Any = None,
) -> BoxIntervalBacktestResult:
    """Backtest completed BOX levels in the following H1 trading session.

    A BOX includes its configured ending H1 bar.  Its levels become usable only
    after that bar closes, so the next eligible H1 starts one hour later and
    runs through the following day's matching end-time H1 bar.  This prevents
    the strategies from trading on range information that was not yet known.
    """
    priority = str(same_bar_exit_priority or "sl_first").strip().lower()
    if priority not in {"sl_first", "tp_first"}:
        raise ValueError("same_bar_exit_priority must be 'sl_first' or 'tp_first'.")
    normalized_tp_mode = normalize_box_interval_tp_mode(tp_mode)
    normalized_backtest_session_mode = normalize_box_interval_session_mode(backtest_session_mode)
    backtest_start_min = _parse_session_time(backtest_session_start, "backtest_session_start")
    backtest_end_min = _parse_session_time(backtest_session_end, "backtest_session_end")

    if strategy is not None:
        strategies = [(normalize_box_interval_backtest_strategy(strategy), True)]
    else:
        strategies = [
            (BOX_INTERVAL_STRATEGY_FALSE_BREAK_RETURN_LEGACY, bool(false_break_enabled)),
            (BOX_INTERVAL_STRATEGY_FALSE_BREAK_REVERSE_LEGACY, bool(false_break_reverse_enabled)),
            (BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST, bool(breakout_retest_enabled)),
            (
                BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST,
                bool(session_open_outside_retest_enabled),
            ),
            (BOX_INTERVAL_STRATEGY_OUTSIDE_RETURN, bool(outside_reentry_enabled)),
        ]
    enabled_names = tuple(name for name, enabled in strategies if enabled)

    data = _prepare_box_interval_backtest_h1(h1)
    if data.empty or ranges is None or ranges.empty:
        return BoxIntervalBacktestResult(
            trades=pd.DataFrame(columns=BOX_INTERVAL_BACKTEST_COLUMNS),
            summary=_box_interval_backtest_summary(pd.DataFrame(columns=BOX_INTERVAL_BACKTEST_COLUMNS), enabled_names),
        )
    cadence = _infer_box_interval_bar_cadence(data["Date"])
    rows: list[dict[str, Any]] = []

    for box_index, (_, box) in enumerate(ranges.reset_index(drop=True).iterrows()):
        complete = box.get("complete", True)
        if not _box_interval_backtest_complete_value(complete):
            continue
        levels = _box_interval_backtest_levels(box)
        if levels is None:
            continue
        display_start = pd.to_datetime(box.get("display_start"), errors="coerce")
        display_end = pd.to_datetime(box.get("display_end"), errors="coerce")
        if (
            pd.isna(display_start)
            or pd.isna(display_end)
            or pd.Timestamp(display_end) <= pd.Timestamp(display_start)
        ):
            continue

        source_end = pd.Timestamp(display_end)
        if _weekly_mode:
            source_start = pd.Timestamp(display_start).normalize()
            source_end = source_start + pd.Timedelta(days=4)
            trade_start = source_start + pd.Timedelta(days=7)
            trade_end = trade_start + pd.Timedelta(days=4)
            trade_bars = data[
                (data["Date"] >= trade_start)
                & (data["Date"] <= trade_end)
                & (data["Date"].dt.weekday < 5)
            ].reset_index(drop=True)
            effective_as_of = (
                pd.Timestamp(_as_of).normalize()
                if _as_of is not None
                else pd.Timestamp.today().normalize()
            )
            latest_data_date = pd.Timestamp(data["Date"].max()).normalize()
            if trade_bars.empty or (latest_data_date < trade_end and effective_as_of <= trade_end):
                continue
        else:
            complete_window = _box_interval_complete_backtest_window_from_prepared(
                data,
                source_end,
                backtest_session_start=backtest_start_min,
                backtest_session_end=backtest_end_min,
                backtest_session_mode=normalized_backtest_session_mode,
                display_timezone=display_timezone,
                backtest_market_session_timezone=backtest_market_session_timezone,
                backtest_market_session_start=backtest_market_session_start,
                backtest_market_session_end=backtest_market_session_end,
                backtest_h1_alignment=backtest_h1_alignment,
                cadence=cadence,
            )
            # The final configured bar is required: it may close a position at TP,
            # SL, or the trading-session close.  Without it the window is partial.
            if complete_window is None:
                continue
            trade_start, trade_end, trade_bars = complete_window
        preceding_bars = data[data["Date"] < trade_start]
        first_previous = preceding_bars.iloc[-1] if not preceding_bars.empty else None

        for strategy, enabled in strategies:
            if not enabled:
                continue
            if (
                strategy == BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST
                and levels.get("render_mode") != "support_resistance"
            ):
                continue
            position: dict[str, Any] | None = None
            false_break_state = _new_box_interval_false_break_state()
            breakout_retest_state = _new_box_interval_breakout_retest_state()
            session_open_outside_retest_state = _new_box_interval_session_open_outside_retest_state()
            final_bar_index = len(trade_bars) - 1
            for bar_index, bar in trade_bars.iterrows():
                previous = trade_bars.iloc[bar_index - 1] if bar_index > 0 else first_previous
                candidates: list[dict[str, Any]] = []
                breakout_retest_candidate: dict[str, Any] | None = None
                session_open_outside_retest_candidate: dict[str, Any] | None = None
                if strategy in BOX_INTERVAL_FALSE_BREAK_STRATEGIES:
                    candidates = _box_interval_false_break_candidates(
                        bar,
                        previous,
                        levels=levels,
                        state=false_break_state,
                        bar_index=int(bar_index),
                    )
                    candidates = _filter_box_interval_false_break_candidates(
                        candidates,
                        levels=levels,
                        strategy=strategy,
                    )
                elif strategy == BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST and position is None:
                    breakout_retest_candidate = _box_interval_breakout_retest_candidate(
                        bar,
                        previous,
                        levels=levels,
                        state=breakout_retest_state,
                        bar_index=int(bar_index),
                    )
                elif (
                    strategy == BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST
                    and position is None
                ):
                    session_open_outside_retest_candidate = (
                        _box_interval_session_open_outside_retest_candidate(
                            bar,
                            levels=levels,
                            state=session_open_outside_retest_state,
                            bar_index=int(bar_index),
                        )
                    )

                if position is not None and bar_index > int(position["entry_bar_index"]):
                    closed = _close_box_interval_position_if_hit(position, bar, priority)
                    if closed is not None:
                        rows.append(closed)
                        position = None
                        if strategy in {
                            BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST,
                            BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST,
                        }:
                            continue
                        # A close-confirmed stop can reverse at the same Close
                        # when another independently armed signal completes.
                        if strategy not in BOX_INTERVAL_FALSE_BREAK_STRATEGIES or closed["exit_reason"] != "SL_LEVEL":
                            continue

                if position is not None:
                    continue

                # An entry at the final completed H1 would immediately need to
                # close at the same price, so the final bar only manages an
                # already-open position.
                if bar_index == final_bar_index:
                    continue

                if strategy in BOX_INTERVAL_FALSE_BREAK_STRATEGIES:
                    candidate = _select_box_interval_false_break_candidate(candidates, float(bar["Close"]))
                elif strategy == BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST:
                    candidate = breakout_retest_candidate
                elif strategy == BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST:
                    candidate = session_open_outside_retest_candidate
                else:
                    candidate = _box_interval_outside_entry_candidate(bar, previous, levels=levels)
                if candidate is None:
                    continue
                side = str(candidate["side"])
                if strategy == BOX_INTERVAL_STRATEGY_FALSE_BREAK_REVERSE_LEGACY:
                    side = "long" if side == "short" else "short"
                    trade_levels = {
                        "tp_level": pd.NA,
                        "sl_level": float(candidate["signal_level"]),
                    }
                elif strategy == BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST:
                    trade_levels = _box_interval_breakout_retest_position_levels(
                        side,
                        levels,
                        normalized_tp_mode,
                        signal_level=float(candidate["signal_level"]),
                    )
                elif strategy == BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST:
                    trade_levels = _box_interval_session_open_outside_retest_position_levels(
                        side,
                        levels,
                        normalized_tp_mode,
                        signal_level=float(candidate["signal_level"]),
                    )
                elif strategy == BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE:
                    trade_levels = _box_interval_false_break_outside_position_levels(
                        side,
                        levels,
                        normalized_tp_mode,
                        signal_level=float(candidate["signal_level"]),
                    )
                else:
                    trade_levels = _box_interval_position_levels(
                        side,
                        levels,
                        normalized_tp_mode,
                        signal_boundary=str(candidate["signal_boundary"]),
                        signal_level=float(candidate["signal_level"]),
                    )
                if trade_levels is None:
                    continue
                if strategy == BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST:
                    breakout_retest_state = _new_box_interval_breakout_retest_state()
                entry_price = (
                    float(candidate["signal_level"])
                    if strategy
                    in {
                        BOX_INTERVAL_STRATEGY_BREAKOUT_RETEST,
                        BOX_INTERVAL_STRATEGY_SESSION_OPEN_OUTSIDE_RETEST,
                    }
                    else float(bar["Close"])
                )
                position = {
                    "strategy": strategy,
                    "box_index": int(box_index),
                    "market_date": box.get("market_date", ""),
                    "display_start": pd.Timestamp(display_start),
                    "display_end": pd.Timestamp(display_end),
                    "trade_start": trade_start,
                    "trade_end": trade_end,
                    "side": side,
                    "signal_boundary": candidate["signal_boundary"],
                    "signal_pattern": candidate["signal_pattern"],
                    "signal_level": float(candidate["signal_level"]),
                    "entry_date": pd.Timestamp(bar["Date"]),
                    "entry_price": entry_price,
                    "tp_level": trade_levels["tp_level"],
                    "sl_level": trade_levels["sl_level"],
                    "entry_bar_index": int(bar_index),
                }

            if position is not None:
                last_bar = trade_bars.iloc[-1]
                rows.append(
                    _close_box_interval_position(
                        position,
                        last_bar["Date"],
                        float(last_bar["Close"]),
                        "TRADE_SESSION_CLOSE",
                    )
                )

    trades = pd.DataFrame(rows, columns=BOX_INTERVAL_BACKTEST_COLUMNS)
    if not trades.empty:
        trades = trades.sort_values(["entry_date", "strategy", "exit_date"]).reset_index(drop=True)
    return BoxIntervalBacktestResult(
        trades=_ensure_columns(trades, BOX_INTERVAL_BACKTEST_COLUMNS),
        summary=_box_interval_backtest_summary(trades, enabled_names),
    )


def backtest_box_weekly_strategies(
    dk: pd.DataFrame,
    ranges: pd.DataFrame,
    *,
    false_break_enabled: bool = True,
    false_break_reverse_enabled: bool = False,
    breakout_retest_enabled: bool = False,
    session_open_outside_retest_enabled: bool = False,
    outside_reentry_enabled: bool = True,
    same_bar_exit_priority: str = "sl_first",
    tp_mode: str = BOX_INTERVAL_TP_MODE_BOX_EDGE,
    strategy: str | None = None,
    as_of: Any = None,
) -> BoxIntervalBacktestResult:
    """Backtest weekly BOX levels on the following Monday-Friday daily bars."""
    return backtest_box_interval_strategies(
        dk,
        ranges,
        false_break_enabled=false_break_enabled,
        false_break_reverse_enabled=false_break_reverse_enabled,
        breakout_retest_enabled=breakout_retest_enabled,
        session_open_outside_retest_enabled=session_open_outside_retest_enabled,
        outside_reentry_enabled=outside_reentry_enabled,
        same_bar_exit_priority=same_bar_exit_priority,
        tp_mode=tp_mode,
        strategy=strategy,
        _weekly_mode=True,
        _as_of=as_of,
    )


def _box_interval_backtest_complete_value(value: Any) -> bool:
    """Treat missing legacy completeness values as complete for API callers."""
    if value is None or pd.isna(value):
        return True
    if isinstance(value, str):
        return value.strip().lower() not in {"0", "false", "no", "off"}
    return bool(value)


def _prepare_box_interval_backtest_h1(h1: pd.DataFrame) -> pd.DataFrame:
    if h1 is None or h1.empty:
        return pd.DataFrame()
    required = {"Date", "Open", "High", "Low", "Close"}
    if required - set(h1.columns):
        raise ValueError(f"H1K data missing required columns: {sorted(required - set(h1.columns))}")
    out = h1.copy()
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce")
    if getattr(out["Date"].dt, "tz", None) is not None:
        out["Date"] = out["Date"].dt.tz_localize(None)
    for column in ("Open", "High", "Low", "Close"):
        out[column] = pd.to_numeric(out[column], errors="coerce")
    out = out.dropna(subset=["Date", "Open", "High", "Low", "Close"])
    return out.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)


def _finite_float(value: Any) -> float | None:
    number = pd.to_numeric(value, errors="coerce")
    if pd.isna(number):
        return None
    result = float(number)
    return result if np.isfinite(result) else None


def _box_interval_backtest_levels(box: pd.Series) -> dict[str, Any] | None:
    raw_mode = box.get("box_render_mode")
    mode = "" if pd.isna(raw_mode) else str(raw_mode).strip().lower()
    legacy_modes = {
        "bullish_reference": "support_reference",
        "bearish_reference": "resistance_reference",
    }
    mode = legacy_modes.get(mode, mode)
    if mode not in {"support_resistance", "resistance_reference", "support_reference"}:
        return None
    high = _finite_float(box.get("range_high"))
    low = _finite_float(box.get("range_low"))
    reference = _finite_float(box.get("reference_level"))
    if mode == "support_resistance":
        if high is None or low is None:
            return None
        if high < low:
            high, low = low, high
        if high <= low:
            return None
        return {
            "render_mode": mode,
            "resistance": high,
            "support": low,
            "has_box_edge_tp": True,
        }
    if mode == "resistance_reference":
        level = reference if reference is not None else high
        if level is None:
            return None
        return {
            "render_mode": mode,
            "resistance": level,
            "support": None,
            "has_box_edge_tp": False,
        }
    level = reference if reference is not None else low
    if level is None:
        return None
    return {
        "render_mode": mode,
        "resistance": None,
        "support": level,
        "has_box_edge_tp": False,
    }


def _box_interval_position_levels(
    side: str,
    levels: dict[str, Any],
    tp_mode: str,
    *,
    signal_boundary: str,
    signal_level: float,
) -> dict[str, Any] | None:
    resistance = levels.get("resistance")
    support = levels.get("support")
    if side == "long":
        tp_level = (
            resistance
            if (
                signal_boundary == "box_bottom"
                and levels.get("has_box_edge_tp")
                and tp_mode == BOX_INTERVAL_TP_MODE_BOX_EDGE
            )
            else pd.NA
        )
        return {"tp_level": tp_level, "sl_level": float(signal_level)}
    if side == "short":
        tp_level = (
            support
            if (
                signal_boundary == "box_top"
                and levels.get("has_box_edge_tp")
                and tp_mode == BOX_INTERVAL_TP_MODE_BOX_EDGE
            )
            else pd.NA
        )
        return {"tp_level": tp_level, "sl_level": float(signal_level)}
    return None


def _box_interval_breakout_retest_position_levels(
    side: str,
    levels: dict[str, Any],
    tp_mode: str,
    *,
    signal_level: float,
) -> dict[str, Any] | None:
    resistance = _finite_float(levels.get("resistance"))
    support = _finite_float(levels.get("support"))
    if resistance is None or support is None or resistance <= support:
        return None
    width = resistance - support
    tp_level: Any = pd.NA
    if tp_mode == BOX_INTERVAL_TP_MODE_BOX_EDGE:
        if side == "long":
            tp_level = resistance + width
        elif side == "short":
            tp_level = support - width
    if side not in {"long", "short"}:
        return None
    return {"tp_level": tp_level, "sl_level": float(signal_level)}


def _box_interval_false_break_outside_position_levels(
    side: str,
    levels: dict[str, Any],
    tp_mode: str,
    *,
    signal_level: float,
) -> dict[str, Any] | None:
    if side not in {"long", "short"}:
        return None
    resistance = _finite_float(levels.get("resistance"))
    support = _finite_float(levels.get("support"))
    tp_level: Any = pd.NA
    if (
        levels.get("render_mode") == "support_resistance"
        and resistance is not None
        and support is not None
        and resistance > support
        and tp_mode == BOX_INTERVAL_TP_MODE_BOX_EDGE
    ):
        width = resistance - support
        if side == "long":
            tp_level = resistance + width
        else:
            tp_level = support - width
    return {"tp_level": tp_level, "sl_level": float(signal_level)}


def _box_interval_session_open_outside_retest_position_levels(
    side: str,
    levels: dict[str, Any],
    tp_mode: str,
    *,
    signal_level: float,
) -> dict[str, Any] | None:
    if side not in {"long", "short"}:
        return None
    if levels.get("render_mode") == "support_resistance":
        return _box_interval_breakout_retest_position_levels(
            side,
            levels,
            tp_mode,
            signal_level=signal_level,
        )
    return {"tp_level": pd.NA, "sl_level": float(signal_level)}


def _box_interval_boundaries(levels: dict[str, Any]) -> list[dict[str, Any]]:
    if levels.get("render_mode") == "support_resistance":
        return [
            {"signal_boundary": "box_top", "signal_level": float(levels["resistance"])},
            {"signal_boundary": "box_bottom", "signal_level": float(levels["support"])},
        ]
    level = levels.get("resistance")
    if level is None:
        level = levels.get("support")
    if level is None:
        return []
    return [{"signal_boundary": "reference", "signal_level": float(level)}]


def _new_box_interval_false_break_state() -> dict[str, dict[str, dict[str, Any]]]:
    return {"armed": {}}


def _new_box_interval_breakout_retest_state() -> dict[str, dict[str, Any]]:
    return {}


def _new_box_interval_session_open_outside_retest_state() -> dict[str, Any]:
    return {
        "initialized": False,
        "target": None,
        "armed": None,
    }


def _box_interval_session_open_outside_retest_target(
    open_price: float,
    levels: dict[str, Any],
) -> dict[str, Any] | None:
    mode = str(levels.get("render_mode", ""))
    resistance = _finite_float(levels.get("resistance"))
    support = _finite_float(levels.get("support"))
    if mode == "support_resistance":
        if resistance is not None and open_price > resistance:
            return {
                "side": "long",
                "signal_boundary": "box_top",
                "signal_level": float(resistance),
            }
        if support is not None and open_price < support:
            return {
                "side": "short",
                "signal_boundary": "box_bottom",
                "signal_level": float(support),
            }
        return None
    if mode == "resistance_reference" and resistance is not None and open_price > resistance:
        return {
            "side": "long",
            "signal_boundary": "reference",
            "signal_level": float(resistance),
        }
    if mode == "support_reference" and support is not None and open_price < support:
        return {
            "side": "short",
            "signal_boundary": "reference",
            "signal_level": float(support),
        }
    return None


def _box_interval_session_open_outside_retest_candidate(
    bar: pd.Series,
    *,
    levels: dict[str, Any],
    state: dict[str, Any],
    bar_index: int,
) -> dict[str, Any] | None:
    open_price = _finite_float(bar.get("Open"))
    high = _finite_float(bar.get("High"))
    low = _finite_float(bar.get("Low"))
    close = _finite_float(bar.get("Close"))
    if open_price is None or high is None or low is None or close is None:
        return None

    if not bool(state.get("initialized")):
        state["initialized"] = True
        target = _box_interval_session_open_outside_retest_target(float(open_price), levels)
        state["target"] = target
        if target is None:
            return None
        state["armed"] = {
            "armed_index": int(bar_index),
            "armed_date": pd.Timestamp(bar["Date"]),
            "allow_same_bar": True,
        }

    target = state.get("target")
    if not isinstance(target, dict):
        return None
    side = str(target["side"])
    level = float(target["signal_level"])
    armed = state.get("armed")
    if isinstance(armed, dict):
        can_fill = int(bar_index) > int(armed["armed_index"]) or bool(armed.get("allow_same_bar"))
        if can_fill:
            hit_retest = low <= level and close >= level if side == "long" else high >= level and close <= level
            if hit_retest:
                state["armed"] = None
                return {
                    **target,
                    "signal_pattern": "outside_open_retest",
                    "armed_index": int(armed["armed_index"]),
                    "armed_date": armed["armed_date"],
                }
            failed = close < level if side == "long" else close > level
            if failed:
                state["armed"] = None
        return None

    is_outside = close > level if side == "long" else close < level
    if is_outside:
        state["armed"] = {
            "armed_index": int(bar_index),
            "armed_date": pd.Timestamp(bar["Date"]),
            "allow_same_bar": False,
        }
    return None


def _box_interval_breakout_retest_candidate(
    bar: pd.Series,
    previous: pd.Series | None,
    *,
    levels: dict[str, Any],
    state: dict[str, dict[str, Any]],
    bar_index: int,
) -> dict[str, Any] | None:
    if levels.get("render_mode") != "support_resistance":
        return None
    resistance = _finite_float(levels.get("resistance"))
    support = _finite_float(levels.get("support"))
    close = _finite_float(bar.get("Close"))
    high = _finite_float(bar.get("High"))
    low = _finite_float(bar.get("Low"))
    if resistance is None or support is None or close is None or high is None or low is None:
        return None

    top_breakout = state.get("top_breakout")
    if top_breakout is not None:
        if int(bar_index) > int(top_breakout["armed_index"]) and low <= resistance and close >= resistance:
            state.pop("top_breakout", None)
            return {
                "side": "long",
                "signal_boundary": "box_top",
                "signal_pattern": "breakout_retest",
                "signal_level": float(resistance),
                "armed_index": int(top_breakout["armed_index"]),
                "armed_date": top_breakout["armed_date"],
            }
        if close < resistance:
            state.pop("top_breakout", None)

    bottom_breakdown = state.get("bottom_breakdown")
    if bottom_breakdown is not None:
        if int(bar_index) > int(bottom_breakdown["armed_index"]) and high >= support and close <= support:
            state.pop("bottom_breakdown", None)
            return {
                "side": "short",
                "signal_boundary": "box_bottom",
                "signal_pattern": "breakdown_retest",
                "signal_level": float(support),
                "armed_index": int(bottom_breakdown["armed_index"]),
                "armed_date": bottom_breakdown["armed_date"],
            }
        if close > support:
            state.pop("bottom_breakdown", None)

    if previous is None:
        return None
    previous_close = _finite_float(previous.get("Close"))
    if previous_close is None:
        return None
    armed_value = {
        "armed_index": int(bar_index),
        "armed_date": pd.Timestamp(bar["Date"]),
    }
    if previous_close < resistance and close > resistance:
        state["top_breakout"] = armed_value
    if previous_close > support and close < support:
        state["bottom_breakdown"] = armed_value
    return None


def _box_interval_false_break_candidates(
    bar: pd.Series,
    previous: pd.Series | None,
    *,
    levels: dict[str, Any],
    state: dict[str, dict[str, dict[str, Any]]],
    bar_index: int,
) -> list[dict[str, Any]]:
    close_number = _finite_float(bar.get("Close"))
    if close_number is None:
        return []
    close = float(close_number)
    previous_close = None
    if previous is not None:
        previous_close_number = _finite_float(previous.get("Close"))
        if previous_close_number is not None:
            previous_close = float(previous_close_number)

    armed = state.setdefault("armed", {})
    candidates: list[dict[str, Any]] = []
    boundaries = _box_interval_boundaries(levels)
    for boundary in boundaries:
        boundary_name = str(boundary["signal_boundary"])
        level = float(boundary["signal_level"])
        boundary_state = armed.setdefault(boundary_name, {})
        breakout = boundary_state.get("false_breakout")
        breakdown = boundary_state.get("false_breakdown")
        if breakout is not None and close < level:
            candidates.append(
                {
                    "side": "short",
                    "signal_boundary": boundary_name,
                    "signal_pattern": "false_breakout",
                    "signal_level": level,
                    "armed_index": int(breakout["armed_index"]),
                    "armed_date": breakout["armed_date"],
                }
            )
            boundary_state.pop("false_breakout", None)
        if breakdown is not None and close > level:
            candidates.append(
                {
                    "side": "long",
                    "signal_boundary": boundary_name,
                    "signal_pattern": "false_breakdown",
                    "signal_level": level,
                    "armed_index": int(breakdown["armed_index"]),
                    "armed_date": breakdown["armed_date"],
                }
            )
            boundary_state.pop("false_breakdown", None)

        if previous_close is None:
            continue
        armed_value = {"armed_index": int(bar_index), "armed_date": pd.Timestamp(bar["Date"])}
        if previous_close < level and close > level:
            boundary_state["false_breakout"] = armed_value
        elif previous_close > level and close < level:
            boundary_state["false_breakdown"] = armed_value
    return candidates


def _filter_box_interval_false_break_candidates(
    candidates: list[dict[str, Any]],
    *,
    levels: dict[str, Any],
    strategy: str,
) -> list[dict[str, Any]]:
    if strategy not in {
        BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
        BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
    }:
        return candidates

    render_mode = str(levels.get("render_mode", ""))
    allowed: set[tuple[str, str]]
    if strategy == BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE:
        if render_mode == "support_resistance":
            allowed = {
                ("box_top", "false_breakout"),
                ("box_bottom", "false_breakdown"),
            }
        elif render_mode == "resistance_reference":
            allowed = {("reference", "false_breakout")}
        else:
            allowed = {("reference", "false_breakdown")}
    else:
        if render_mode == "support_resistance":
            allowed = {
                ("box_top", "false_breakdown"),
                ("box_bottom", "false_breakout"),
            }
        elif render_mode == "resistance_reference":
            allowed = {("reference", "false_breakdown")}
        else:
            allowed = {("reference", "false_breakout")}
    return [
        candidate
        for candidate in candidates
        if (
            str(candidate.get("signal_boundary", "")),
            str(candidate.get("signal_pattern", "")),
        )
        in allowed
    ]


def _select_box_interval_false_break_candidate(
    candidates: list[dict[str, Any]],
    close: float,
) -> dict[str, Any] | None:
    if not candidates:
        return None
    latest_index = max(int(candidate["armed_index"]) for candidate in candidates)
    latest = [candidate for candidate in candidates if int(candidate["armed_index"]) == latest_index]
    sides = {str(candidate["side"]) for candidate in latest}
    if len(sides) != 1:
        return None
    return min(
        latest,
        key=lambda candidate: (
            abs(float(candidate["signal_level"]) - float(close)),
            str(candidate["signal_boundary"]),
        ),
    )


def _box_interval_outside_entry_candidate(
    bar: pd.Series,
    previous: pd.Series | None,
    *,
    levels: dict[str, Any],
) -> dict[str, Any] | None:
    if previous is None:
        return None
    close_number = _finite_float(bar.get("Close"))
    previous_close_number = _finite_float(previous.get("Close"))
    if close_number is None or previous_close_number is None:
        return None
    close = float(close_number)
    previous_close = float(previous_close_number)
    resistance = levels.get("resistance")
    support = levels.get("support")
    if resistance is not None and support is not None:
        inside = float(support) < close < float(resistance)
        if previous_close > float(resistance) and inside:
            return {
                "side": "short",
                "signal_boundary": "box_top",
                "signal_pattern": "outside_return",
                "signal_level": float(resistance),
            }
        if previous_close < float(support) and inside:
            return {
                "side": "long",
                "signal_boundary": "box_bottom",
                "signal_pattern": "outside_return",
                "signal_level": float(support),
            }
    elif resistance is not None and previous_close > float(resistance) and close < float(resistance):
        return {
            "side": "short",
            "signal_boundary": "reference",
            "signal_pattern": "outside_return",
            "signal_level": float(resistance),
        }
    elif support is not None and previous_close < float(support) and close > float(support):
        return {
            "side": "long",
            "signal_boundary": "reference",
            "signal_pattern": "outside_return",
            "signal_level": float(support),
        }
    return None


def _close_box_interval_position_if_hit(
    position: dict[str, Any],
    bar: pd.Series,
    priority: str,
) -> dict[str, Any] | None:
    side = str(position["side"])
    high = float(bar["High"])
    low = float(bar["Low"])
    close = float(bar["Close"])
    tp = _finite_float(position.get("tp_level"))
    sl = _finite_float(position.get("sl_level"))
    if sl is None:
        return None
    hit_tp = False if tp is None else (high >= tp if side == "long" else low <= tp)
    hit_sl = close < sl if side == "long" else close > sl
    if hit_tp and hit_sl:
        if priority == "tp_first":
            return _close_box_interval_position(position, bar["Date"], tp, "TP_LEVEL")
        return _close_box_interval_position(position, bar["Date"], close, "SL_LEVEL")
    if hit_tp:
        return _close_box_interval_position(position, bar["Date"], tp, "TP_LEVEL")
    if hit_sl:
        return _close_box_interval_position(position, bar["Date"], close, "SL_LEVEL")
    return None


def _close_box_interval_position(
    position: dict[str, Any],
    exit_date: Any,
    exit_price: float,
    exit_reason: str,
) -> dict[str, Any]:
    entry_price = float(position["entry_price"])
    exit_price = float(exit_price)
    pnl = exit_price - entry_price if position["side"] == "long" else entry_price - exit_price
    row = {key: value for key, value in position.items() if key != "entry_bar_index"}
    row.update(
        {
            "exit_date": pd.Timestamp(exit_date),
            "exit_price": exit_price,
            "exit_reason": exit_reason,
            "pnl": pnl,
            "pnl_pct": (pnl / entry_price * 100.0) if entry_price else pd.NA,
        }
    )
    return row


def _box_interval_backtest_summary(trades: pd.DataFrame, enabled_strategies: tuple[str, ...]) -> pd.DataFrame:
    rows: list[dict[str, Any]] = []
    for strategy in enabled_strategies:
        frame = trades[trades["strategy"] == strategy] if not trades.empty else trades
        count = int(len(frame))
        pnl = pd.to_numeric(frame.get("pnl", pd.Series(dtype=float)), errors="coerce")
        wins = int((pnl > 0).sum())
        rows.append(
            {
                "strategy": strategy,
                "trade_count": count,
                "wins": wins,
                "losses": int((pnl < 0).sum()),
                "win_rate_pct": (wins / count * 100.0) if count else 0.0,
                "total_pnl": float(pnl.sum()) if count else 0.0,
                "average_pnl": float(pnl.mean()) if count else 0.0,
            }
        )
    return pd.DataFrame(rows, columns=["strategy", "trade_count", "wins", "losses", "win_rate_pct", "total_pnl", "average_pnl"])


def _prepare_box_interval_h1(
    h1: pd.DataFrame,
    *,
    display_timezone: str,
    market_tz,
) -> pd.DataFrame:
    if h1 is None or h1.empty:
        return pd.DataFrame()
    missing = {"Date", "Open", "High", "Low", "Close"} - set(h1.columns)
    if missing:
        raise ValueError(f"H1K data missing required columns: {sorted(missing)}")
    out = h1.copy()
    local_dt = _parse_local_datetime_series(out["Date"], display_timezone)
    out["_display_dt_aware"] = local_dt
    for col in ("Open", "High", "Low", "Close", "Volume"):
        if col not in out.columns:
            out[col] = 0
        out[col] = pd.to_numeric(out[col], errors="coerce")
    out = out.dropna(subset=["_display_dt_aware", "Open", "High", "Low", "Close"]).copy()
    out = out[(out["Open"] != 0) & (out["High"] != 0) & (out["Low"] != 0) & (out["Close"] != 0)]
    if out.empty:
        return pd.DataFrame()
    market_dt = out["_display_dt_aware"].dt.tz_convert(market_tz)
    out["Date"] = out["_display_dt_aware"].dt.tz_localize(None)
    out["_market_date"] = market_dt.dt.date
    out["market_date"] = pd.to_datetime(out["_market_date"])
    out = out.sort_values("Date").drop_duplicates("Date", keep="last").reset_index(drop=True)
    return out


def _coerce_market_date_filter(value: Any) -> date | None:
    if value is None or str(value).strip() == "":
        return None
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return None
    return pd.Timestamp(ts).date()


def _box_interval_display_bounds(
    market_date: date,
    *,
    market_tz,
    display_tz,
    market_start: time,
    market_end: time,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    start_dt = datetime.combine(market_date, market_start, tzinfo=market_tz)
    end_dt = datetime.combine(market_date, market_end, tzinfo=market_tz)
    if market_end <= market_start:
        end_dt = end_dt + timedelta(days=1)
    display_start = pd.Timestamp(start_dt.astimezone(display_tz)).tz_localize(None)
    display_end = pd.Timestamp(end_dt.astimezone(display_tz)).tz_localize(None)
    return display_start, display_end


def _floor_timestamp_to_h1(value: Any) -> pd.Timestamp:
    return pd.Timestamp(value).floor("h")


def _box_interval_market_display_bounds(
    market_date: date,
    *,
    market_tz,
    display_tz,
    market_start: time,
    market_end: time,
    h1_alignment: str = BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
) -> tuple[pd.Timestamp, pd.Timestamp]:
    normalize_box_interval_h1_alignment(h1_alignment)
    raw_start, raw_end = _box_interval_display_bounds(
        market_date,
        market_tz=market_tz,
        display_tz=display_tz,
        market_start=market_start,
        market_end=market_end,
    )
    display_start = _floor_timestamp_to_h1(raw_start)
    display_end = _floor_timestamp_to_h1(pd.Timestamp(raw_end) - pd.Timedelta(nanoseconds=1))
    if display_end <= display_start:
        raise ValueError("market session is too short for H1 containing-bar alignment.")
    return display_start, display_end


def _infer_box_interval_bar_cadence(dates: pd.Series) -> pd.Timedelta:
    parsed = pd.to_datetime(dates, errors="coerce").dropna().sort_values()
    if len(parsed) < 2:
        return pd.Timedelta(hours=1)
    diffs = parsed.diff().dropna()
    diffs = diffs[diffs > pd.Timedelta(0)]
    if diffs.empty:
        return pd.Timedelta(hours=1)
    cadence = diffs.median()
    if pd.isna(cadence) or cadence <= pd.Timedelta(0):
        return pd.Timedelta(hours=1)
    return max(pd.Timedelta(minutes=1), min(cadence, pd.Timedelta(days=1)))


def _box_interval_session_complete(
    bars: pd.DataFrame,
    display_start: pd.Timestamp,
    display_end: pd.Timestamp,
    cadence: pd.Timedelta,
) -> bool:
    if bars.empty:
        return False
    dates = pd.to_datetime(bars["Date"], errors="coerce").dropna().sort_values().reset_index(drop=True)
    if dates.empty:
        return False
    first_gap = pd.Timestamp(dates.iloc[0]) - pd.Timestamp(display_start)
    tail_gap = pd.Timestamp(display_end) - pd.Timestamp(dates.iloc[-1])
    if first_gap < pd.Timedelta(0) or first_gap >= cadence:
        return False
    # Both configured endpoints represent H1 opening times. The closing
    # endpoint is complete only when its own candle is present.
    if tail_gap != pd.Timedelta(0):
        return False
    if len(dates) > 1:
        max_gap = dates.diff().dropna().max()
        if pd.notna(max_gap) and max_gap > cadence * 1.5:
            return False
    return True


def _rolling_box_interval_volume_rank(volumes: pd.Series, *, window: Any) -> pd.Series:
    try:
        window_size = max(1, int(window))
    except (TypeError, ValueError):
        window_size = 20
    numeric = pd.to_numeric(volumes, errors="coerce")
    ranks: list[Any] = []
    for index, value in enumerate(numeric):
        if pd.isna(value):
            ranks.append(pd.NA)
            continue
        start = max(0, index - window_size + 1)
        sample = numeric.iloc[start : index + 1].dropna()
        if sample.empty:
            ranks.append(pd.NA)
        else:
            ranks.append(float((sample <= float(value)).sum()) / float(len(sample)) * 100.0)
    return pd.Series(ranks, index=volumes.index)


H1_COMPLETE_COLUMN_NAMES = (
    "Complete",
    "IsComplete",
    "is_complete",
    "IsCompleted",
    "Completed",
    "completed",
)


def _truthy_h1_complete(value: Any) -> bool:
    if isinstance(value, (bool, np.bool_)):
        return bool(value)
    if isinstance(value, (int, float, np.integer, np.floating)):
        try:
            return bool(np.isfinite(value) and float(value) != 0.0)
        except (TypeError, ValueError):
            return False
    if value is None:
        return False
    try:
        if pd.isna(value):
            return False
    except (TypeError, ValueError):
        pass
    return str(value).strip().lower() in {"1", "true", "yes", "y", "complete", "completed"}


def _h1_complete_column(df: pd.DataFrame) -> str | None:
    by_lower = {str(column).strip().lower(): str(column) for column in df.columns}
    for candidate in H1_COMPLETE_COLUMN_NAMES:
        found = by_lower.get(candidate.lower())
        if found is not None:
            return found
    return None


def completed_h1_bars_as_of(df: pd.DataFrame, *, as_of: Any) -> pd.DataFrame:
    """Return only H1 bars knowable at *as_of*, honoring an explicit completion flag.

    The Date column is the H1 opening timestamp, therefore a bar cannot be used
    before Date + one hour even when a later CSV snapshot marks it complete.
    """
    if df.empty:
        return df.copy()
    out = _prepare_execution_h1(df)
    cutoff = _coerce_naive_timestamp(as_of)
    if pd.isna(cutoff):
        return out.iloc[0:0].copy()
    bar_start = pd.to_datetime(out["Date"], errors="coerce")
    bar_end = bar_start + pd.Timedelta(hours=1)
    complete = bar_end <= pd.Timestamp(cutoff)
    if {"session_start", "session_end"}.issubset(out.columns):
        session_start = pd.to_datetime(out["session_start"], errors="coerce")
        session_end = pd.to_datetime(out["session_end"], errors="coerce")
        has_session_bounds = session_start.notna() & session_end.notna()
        fully_inside = (bar_start >= session_start) & (bar_end <= session_end)
        complete &= (~has_session_bounds) | fully_inside
    complete_column = _h1_complete_column(out)
    if complete_column is not None:
        explicit = out[complete_column]
        has_explicit = explicit.notna()
        explicit_complete = explicit.map(_truthy_h1_complete)
        # Missing flags fall back to time; an explicit false is authoritative.
        complete &= (~has_explicit) | explicit_complete
    return out.loc[complete.fillna(False)].reset_index(drop=True)


def _resolved_analysis_as_of(*, end_date: Any = None, as_of: Any = None) -> pd.Timestamp:
    now = pd.Timestamp.now().tz_localize(None)
    requested = _coerce_naive_timestamp(as_of) if as_of is not None else now
    if pd.isna(requested):
        requested = now
    end_bound = _date_bound(end_date, end_of_day=True)
    if end_bound is not None:
        requested = min(pd.Timestamp(requested), pd.Timestamp(end_bound))
    return pd.Timestamp(requested)


def _trade_date_bounds(start_date: Any, end_date: Any) -> tuple[pd.Timestamp | None, pd.Timestamp | None]:
    start = _coerce_naive_timestamp(start_date)
    end = _coerce_naive_timestamp(end_date)
    return (
        pd.Timestamp(start).normalize() if pd.notna(start) else None,
        pd.Timestamp(end).normalize() if pd.notna(end) else None,
    )


def _filter_by_trade_session_date(
    df: pd.DataFrame,
    *,
    start_date: Any,
    end_date: Any,
) -> pd.DataFrame:
    if df.empty:
        return df.copy()
    if "trade_session_date" not in df.columns:
        return df.iloc[0:0].copy()
    start_trade_date, end_trade_date = _trade_date_bounds(start_date, end_date)
    dates = pd.to_datetime(df["trade_session_date"], errors="coerce").dt.normalize()
    mask = dates.notna()
    if start_trade_date is not None:
        mask &= dates >= start_trade_date
    if end_trade_date is not None:
        mask &= dates <= end_trade_date
    return df.loc[mask].reset_index(drop=True)


def _completed_session(
    bars: pd.DataFrame,
    *,
    session_end: Any,
    as_of: Any,
) -> bool:
    if bars.empty:
        return False
    end = _coerce_naive_timestamp(session_end)
    cutoff = _coerce_naive_timestamp(as_of)
    if pd.isna(end) or pd.isna(cutoff) or pd.Timestamp(cutoff) < pd.Timestamp(end):
        return False
    last_bar = pd.to_datetime(bars["Date"], errors="coerce").max()
    if pd.isna(last_bar):
        return False
    last_bar_end = pd.Timestamp(last_bar) + pd.Timedelta(hours=1)
    gap = pd.Timestamp(end) - last_bar_end
    return bool(
        last_bar_end <= pd.Timestamp(end)
        and pd.Timedelta(0) <= gap < pd.Timedelta(hours=1)
    )


def attach_session_columns(df: pd.DataFrame, *, start_min: int, end_min: int) -> pd.DataFrame:
    out = df.copy()
    minutes = out["Date"].dt.hour * 60 + out["Date"].dt.minute
    same_day = start_min < end_min
    if same_day:
        in_session = (minutes >= start_min) & (minutes < end_min)
        session_date = out["Date"].dt.normalize()
    else:
        in_session = (minutes >= start_min) | (minutes < end_min)
        session_date = out["Date"].dt.normalize()
        session_date = session_date.where(minutes >= start_min, session_date - pd.Timedelta(days=1))
    out["in_day_session"] = in_session.astype(bool)
    out["session_date"] = session_date
    return out


def _inclusive_window_mask_and_session_date(
    dates: pd.Series,
    *,
    start_min: int,
    end_min: int,
) -> tuple[pd.Series, pd.Series]:
    minutes = dates.dt.hour * 60 + dates.dt.minute
    normalized = dates.dt.normalize()
    same_day = start_min < end_min
    if same_day:
        in_window = (minutes >= start_min) & (minutes <= end_min)
        session_date = normalized
    else:
        in_window = (minutes >= start_min) | (minutes <= end_min)
        session_date = normalized.where(minutes >= start_min, normalized - pd.Timedelta(days=1))
    session_date = session_date.where(in_window, pd.NaT)
    return in_window.fillna(False).astype(bool), session_date


def attach_day_trade_session_columns(
    df: pd.DataFrame,
    *,
    box_start_min: int,
    box_end_min: int,
    trade_start_min: int,
    trade_end_min: int,
) -> pd.DataFrame:
    out = df.copy()
    local_dates = pd.to_datetime(out["Date"], errors="coerce")
    box_mask, box_session_date = _inclusive_window_mask_and_session_date(
        local_dates,
        start_min=box_start_min,
        end_min=box_end_min,
    )
    trade_mask, trade_session_date = _inclusive_window_mask_and_session_date(
        local_dates,
        start_min=trade_start_min,
        end_min=trade_end_min,
    )
    out["in_box_session"] = box_mask
    out["box_session_date"] = box_session_date
    out["in_trade_session"] = trade_mask
    out["trade_session_date"] = trade_session_date
    out["in_day_session"] = trade_mask
    out["session_date"] = trade_session_date
    return out


def validate_day_night_session_windows(
    *,
    day_start_min: int,
    day_end_min: int,
    night_start_min: int,
    night_end_min: int,
) -> None:
    """Validate two half-open clock windows without assuming a market/product."""
    values = (day_start_min, day_end_min, night_start_min, night_end_min)
    if any(value < 0 or value >= 24 * 60 for value in values):
        raise ValueError("session minutes must be between 00:00 and 23:59.")
    if day_start_min == day_end_min:
        raise ValueError("day_session_start and day_session_end cannot be the same time.")
    if night_start_min == night_end_min:
        raise ValueError("night_session_start and night_session_end cannot be the same time.")

    minutes = np.arange(24 * 60)

    def clock_mask(start: int, end: int) -> np.ndarray:
        if start < end:
            return (minutes >= start) & (minutes < end)
        return (minutes >= start) | (minutes < end)

    if bool(np.any(clock_mask(day_start_min, day_end_min) & clock_mask(night_start_min, night_end_min))):
        raise ValueError("day and night sessions cannot overlap.")


def _half_open_window_metadata(
    dates: pd.Series,
    *,
    start_min: int,
    end_min: int,
) -> tuple[pd.Series, pd.Series, pd.Series, pd.Series]:
    minutes = dates.dt.hour * 60 + dates.dt.minute
    normalized = dates.dt.normalize()
    if start_min < end_min:
        mask = (minutes >= start_min) & (minutes < end_min)
        trade_date = normalized
        session_start = normalized + pd.to_timedelta(start_min, unit="m")
        session_end = normalized + pd.to_timedelta(end_min, unit="m")
    else:
        mask = (minutes >= start_min) | (minutes < end_min)
        # A cross-midnight session is named for the calendar day on which it ends.
        trade_date = normalized.where(minutes < end_min, normalized + pd.Timedelta(days=1))
        session_start = trade_date - pd.Timedelta(days=1) + pd.to_timedelta(start_min, unit="m")
        session_end = trade_date + pd.to_timedelta(end_min, unit="m")
    mask = mask.fillna(False).astype(bool)
    return (
        mask,
        trade_date.where(mask, pd.NaT),
        session_start.where(mask, pd.NaT),
        session_end.where(mask, pd.NaT),
    )


def attach_day_night_session_columns(
    df: pd.DataFrame,
    *,
    day_start_min: int = TW_FUTURES_DAY_START_MIN,
    day_end_min: int = TW_FUTURES_DAY_END_MIN,
    night_start_min: int = TW_FUTURES_NIGHT_START_MIN,
    night_end_min: int = TW_FUTURES_NIGHT_END_MIN,
) -> pd.DataFrame:
    """Attach non-overlapping day/night sessions and a composite session id.

    Windows are half-open.  A night session which crosses midnight is assigned to
    the next trade date, e.g. 7/14 15:00--7/15 05:00 is trade date 7/15.
    Existing Box columns are deliberately left untouched.
    """
    validate_day_night_session_windows(
        day_start_min=day_start_min,
        day_end_min=day_end_min,
        night_start_min=night_start_min,
        night_end_min=night_end_min,
    )
    out = df.copy()
    dates = pd.to_datetime(out["Date"], errors="coerce")
    day_mask, day_date, day_start, day_end = _half_open_window_metadata(
        dates, start_min=day_start_min, end_min=day_end_min
    )
    night_mask, night_date, night_start, night_end = _half_open_window_metadata(
        dates, start_min=night_start_min, end_min=night_end_min
    )
    in_session = day_mask | night_mask

    out["session_type"] = pd.Series(pd.NA, index=out.index, dtype="object")
    out.loc[day_mask, "session_type"] = "day"
    out.loc[night_mask, "session_type"] = "night"
    out["trade_session_date"] = day_date.combine_first(night_date)
    out["session_date"] = out["trade_session_date"]
    out["session_start"] = day_start.combine_first(night_start)
    out["session_end"] = day_end.combine_first(night_end)
    out["in_trade_session"] = in_session.astype(bool)
    out["in_day_session"] = in_session.astype(bool)
    out["session_id"] = pd.Series(pd.NA, index=out.index, dtype="object")
    valid = in_session & out["trade_session_date"].notna()
    out.loc[valid, "session_id"] = (
        out.loc[valid, "trade_session_date"].dt.strftime("%Y-%m-%d")
        + "|"
        + out.loc[valid, "session_type"].astype(str)
    )
    return out


def attach_market_session_columns(
    df: pd.DataFrame,
    *,
    display_timezone: str,
    market_timezone: str,
    start_min: int,
    end_min: int,
) -> pd.DataFrame:
    out = df.copy()
    display_dt = _parse_local_datetime_series(out["Date"], display_timezone)
    market_tz = _get_timezone(market_timezone, "market_session_timezone")
    market_dt = display_dt.dt.tz_convert(market_tz)
    market_naive = market_dt.dt.tz_localize(None)
    minutes = market_dt.dt.hour * 60 + market_dt.dt.minute
    same_day = start_min < end_min
    if same_day:
        in_session = (minutes >= start_min) & (minutes < end_min)
        session_date = market_naive.dt.normalize()
    else:
        in_session = (minutes >= start_min) | (minutes < end_min)
        session_date = market_naive.dt.normalize()
        session_date = session_date.where(minutes >= start_min, session_date - pd.Timedelta(days=1))
    out["in_day_session"] = in_session.fillna(False).astype(bool)
    out["session_date"] = session_date
    return out


def attach_tw_futures_session_columns(df: pd.DataFrame) -> pd.DataFrame:
    out = df.copy()
    local_dt = _parse_local_datetime_series(out["Date"], TAIPEI_TIMEZONE)
    local_naive = local_dt.dt.tz_localize(None)
    minutes = local_dt.dt.hour * 60 + local_dt.dt.minute
    day_mask = (minutes >= TW_FUTURES_DAY_START_MIN) & (minutes < TW_FUTURES_DAY_END_MIN)
    night_mask = minutes >= TW_FUTURES_NIGHT_START_MIN
    early_mask = minutes < TW_FUTURES_NIGHT_END_MIN
    in_session = day_mask | night_mask | early_mask

    normalized = local_naive.dt.normalize()
    session_date = pd.Series(pd.NaT, index=out.index, dtype="datetime64[ns]")
    session_date.loc[day_mask | night_mask] = normalized.loc[day_mask | night_mask]
    session_date.loc[early_mask] = normalized.loc[early_mask] - pd.Timedelta(days=1)
    out["in_day_session"] = in_session.fillna(False).astype(bool)
    out["session_date"] = session_date
    return out


def _stop_requested(stop_requested: Callable[[], bool] | None) -> bool:
    return bool(stop_requested is not None and stop_requested())


def _shutdown_process_executor(executor: ProcessPoolExecutor) -> None:
    try:
        executor.shutdown(wait=True, cancel_futures=True)
    except TypeError:  # pragma: no cover - for older Python versions.
        executor.shutdown(wait=True)


def _run_indexed_process_tasks(
    task_func: Callable[[Any], tuple[int, Any]],
    tasks: list[Any],
    *,
    workers: int,
    stop_requested: Callable[[], bool] | None = None,
) -> list[Any]:
    def ordered_contiguous_results(results_by_index: dict[int, Any]) -> list[Any]:
        ordered: list[Any] = []
        for index in sorted(results_by_index):
            if index != len(ordered):
                break
            ordered.append(results_by_index[index])
        return ordered

    if not tasks:
        return []
    worker_count = min(max(int(workers), 1), len(tasks))
    if worker_count <= 1:
        serial_results: dict[int, Any] = {}
        for task in tasks:
            if _stop_requested(stop_requested):
                break
            result_index, result = task_func(task)
            serial_results[int(result_index)] = result
        return ordered_contiguous_results(serial_results)

    results_by_index: dict[int, Any] = {}
    next_task_index = 0
    future_to_index: dict[Any, int] = {}
    executor = ProcessPoolExecutor(max_workers=worker_count)

    def submit_next_task() -> bool:
        nonlocal next_task_index
        if next_task_index >= len(tasks) or _stop_requested(stop_requested):
            return False
        task = tasks[next_task_index]
        next_task_index += 1
        task_index = int(task[0])
        future_to_index[executor.submit(task_func, task)] = task_index
        return True

    try:
        for _ in range(worker_count):
            if not submit_next_task():
                break

        while future_to_index:
            if _stop_requested(stop_requested):
                for pending in future_to_index:
                    pending.cancel()
                break

            done_futures, _pending = wait(
                future_to_index,
                timeout=0.1,
                return_when=FIRST_COMPLETED,
            )
            if not done_futures:
                continue

            for future in done_futures:
                future_to_index.pop(future)
                result_index, result = future.result()
                results_by_index[int(result_index)] = result

            while len(future_to_index) < worker_count:
                if not submit_next_task():
                    break
    finally:
        _shutdown_process_executor(executor)

    return ordered_contiguous_results(results_by_index)


def _range_source_for_session(session_date: Any, bars: pd.DataFrame) -> dict[str, Any]:
    detector = TurnDetector()
    turns = detector.detect_from_df(bars[["Date", "Open", "High", "Low", "Close"]], tf_name="h1")
    if turns.empty:
        resistance = pd.Series(dtype=float)
        support = pd.Series(dtype=float)
    else:
        turns["value"] = pd.to_numeric(turns["value"], errors="coerce")
        turns["type"] = turns["type"].astype(str).str.lower().str.strip()
        resistance = turns.loc[turns["type"].eq("resistance"), "value"].dropna()
        support = turns.loc[turns["type"].eq("support"), "value"].dropna()

    return {
        "session_date": pd.Timestamp(session_date),
        "source_start": pd.Timestamp(bars["Date"].iloc[0]),
        "source_end": pd.Timestamp(bars["Date"].iloc[-1]),
        "range_high": float(resistance.max()) if not resistance.empty else np.nan,
        "range_low": float(support.min()) if not support.empty else np.nan,
        "resistance_count": int(len(resistance)),
        "support_count": int(len(support)),
    }


def _build_range_source_task(task: tuple[int, Any, pd.DataFrame]) -> tuple[int, dict[str, Any]]:
    index, session_date, bars = task
    return index, _range_source_for_session(session_date, bars)


def _execution_dates(execution_h1: pd.DataFrame) -> pd.Series:
    if execution_h1.empty or "Date" not in execution_h1.columns:
        return pd.Series(dtype="datetime64[ns]")
    dates = execution_h1["Date"].apply(_coerce_naive_timestamp).dropna().sort_values(kind="mergesort")
    return pd.Series(dates.to_numpy(dtype="datetime64[ns]")).reset_index(drop=True)


def _assign_active_range_windows(ranges: pd.DataFrame, execution_h1: pd.DataFrame) -> pd.DataFrame:
    out = _ensure_columns(ranges, RANGE_COLUMNS)
    if out.empty:
        return out
    dates = _execution_dates(execution_h1)
    if dates.empty:
        return out

    out = out.copy()
    out["range_start"] = out["range_start"].apply(_coerce_naive_timestamp)
    out = out[out["range_start"].notna()].sort_values(["range_start", "trade_session_date"], kind="mergesort").reset_index(drop=True)
    if out.empty:
        return _ensure_columns(out, RANGE_COLUMNS)

    active_rows: list[dict[str, Any]] = []
    for index, row in out.iterrows():
        start = pd.Timestamp(row["range_start"])
        start_pos = int(dates.searchsorted(start, side="left"))
        if start_pos >= len(dates):
            continue

        next_start = pd.NaT
        if index + 1 < len(out):
            next_start = pd.Timestamp(out.loc[index + 1, "range_start"])
        if pd.notna(next_start):
            end_pos = int(dates.searchsorted(pd.Timestamp(next_start), side="left")) - 1
        else:
            end_pos = len(dates) - 1
        if end_pos < start_pos:
            continue

        item = row.to_dict()
        item["range_start"] = pd.Timestamp(dates.iloc[start_pos])
        item["range_end"] = pd.Timestamp(dates.iloc[end_pos])
        active_rows.append(item)

    return _ensure_columns(pd.DataFrame(active_rows), RANGE_COLUMNS)


def build_yesterday_va_ranges(
    h1_session: pd.DataFrame,
    *,
    execution_h1: pd.DataFrame | None = None,
    workers: Any = 1,
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    if h1_session.empty:
        return pd.DataFrame(columns=RANGE_COLUMNS)

    tasks: list[tuple[int, Any, pd.DataFrame]] = []
    for index, (session_date, group) in enumerate(h1_session.groupby("session_date", sort=True)):
        bars = group.sort_values("Date").reset_index(drop=True)
        tasks.append((index, session_date, bars))

    worker_count = min(resolve_worker_count(workers), max(len(tasks), 1))
    session_rows = _run_indexed_process_tasks(
        _build_range_source_task,
        tasks,
        workers=worker_count,
        stop_requested=stop_requested,
    )
    if not session_rows:
        return pd.DataFrame(columns=RANGE_COLUMNS)

    sessions = pd.DataFrame(session_rows).sort_values("session_date").reset_index(drop=True)
    span_source = h1_session if execution_h1 is None else execution_h1
    trade_session_dates = (
        span_source["session_date"]
        .dropna()
        .apply(lambda value: pd.Timestamp(value).normalize())
        .drop_duplicates()
        .sort_values(kind="mergesort")
        .reset_index(drop=True)
    )
    if trade_session_dates.empty:
        return pd.DataFrame(columns=RANGE_COLUMNS)

    rows: list[dict[str, Any]] = []
    session_dates = pd.to_datetime(sessions["session_date"], errors="coerce")
    for trade_session_date in trade_session_dates:
        eligible = sessions[session_dates < pd.Timestamp(trade_session_date)]
        if eligible.empty:
            continue
        prev = eligible.iloc[-1]
        high = pd.to_numeric(prev["range_high"], errors="coerce")
        low = pd.to_numeric(prev["range_low"], errors="coerce")
        if pd.isna(high) or pd.isna(low) or float(high) <= float(low):
            continue
        cur_bars = span_source[span_source["session_date"].eq(trade_session_date)].sort_values("Date")
        if cur_bars.empty:
            continue
        rows.append(
            {
                "trade_session_date": pd.Timestamp(trade_session_date),
                "range_session_date": pd.Timestamp(prev["session_date"]),
                "range_high": float(high),
                "range_low": float(low),
                "range_width": float(high - low),
                "range_start": pd.Timestamp(cur_bars["Date"].iloc[0]),
                "range_end": pd.Timestamp(cur_bars["Date"].iloc[-1]),
                "source_start": pd.Timestamp(prev["source_start"]),
                "source_end": pd.Timestamp(prev["source_end"]),
                "resistance_count": int(prev["resistance_count"]),
                "support_count": int(prev["support_count"]),
            }
        )
    return _assign_active_range_windows(pd.DataFrame(rows, columns=RANGE_COLUMNS), span_source)


def _box_completion_timestamp(session_date: Any, *, box_start_min: int, box_end_min: int) -> pd.Timestamp:
    start_date = pd.Timestamp(session_date).normalize()
    end_date = start_date + (pd.Timedelta(days=1) if box_end_min <= box_start_min else pd.Timedelta(0))
    # Box end is inclusive of the H1 which starts at that clock time.
    return end_date + pd.to_timedelta(box_end_min, unit="m") + pd.Timedelta(hours=1)


def build_locked_day_night_ranges(
    h1_session: pd.DataFrame,
    *,
    execution_h1: pd.DataFrame,
    box_start_min: int,
    box_end_min: int,
    workers: Any = 1,
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    """Choose the latest completed Box once at each day/night session open."""
    if h1_session.empty or execution_h1.empty:
        return pd.DataFrame(columns=RANGE_COLUMNS)
    required = {"session_date", "Date"}
    if not required.issubset(h1_session.columns):
        raise ValueError("Box H1 data requires session_date and Date columns.")
    if "session_id" not in execution_h1.columns:
        raise ValueError("day/night execution H1 data requires session_id.")

    tasks: list[tuple[int, Any, pd.DataFrame]] = []
    for index, (session_date, group) in enumerate(h1_session.groupby("session_date", sort=True)):
        bars = group.sort_values("Date", kind="mergesort").reset_index(drop=True)
        tasks.append((index, session_date, bars))
    worker_count = min(resolve_worker_count(workers), max(len(tasks), 1))
    source_rows = _run_indexed_process_tasks(
        _build_range_source_task,
        tasks,
        workers=worker_count,
        stop_requested=stop_requested,
    )
    if not source_rows:
        return pd.DataFrame(columns=RANGE_COLUMNS)

    sources = pd.DataFrame(source_rows).sort_values("session_date", kind="mergesort").reset_index(drop=True)
    sources["box_complete_at"] = sources["session_date"].map(
        lambda value: _box_completion_timestamp(
            value, box_start_min=box_start_min, box_end_min=box_end_min
        )
    )
    sources["box_id"] = sources["session_date"].map(
        lambda value: "BOX|" + pd.Timestamp(value).strftime("%Y-%m-%d")
    )
    sources["box_start_at"] = sources["session_date"].map(
        lambda value: pd.Timestamp(value).normalize() + pd.to_timedelta(box_start_min, unit="m")
    )
    sources["source_start_gap"] = pd.to_datetime(
        sources["source_start"], errors="coerce"
    ) - pd.to_datetime(sources["box_start_at"], errors="coerce")
    source_bar_complete_at = pd.to_datetime(sources["source_end"], errors="coerce") + pd.Timedelta(hours=1)
    sources["source_completion_gap"] = pd.to_datetime(
        sources["box_complete_at"], errors="coerce"
    ) - source_bar_complete_at

    rows: list[dict[str, Any]] = []
    sessions = execution_h1.dropna(subset=["session_id"]).groupby("session_id", sort=False)
    for session_id, group in sessions:
        if _stop_requested(stop_requested):
            break
        bars = group.sort_values("Date", kind="mergesort").reset_index(drop=True)
        if bars.empty:
            continue
        session_start = _coerce_naive_timestamp(bars.iloc[0].get("session_start", bars["Date"].iloc[0]))
        session_end = _coerce_naive_timestamp(bars.iloc[0].get("session_end", bars["Date"].iloc[-1]))
        if pd.isna(session_start):
            session_start = pd.Timestamp(bars["Date"].iloc[0])
        if pd.isna(session_end):
            session_end = pd.Timestamp(bars["Date"].iloc[-1])
        # source_end is an H1 opening timestamp; wait for that entire bar to finish.
        eligible = sources[
            (
                pd.to_datetime(sources["source_end"], errors="coerce")
                + pd.Timedelta(hours=1)
                <= pd.Timestamp(session_start)
            )
            & (pd.to_datetime(sources["box_complete_at"], errors="coerce") <= pd.Timestamp(session_start))
            & (sources["source_completion_gap"] >= pd.Timedelta(0))
            & (sources["source_completion_gap"] < pd.Timedelta(hours=1))
            & (sources["source_start_gap"] >= pd.Timedelta(0))
            & (sources["source_start_gap"] < pd.Timedelta(hours=1))
        ]
        if eligible.empty:
            continue
        source = eligible.sort_values(["box_complete_at", "source_end"], kind="mergesort").iloc[-1]
        high = pd.to_numeric(source.get("range_high"), errors="coerce")
        low = pd.to_numeric(source.get("range_low"), errors="coerce")
        if pd.isna(high) or pd.isna(low) or float(high) <= float(low):
            continue
        trade_date = _coerce_naive_timestamp(bars.iloc[0].get("trade_session_date", pd.NaT))
        rows.append(
            {
                "trade_session_date": trade_date.normalize() if pd.notna(trade_date) else pd.NaT,
                "range_session_date": pd.Timestamp(source["session_date"]),
                "range_high": float(high),
                "range_low": float(low),
                "range_width": float(high - low),
                "range_start": pd.Timestamp(bars["Date"].iloc[0]),
                "range_end": pd.Timestamp(bars["Date"].iloc[-1]),
                "source_start": pd.Timestamp(source["source_start"]),
                "source_end": pd.Timestamp(source["source_end"]),
                "resistance_count": int(source["resistance_count"]),
                "support_count": int(source["support_count"]),
                "session_id": str(session_id),
                "session_type": str(bars.iloc[0].get("session_type", "")),
                "session_start": pd.Timestamp(session_start),
                "session_end": pd.Timestamp(session_end),
                "box_id": str(source["box_id"]),
            }
        )
    return _ensure_columns(pd.DataFrame(rows), RANGE_COLUMNS).sort_values(
        "range_start", kind="mergesort"
    ).reset_index(drop=True)


def _empty_event_analysis() -> DayTradeEventAnalysisResult:
    return DayTradeEventAnalysisResult()


def _event_direction(event_type: str) -> str:
    return "long" if event_type in {"TOP_BREAK", "TOP_RETEST", "BOTTOM_FALSE_BREAK"} else "short"


def _event_token(event_type: str, occurrence_index: int) -> str:
    return f"{event_type}#{int(occurrence_index)}"


def _summary_metrics(frame: pd.DataFrame) -> dict[str, Any]:
    total = int(len(frame))
    evaluable = frame[frame["evaluation_status"].eq("COMPLETE")].copy()
    returns = pd.to_numeric(evaluable.get("return_pct"), errors="coerce").dropna()
    wins = returns[returns > 0]
    losses = returns[returns < 0]
    return {
        "total_samples": total,
        "evaluable_samples": int(len(returns)),
        "wins": int((returns > 0).sum()),
        "win_rate": float((returns > 0).mean() * 100.0) if len(returns) else np.nan,
        "average_return_pct": float(returns.mean()) if len(returns) else np.nan,
        "median_return_pct": float(returns.median()) if len(returns) else np.nan,
        "average_win_pct": float(wins.mean()) if len(wins) else np.nan,
        "average_loss_pct": float(losses.mean()) if len(losses) else np.nan,
        "average_mfe_points": float(pd.to_numeric(evaluable.get("mfe_points"), errors="coerce").mean())
        if not evaluable.empty
        else np.nan,
        "average_mae_points": float(pd.to_numeric(evaluable.get("mae_points"), errors="coerce").mean())
        if not evaluable.empty
        else np.nan,
    }


def _group_performance_summary(
    frame: pd.DataFrame,
    group_columns: list[str],
) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=[*group_columns, *SUMMARY_METRIC_COLUMNS])
    rows: list[dict[str, Any]] = []
    grouper: Any = group_columns[0] if len(group_columns) == 1 else group_columns
    for key, group in frame.groupby(grouper, dropna=False, sort=True):
        values = key if isinstance(key, tuple) else (key,)
        item = dict(zip(group_columns, values))
        item.update(_summary_metrics(group))
        rows.append(item)
    return pd.DataFrame(rows, columns=[*group_columns, *SUMMARY_METRIC_COLUMNS])


def _with_all_session_scope(frame: pd.DataFrame, group_columns: list[str]) -> pd.DataFrame:
    if frame.empty:
        return pd.DataFrame(columns=["session_scope", *group_columns, *SUMMARY_METRIC_COLUMNS])
    scoped = frame.copy()
    scoped["session_scope"] = scoped["session_type"].fillna("unknown")
    detailed = _group_performance_summary(scoped, ["session_scope", *group_columns])
    aggregate = scoped.copy()
    aggregate["session_scope"] = "all"
    aggregate = _group_performance_summary(aggregate, ["session_scope", *group_columns])
    return pd.concat([aggregate, detailed], ignore_index=True)


def _build_event_performance(
    events: pd.DataFrame,
    execution_h1: pd.DataFrame,
    *,
    as_of: pd.Timestamp,
) -> pd.DataFrame:
    if events.empty:
        return pd.DataFrame(columns=EVENT_PERFORMANCE_COLUMNS)
    bars = _prepare_execution_h1(execution_h1)
    rows: list[dict[str, Any]] = []
    for event in events.itertuples(index=False):
        session_bars = bars[bars.get("session_id", pd.Series(index=bars.index, dtype=object)).eq(event.session_id)]
        session_bars = session_bars.sort_values("Date", kind="mergesort")
        session_end = _coerce_naive_timestamp(event.session_end)
        session_complete = _completed_session(
            session_bars,
            session_end=session_end,
            as_of=as_of,
        )
        future = session_bars[session_bars["Date"] > pd.Timestamp(event.event_time)]
        evaluable = session_complete and not future.empty
        item: dict[str, Any] = {
            "event_id": event.event_id,
            "session_complete": session_complete,
            "evaluation_status": "COMPLETE" if evaluable else "PENDING",
            "evaluation_bars": int(len(future)),
            "exit_time": pd.NaT,
            "exit_price": pd.NA,
            "return_points": pd.NA,
            "return_pct": pd.NA,
            "return_box_multiple": pd.NA,
            "mfe_points": pd.NA,
            "mae_points": pd.NA,
            "mfe_box_multiple": pd.NA,
            "mae_box_multiple": pd.NA,
            "win": pd.NA,
        }
        if evaluable:
            entry = float(event.event_price)
            exit_price = float(future["Close"].iloc[-1])
            sign = 1.0 if event.direction == "long" else -1.0
            return_points = (exit_price - entry) * sign
            width = float(event.range_width)
            if sign > 0:
                favourable = pd.to_numeric(future["High"], errors="coerce") - entry
                adverse = pd.to_numeric(future["Low"], errors="coerce") - entry
            else:
                favourable = entry - pd.to_numeric(future["Low"], errors="coerce")
                adverse = entry - pd.to_numeric(future["High"], errors="coerce")
            mfe = max(0.0, float(favourable.max())) if not favourable.dropna().empty else 0.0
            mae = min(0.0, float(adverse.min())) if not adverse.dropna().empty else 0.0
            item.update(
                {
                    "exit_time": pd.Timestamp(future["Date"].iloc[-1]),
                    "exit_price": exit_price,
                    "return_points": return_points,
                    "return_pct": return_points / entry * 100.0 if entry else np.nan,
                    "return_box_multiple": return_points / width if width else np.nan,
                    "mfe_points": mfe,
                    "mae_points": mae,
                    "mfe_box_multiple": mfe / width if width else np.nan,
                    "mae_box_multiple": mae / width if width else np.nan,
                    "win": bool(return_points > 0),
                }
            )
        rows.append(item)
    return _ensure_columns(pd.DataFrame(rows), EVENT_PERFORMANCE_COLUMNS)


def _build_event_paths(
    events: pd.DataFrame,
    *,
    activated_box_ids: list[str] | None = None,
) -> pd.DataFrame:
    if events.empty:
        return pd.DataFrame(columns=PATH_COLUMNS)
    ordered = events.sort_values("event_time", kind="mergesort")
    activated = [str(value) for value in (activated_box_ids or []) if str(value)]
    closed_box_ids = set(activated[:-1]) if activated else set(ordered["box_id"].astype(str).drop_duplicates()[:-1])
    rows: list[dict[str, Any]] = []
    for path_id, group in ordered.groupby("path_id", sort=False):
        group = group.sort_values("path_level", kind="mergesort")
        last = group.iloc[-1]
        if int(last["path_level"]) >= 10:
            reason = "E10"
        elif str(last["box_id"]) in closed_box_ids:
            reason = "NEW_BOX"
        else:
            reason = "DATA_END"
        session_types = group["session_type"].dropna().astype(str).drop_duplicates()
        session_sequence_values: list[str] = []
        for value in group["session_type"].fillna("unknown").astype(str):
            if not session_sequence_values or session_sequence_values[-1] != value:
                session_sequence_values.append(value)
        item = {
                "path_id": path_id,
                "box_id": last["box_id"],
                "previous_path_id": group.iloc[0]["previous_path_id"],
                "start_time": pd.Timestamp(group["event_time"].iloc[0]),
                "end_time": pd.Timestamp(last["event_time"]),
                "start_session_type": group["session_type"].iloc[0],
                "end_session_type": last["session_type"],
                "cross_session": bool(len(session_types) > 1),
                "session_scope": "cross" if len(session_types) > 1 else (str(session_types.iloc[0]) if len(session_types) else "unknown"),
                "session_sequence": " → ".join(session_sequence_values),
                "contains_retest": bool(group["event_type"].astype(str).str.endswith("RETEST").any()),
                "contains_false_break": bool(group["event_type"].astype(str).str.contains("FALSE_BREAK").any()),
                "event_count": int(len(group)),
                "last_level": int(last["path_level"]),
                "full_path": " → ".join(group["event_key"].astype(str)),
                "terminal_event_id": last["event_id"],
                "closed_reason": reason,
                "is_closed": reason in {"E10", "NEW_BOX"},
                "censored": reason == "DATA_END",
            }
        for level in range(11):
            matching = group[group["path_level"].eq(level)]
            item[f"E{level}"] = str(matching.iloc[0]["event_key"]) if not matching.empty else pd.NA
        rows.append(item)
    return _ensure_columns(pd.DataFrame(rows), PATH_COLUMNS)


def _attach_event_followup_flags(events: pd.DataFrame) -> pd.DataFrame:
    """Derive follow-up state without changing an event's original time or price."""
    if events.empty:
        return _ensure_columns(events, EVENT_COLUMNS)
    out = events.copy()
    break_ids = np.where(
        out["event_type"].isin(["TOP_BREAK", "BOTTOM_BREAK"]),
        out["event_id"].astype(str),
        out["related_break_event_id"].fillna("").astype(str),
    )
    out["_followup_break_id"] = break_ids
    retest_ids = set(
        out.loc[out["event_type"].isin(["TOP_RETEST", "BOTTOM_RETEST"]), "related_break_event_id"]
        .dropna()
        .astype(str)
    )
    false_ids = set(
        out.loc[
            out["event_type"].isin(["TOP_FALSE_BREAK", "BOTTOM_FALSE_BREAK"]),
            "related_break_event_id",
        ]
        .dropna()
        .astype(str)
    )
    out["has_retest"] = out["_followup_break_id"].isin(retest_ids)
    out["has_false_break"] = out["_followup_break_id"].isin(false_ids)
    out["followup_status"] = np.select(
        [out["has_false_break"], out["has_retest"]],
        ["FALSE_BREAK_CONFIRMED", "RETEST_CONFIRMED"],
        default="PENDING",
    )
    return _ensure_columns(out.drop(columns=["_followup_break_id"]), EVENT_COLUMNS)


def _build_path_prefix_records(
    events_with_performance: pd.DataFrame,
    *,
    selected_terminal_ids: set[str] | None = None,
) -> pd.DataFrame:
    if events_with_performance.empty:
        return pd.DataFrame()
    rows: list[dict[str, Any]] = []
    for _path_id, group in events_with_performance.groupby("path_id", sort=False):
        group = group.sort_values("path_level", kind="mergesort")
        tokens: list[str] = []
        session_types: set[str] = set()
        for event in group.itertuples(index=False):
            tokens.append(str(event.event_key))
            session_types.add(str(event.session_type))
            if len(tokens) < 2:
                continue
            if selected_terminal_ids is not None and str(event.event_id) not in selected_terminal_ids:
                continue
            rows.append(
                {
                    "path_prefix": " → ".join(tokens),
                    "prefix_depth": len(tokens),
                    "session_type": "cross" if len(session_types) > 1 else event.session_type,
                    "event_id": event.event_id,
                    "evaluation_status": event.evaluation_status,
                    "return_pct": event.return_pct,
                    "mfe_points": event.mfe_points,
                    "mae_points": event.mae_points,
                }
            )
    return pd.DataFrame(rows)


def _build_condition_summary(
    all_events_with_performance: pd.DataFrame,
    paths: pd.DataFrame,
    *,
    selected_terminal_ids: set[str] | None = None,
    closed_box_ids: set[str] | None = None,
) -> pd.DataFrame:
    if all_events_with_performance.empty or paths.empty:
        return pd.DataFrame(columns=["condition", "session_scope", *SUMMARY_METRIC_COLUMNS])
    closed_boxes = (
        set(str(value) for value in closed_box_ids)
        if closed_box_ids is not None
        else set(paths.loc[paths["closed_reason"].eq("NEW_BOX"), "box_id"].astype(str))
    )
    records: list[dict[str, Any]] = []
    for box_id, group in all_events_with_performance.groupby("box_id", sort=False):
        group = group.sort_values("box_event_index", kind="mergesort").reset_index(drop=True)
        if str(box_id) in closed_boxes:
            for event in group.itertuples(index=False):
                if event.event_type not in {"TOP_RETEST", "BOTTOM_RETEST"}:
                    continue
                if selected_terminal_ids is not None and str(event.event_id) not in selected_terminal_ids:
                    continue
                side_prefix = "TOP" if event.event_type.startswith("TOP") else "BOTTOM"
                later_false = group[
                    (group["event_time"] > event.event_time)
                    & group["event_type"].eq(f"{side_prefix}_FALSE_BREAK")
                    & group["related_break_event_id"].eq(event.related_break_event_id)
                ]
                if later_false.empty:
                    item = event._asdict()
                    linked_break = group[group["event_id"].eq(event.related_break_event_id)]
                    involved_sessions = {str(event.session_type)}
                    if not linked_break.empty:
                        involved_sessions.add(str(linked_break.iloc[-1]["session_type"]))
                    item["session_type"] = (
                        "cross" if len(involved_sessions) > 1 else next(iter(involved_sessions))
                    )
                    item["condition"] = f"{side_prefix}_BREAK_RETEST_WITHOUT_FALSE_BREAK"
                    records.append(item)

        for position in range(len(group)):
            event = group.iloc[position]
            if event["event_type"] not in {"TOP_BREAK", "BOTTOM_BREAK"}:
                continue
            if selected_terminal_ids is not None and str(event["event_id"]) not in selected_terminal_ids:
                continue
            prefix = "TOP" if event["event_type"] == "TOP_BREAK" else "BOTTOM"
            if int(event["occurrence_index"]) != 2 or position < 3:
                continue
            sequence = group.iloc[position - 3 : position + 1]
            expected_types = [
                f"{prefix}_BREAK",
                f"{prefix}_RETEST",
                f"{prefix}_FALSE_BREAK",
                f"{prefix}_BREAK",
            ]
            if sequence["event_type"].astype(str).tolist() != expected_types:
                continue
            if sequence["occurrence_index"].astype(int).tolist() != [1, 1, 1, 2]:
                continue
            event_indexes = pd.to_numeric(sequence["box_event_index"], errors="coerce").tolist()
            if any(pd.isna(value) for value in event_indexes) or any(
                int(event_indexes[index + 1]) - int(event_indexes[index]) != 1
                for index in range(3)
            ):
                continue
            previous_break, linked_retest, linked_false, _terminal = (
                sequence.iloc[0],
                sequence.iloc[1],
                sequence.iloc[2],
                sequence.iloc[3],
            )
            if not (
                str(linked_retest["related_break_event_id"]) == str(previous_break["event_id"])
                and str(linked_false["related_break_event_id"]) == str(previous_break["event_id"])
            ):
                continue
            item = event.to_dict()
            involved_sessions = set(sequence["session_type"].dropna().astype(str))
            item["session_type"] = (
                "cross" if len(involved_sessions) > 1 else next(iter(involved_sessions), "unknown")
            )
            item["condition"] = f"{prefix}_BREAK_FALSE_BREAK_NEXT_BREAK"
            records.append(item)
    if not records:
        return pd.DataFrame(columns=["condition", "session_scope", *SUMMARY_METRIC_COLUMNS])
    return _with_all_session_scope(pd.DataFrame(records), ["condition"])


def analyze_day_trade_events(
    h1_session: pd.DataFrame,
    ranges: pd.DataFrame,
    *,
    start_date: Any = None,
    end_date: Any = None,
    as_of: Any = None,
    stop_requested: Callable[[], bool] | None = None,
) -> DayTradeEventAnalysisResult:
    """Build causal Box event nodes, E0--E10 paths and fixed session-close metrics."""
    if h1_session.empty or ranges.empty:
        return _empty_event_analysis()
    required_range = {"range_start", "range_end", "range_high", "range_low", "box_id", "session_id"}
    if not required_range.issubset(ranges.columns):
        raise ValueError(f"event ranges missing required columns: {sorted(required_range - set(ranges.columns))}")
    evaluation_as_of = _resolved_analysis_as_of(end_date=end_date, as_of=as_of)
    bars = completed_h1_bars_as_of(h1_session, as_of=evaluation_as_of)
    bars = _filter_by_trade_session_date(bars, start_date=None, end_date=end_date)
    if bars.empty:
        return _empty_event_analysis()

    analysis_ranges = ranges.copy()
    analysis_ranges["range_start"] = analysis_ranges["range_start"].apply(_coerce_naive_timestamp)
    analysis_ranges = _filter_by_trade_session_date(
        analysis_ranges,
        start_date=None,
        end_date=end_date,
    )
    analysis_ranges = analysis_ranges[
        analysis_ranges["range_start"].notna()
        & (analysis_ranges["range_start"] <= pd.Timestamp(evaluation_as_of))
    ].reset_index(drop=True)
    range_rows = analysis_ranges.sort_values("range_start", kind="mergesort").to_dict("records")
    event_rows: list[dict[str, Any]] = []
    event_sequence = 0
    path_sequence = 0
    current_box_id = ""
    current_path_id = ""
    previous_segment_path_id = ""
    path_tokens: list[str] = []
    previous_event_id = ""
    box_event_index = 0
    type_counts: dict[str, int] = {}
    break_counts = {"TOP": 0, "BOTTOM": 0}
    active_break: dict[str, dict[str, Any] | None] = {"TOP": None, "BOTTOM": None}
    armed = {"TOP": True, "BOTTOM": True}
    event_price_by_id: dict[str, float] = {}

    def start_path(*, continued: bool) -> None:
        nonlocal path_sequence, current_path_id, previous_segment_path_id, path_tokens
        old_path_id = current_path_id
        path_sequence += 1
        current_path_id = f"PATH{path_sequence:08d}"
        previous_segment_path_id = old_path_id if continued else ""
        path_tokens = []

    def reset_box(box_id: str) -> None:
        nonlocal current_box_id, previous_event_id, box_event_index, type_counts, break_counts, active_break, armed
        current_box_id = box_id
        previous_event_id = ""
        box_event_index = 0
        type_counts = {}
        break_counts = {"TOP": 0, "BOTTOM": 0}
        active_break = {"TOP": None, "BOTTOM": None}
        armed = {"TOP": True, "BOTTOM": True}
        start_path(continued=False)

    for range_row in range_rows:
        if _stop_requested(stop_requested):
            break
        box_id = str(range_row.get("box_id", ""))
        if not box_id:
            continue
        if box_id != current_box_id:
            reset_box(box_id)
        start = _coerce_naive_timestamp(range_row.get("range_start"))
        end = _coerce_naive_timestamp(range_row.get("range_end"))
        if pd.isna(start) or pd.isna(end):
            continue
        session_id = str(range_row.get("session_id", ""))
        window = bars[(bars["Date"] >= start) & (bars["Date"] <= end)]
        if "session_id" in window.columns:
            window = window[window["session_id"].astype(str).eq(session_id)]
        top = float(range_row["range_high"])
        bottom = float(range_row["range_low"])
        width = float(range_row.get("range_width", top - bottom))

        for source_index, bar in window.sort_values("Date", kind="mergesort").iterrows():
            if _stop_requested(stop_requested):
                break
            close = float(bar["Close"])
            high = float(bar["High"])
            low = float(bar["Low"])
            event_type = ""
            side_key = ""
            related_break: dict[str, Any] | None = None

            # One H1 can create only one state transition: break, false break, then retest.
            if close > top and active_break["TOP"] is None and armed["TOP"]:
                event_type = "TOP_BREAK"
                side_key = "TOP"
                active_break["BOTTOM"] = None
                armed["BOTTOM"] = True  # direct opposite break invalidates and rearms the old side
            elif close < bottom and active_break["BOTTOM"] is None and armed["BOTTOM"]:
                event_type = "BOTTOM_BREAK"
                side_key = "BOTTOM"
                active_break["TOP"] = None
                armed["TOP"] = True
            elif bottom <= close < top and active_break["TOP"] is not None:
                event_type = "TOP_FALSE_BREAK"
                side_key = "TOP"
                related_break = active_break["TOP"]
            elif bottom < close <= top and active_break["BOTTOM"] is not None:
                event_type = "BOTTOM_FALSE_BREAK"
                side_key = "BOTTOM"
                related_break = active_break["BOTTOM"]
            elif active_break["TOP"] is not None and not active_break["TOP"]["retested"] and low <= top and close >= top:
                event_type = "TOP_RETEST"
                side_key = "TOP"
                related_break = active_break["TOP"]
            elif active_break["BOTTOM"] is not None and not active_break["BOTTOM"]["retested"] and high >= bottom and close <= bottom:
                event_type = "BOTTOM_RETEST"
                side_key = "BOTTOM"
                related_break = active_break["BOTTOM"]

            if not event_type:
                continue
            if len(path_tokens) >= 11:
                start_path(continued=True)

            event_sequence += 1
            box_event_index += 1
            type_counts[event_type] = type_counts.get(event_type, 0) + 1
            event_type_index = type_counts[event_type]
            if event_type.endswith("_BREAK") and "FALSE" not in event_type:
                break_counts[side_key] += 1
                occurrence = break_counts[side_key]
            else:
                occurrence = int((related_break or {}).get("occurrence_index", break_counts[side_key]))
            event_key = _event_token(event_type, occurrence)
            event_id = f"EVT{event_sequence:08d}"
            preceding_path = " → ".join(path_tokens)
            path_tokens.append(event_key)
            related_id = str((related_break or {}).get("event_id", ""))
            failure_points: Any = pd.NA
            if "FALSE_BREAK" in event_type and related_id:
                break_price = event_price_by_id.get(related_id)
                if break_price is not None:
                    failure_points = close - break_price if side_key == "TOP" else break_price - close
            followup_status = (
                "PENDING"
                if event_type in {"TOP_BREAK", "BOTTOM_BREAK"}
                else "RETEST_CONFIRMED"
                if event_type.endswith("RETEST")
                else "FALSE_BREAK_CONFIRMED"
            )
            row = {
                "event_id": event_id,
                "box_id": box_id,
                "path_id": current_path_id,
                "previous_path_id": previous_segment_path_id,
                "path_level": len(path_tokens) - 1,
                "box_event_index": box_event_index,
                "event_type": event_type,
                "event_key": event_key,
                "occurrence_index": occurrence,
                "event_type_index": event_type_index,
                "event_time": pd.Timestamp(bar["Date"]),
                "event_price": close,
                "boundary_price": top if side_key == "TOP" else bottom,
                "direction": _event_direction(event_type),
                "session_id": session_id,
                "session_type": str(range_row.get("session_type", bar.get("session_type", ""))),
                "trade_session_date": range_row.get("trade_session_date", bar.get("trade_session_date", pd.NaT)),
                "session_start": range_row.get("session_start", bar.get("session_start", pd.NaT)),
                "session_end": range_row.get("session_end", bar.get("session_end", pd.NaT)),
                "range_high": top,
                "range_low": bottom,
                "range_width": width,
                "related_break_event_id": related_id,
                "related_break_failure_points": failure_points,
                "followup_status": followup_status,
                "previous_event_id": previous_event_id,
                "preceding_path": preceding_path,
                "path_text": " → ".join(path_tokens),
                "source_bar_index": source_index,
            }
            event_rows.append(row)
            event_price_by_id[event_id] = close
            previous_event_id = event_id

            if event_type == "TOP_BREAK":
                active_break["TOP"] = {"event_id": event_id, "occurrence_index": occurrence, "retested": False}
                armed["TOP"] = False
            elif event_type == "BOTTOM_BREAK":
                active_break["BOTTOM"] = {"event_id": event_id, "occurrence_index": occurrence, "retested": False}
                armed["BOTTOM"] = False
            elif event_type == "TOP_RETEST" and active_break["TOP"] is not None:
                active_break["TOP"]["retested"] = True
            elif event_type == "BOTTOM_RETEST" and active_break["BOTTOM"] is not None:
                active_break["BOTTOM"]["retested"] = True
            elif event_type == "TOP_FALSE_BREAK":
                active_break["TOP"] = None
                armed["TOP"] = True
            elif event_type == "BOTTOM_FALSE_BREAK":
                active_break["BOTTOM"] = None
                armed["BOTTOM"] = True

    all_events = _attach_event_followup_flags(pd.DataFrame(event_rows))
    if all_events.empty:
        return _empty_event_analysis()
    all_performance = _build_event_performance(all_events, bars, as_of=pd.Timestamp(evaluation_as_of))
    all_joined = all_events.merge(all_performance, on="event_id", how="left")
    activated_box_ids = analysis_ranges.sort_values("range_start", kind="mergesort")["box_id"].dropna().astype(str).drop_duplicates().tolist()
    all_paths = _build_event_paths(all_events, activated_box_ids=activated_box_ids)

    selected = _filter_by_trade_session_date(
        all_events,
        start_date=start_date,
        end_date=end_date,
    )
    selected_ids = set(selected["event_id"].astype(str))
    performance = all_performance[all_performance["event_id"].astype(str).isin(selected_ids)].reset_index(drop=True)
    joined = selected.merge(performance, on="event_id", how="left")
    selected_path_ids = set(selected["path_id"].astype(str))
    paths = all_paths[all_paths["path_id"].astype(str).isin(selected_path_ids)].reset_index(drop=True)

    event_summary = _with_all_session_scope(joined, ["event_type"])
    occurrence_summary = _with_all_session_scope(joined, ["event_type", "occurrence_index"])
    prefix_records = _build_path_prefix_records(all_joined, selected_terminal_ids=selected_ids)
    path_prefix_summary = (
        _with_all_session_scope(prefix_records, ["path_prefix", "prefix_depth"])
        if not prefix_records.empty
        else pd.DataFrame(columns=["session_scope", "path_prefix", "prefix_depth", *SUMMARY_METRIC_COLUMNS])
    )

    closed_paths = paths[paths["closed_reason"].isin(["E10", "NEW_BOX"])]
    terminal = closed_paths.merge(
        all_joined,
        left_on="terminal_event_id",
        right_on="event_id",
        how="inner",
        suffixes=("_path", ""),
    )
    if not terminal.empty:
        terminal["session_type"] = np.where(terminal["cross_session"], "cross", terminal["end_session_type"])
        path_summary = _with_all_session_scope(terminal, ["full_path"])
    else:
        path_summary = pd.DataFrame(columns=["session_scope", "full_path", *SUMMARY_METRIC_COLUMNS])
    condition_summary = _build_condition_summary(
        all_joined,
        all_paths,
        selected_terminal_ids=selected_ids,
        closed_box_ids=set(activated_box_ids[:-1]),
    )

    return DayTradeEventAnalysisResult(
        events=_ensure_columns(selected, EVENT_COLUMNS),
        event_performance=_ensure_columns(performance, EVENT_PERFORMANCE_COLUMNS),
        event_paths=_ensure_columns(paths, PATH_COLUMNS),
        event_summary=event_summary,
        occurrence_summary=occurrence_summary,
        path_prefix_summary=path_prefix_summary,
        path_summary=path_summary,
        condition_summary=condition_summary,
    )


def build_session_direction_filter(
    h1_session: pd.DataFrame,
    direction_events: pd.DataFrame | None,
) -> dict[Any, dict[str, Any]] | None:
    if direction_events is None:
        return None
    if h1_session.empty:
        return {}

    events = direction_events.copy()
    if events.empty:
        return {}
    if "signal_date" not in events.columns and "entry_date" not in events.columns:
        return {}

    signal_dates = pd.Series(pd.NaT, index=events.index, dtype="datetime64[ns]")
    for col in ("signal_date", "entry_date"):
        if col not in events.columns:
            continue
        parsed = events[col].apply(_coerce_naive_timestamp)
        signal_dates = signal_dates.combine_first(parsed)
    events["signal_date"] = signal_dates
    events["side"] = events.get("side", pd.Series("", index=events.index)).astype(str).str.strip().str.lower()
    for date_col in ("entry_date", "exit_date"):
        if date_col in events.columns:
            events[date_col] = events[date_col].apply(_coerce_naive_timestamp)
        else:
            events[date_col] = pd.NaT
    for level_col in ("tp_level", "sl_level"):
        if level_col in events.columns:
            events[level_col] = pd.to_numeric(events[level_col], errors="coerce")
        else:
            events[level_col] = pd.NA
    if "sl_level_source" not in events.columns:
        events["sl_level_source"] = ""
    events["sl_level_source"] = events["sl_level_source"].fillna("").astype(str)
    events = events[events["signal_date"].notna() & events["side"].isin(["long", "short"])].copy()
    if events.empty:
        return {}
    events = events.sort_values("signal_date").reset_index(drop=True)

    direction_by_session: dict[Any, dict[str, Any]] = {}
    group_column = "session_id" if "session_id" in h1_session.columns and h1_session["session_id"].notna().any() else "session_date"
    for session_value, group in h1_session.dropna(subset=[group_column]).groupby(group_column, sort=True):
        if group.empty:
            continue
        session_key: Any = str(session_value) if group_column == "session_id" else pd.Timestamp(session_value).normalize()
        session_start = _coerce_naive_timestamp(group["Date"].min())
        if pd.isna(session_start):
            continue
        eligible = events[events["signal_date"] <= session_start]
        if eligible.empty:
            continue
        latest = eligible.iloc[-1]
        direction_by_session[session_key] = {
            "side": str(latest.get("side", "")).strip().lower(),
            "signal_date": pd.Timestamp(latest["signal_date"]),
            "entry_date": latest.get("entry_date", pd.NaT),
            "exit_date": latest.get("exit_date", pd.NaT),
            "strategy": str(latest.get("strategy", "") or ""),
            "entry_mode": str(latest.get("entry_mode", "") or ""),
            "tp_level": latest.get("tp_level", pd.NA),
            "sl_level": latest.get("sl_level", pd.NA),
            "sl_level_source": str(latest.get("sl_level_source", "") or ""),
        }
    return direction_by_session


def _prepare_execution_h1(h1_session: pd.DataFrame) -> pd.DataFrame:
    if h1_session.empty:
        return pd.DataFrame()
    out = h1_session.copy()
    out["Date"] = out["Date"].apply(_coerce_naive_timestamp)
    out = out.dropna(subset=["Date"]).sort_values("Date", kind="mergesort").reset_index(drop=True)
    return out


def _filter_execution_h1_by_date(
    h1_session: pd.DataFrame,
    *,
    start_date: Any,
    end_date: Any,
) -> pd.DataFrame:
    out = _prepare_execution_h1(h1_session)
    if out.empty:
        return out
    start_ts = _date_bound(start_date, end_of_day=False)
    end_ts = _date_bound(end_date, end_of_day=True)
    if start_ts is not None:
        out = out[out["Date"] >= start_ts]
    if end_ts is not None:
        out = out[out["Date"] <= end_ts]
    return out.reset_index(drop=True)


def _bars_for_active_range(bars: pd.DataFrame, range_row: dict[str, Any]) -> pd.DataFrame:
    if bars.empty:
        return pd.DataFrame()
    start = _coerce_naive_timestamp(range_row.get("range_start", pd.NaT))
    end = _coerce_naive_timestamp(range_row.get("range_end", pd.NaT))
    if pd.isna(start) or pd.isna(end):
        return pd.DataFrame()
    out = bars[(bars["Date"] >= start) & (bars["Date"] <= end)].copy()
    return out.sort_values("Date", kind="mergesort").reset_index(drop=True)


def _latest_active_range_with_bars(active_ranges: pd.DataFrame, bars: pd.DataFrame) -> dict[str, Any] | None:
    if active_ranges.empty or bars.empty:
        return None
    for _, range_series in active_ranges.iloc[::-1].iterrows():
        range_row = range_series.to_dict()
        if not _bars_for_active_range(bars, range_row).empty:
            return range_row
    return None


def _trade_has_entry_in_range(trade: dict[str, Any], range_row: dict[str, Any]) -> bool:
    entry_ts = _coerce_naive_timestamp(trade.get("entry_date", pd.NaT))
    start = _coerce_naive_timestamp(range_row.get("range_start", pd.NaT))
    end = _coerce_naive_timestamp(range_row.get("range_end", pd.NaT))
    if pd.isna(entry_ts) or pd.isna(start) or pd.isna(end):
        return False
    return pd.Timestamp(start) <= pd.Timestamp(entry_ts) <= pd.Timestamp(end)


def _append_latest_waiting_snapshot(
    trades: list[dict[str, Any]],
    active_ranges: pd.DataFrame,
    bars: pd.DataFrame,
    *,
    symbol: str,
    entry_mode: str,
) -> None:
    latest_range = _latest_active_range_with_bars(active_ranges, bars)
    if latest_range is None:
        return
    if any(_trade_has_entry_in_range(trade, latest_range) for trade in trades):
        return
    trades.append(_waiting_entry_snapshot(latest_range, symbol=symbol, entry_mode=entry_mode))


def _direction_for_bar(
    bar: pd.Series,
    direction_by_session: dict[Any, dict[str, Any]] | None,
) -> tuple[dict[str, Any] | None, str]:
    if direction_by_session is None:
        return None, ""
    raw_session_id = bar.get("session_id", "")
    session_id = "" if pd.isna(raw_session_id) else str(raw_session_id).strip()
    if session_id and session_id.lower() not in {"nan", "<na>"}:
        direction_info = direction_by_session.get(session_id)
        allowed_side = str((direction_info or {}).get("side", "")).strip().lower()
        return direction_info, allowed_side if allowed_side in {"long", "short"} else ""
    session_date = _coerce_naive_timestamp(bar.get("session_date", pd.NaT))
    if pd.isna(session_date):
        return None, ""
    direction_info = direction_by_session.get(pd.Timestamp(session_date).normalize())
    allowed_side = str((direction_info or {}).get("side", "")).strip().lower()
    if allowed_side not in {"long", "short"}:
        return direction_info, ""
    return direction_info, allowed_side


def _coerce_finite_float(value: Any) -> float | None:
    try:
        number = pd.to_numeric(value, errors="coerce")
    except (TypeError, ValueError):
        return None
    try:
        if pd.isna(number):
            return None
    except (TypeError, ValueError):
        return None
    try:
        number = float(number)
    except (TypeError, ValueError):
        return None
    if not np.isfinite(number):
        return None
    return number


def _apply_direction_metadata(position: dict[str, Any], direction_info: dict[str, Any] | None, allowed_side: str) -> None:
    if direction_info is None:
        return
    position.update(
        {
            "direction_filter_side": allowed_side,
            "direction_signal_date": direction_info.get("signal_date", pd.NaT),
            "direction_strategy": direction_info.get("strategy", ""),
            "direction_entry_mode": direction_info.get("entry_mode", ""),
        }
    )


def _apply_higher_timeframe_levels(
    position: dict[str, Any],
    direction_info: dict[str, Any] | None,
    higher_timeframe_level_mode: str,
) -> bool:
    if higher_timeframe_level_mode != "tp_sl":
        return True
    if direction_info is None:
        return False

    side = str(position.get("side", "")).strip().lower()
    htf_side = str(direction_info.get("side", "")).strip().lower()
    if side not in {"long", "short"} or htf_side != side:
        return False

    tp_level = _coerce_finite_float(direction_info.get("tp_level"))
    sl_level = _coerce_finite_float(direction_info.get("sl_level"))
    if tp_level is None or sl_level is None:
        return False

    entry_price = float(position["entry_price"])
    if side == "long":
        valid = tp_level > entry_price and sl_level < entry_price
    else:
        valid = tp_level < entry_price and sl_level > entry_price
    if not valid:
        return False

    position.update(
        {
            "tp_level": float(tp_level),
            "sl_level": float(sl_level),
            "tp_sl_source": "higher_timeframe",
            "htf_signal_date": direction_info.get("signal_date", pd.NaT),
            "htf_entry_date": direction_info.get("entry_date", pd.NaT),
            "htf_exit_date": direction_info.get("exit_date", pd.NaT),
            "htf_tp_level": float(tp_level),
            "htf_sl_level": float(sl_level),
            "htf_sl_level_source": str(direction_info.get("sl_level_source", "") or ""),
        }
    )
    return True


def _simulate_day_trade_session(
    *,
    bars: pd.DataFrame,
    range_row: dict[str, Any],
    symbol: str,
    entry_mode: str,
    breakout_buffer_pct: float,
    pierce_buffer_pct: float,
    sl_buffer_pct: float,
    same_bar_exit_priority: str,
    force_session_close_exit: bool,
    higher_timeframe_level_mode: str = "direction_only",
    direction_by_session: dict[pd.Timestamp, dict[str, Any]] | None = None,
    stop_requested: Callable[[], bool] | None = None,
) -> list[dict[str, Any]]:
    trades: list[dict[str, Any]] = []

    position: dict[str, Any] | None = None
    for _, bar in bars.iterrows():
        if _stop_requested(stop_requested):
            break
        closed_this_bar = False
        if position is not None:
            closed = _exit_position_if_hit(position, bar, same_bar_exit_priority)
            if closed is not None:
                trades.append(closed)
                position = None
                closed_this_bar = True

        if position is None and not closed_this_bar:
            direction_info, allowed_side = _direction_for_bar(bar, direction_by_session)
            if direction_by_session is not None and allowed_side not in {"long", "short"}:
                continue
            signal = _entry_signal_for_bar(
                bar,
                range_row,
                entry_mode=entry_mode,
                breakout_buffer_pct=breakout_buffer_pct,
                pierce_buffer_pct=pierce_buffer_pct,
                allowed_side=allowed_side,
            )
            if signal is not None:
                position = _build_position(
                    signal,
                    bar,
                    range_row,
                    symbol=symbol,
                    entry_mode=entry_mode,
                    sl_buffer_pct=sl_buffer_pct,
                )
                _apply_direction_metadata(position, direction_info, allowed_side)
                if not _apply_higher_timeframe_levels(position, direction_info, higher_timeframe_level_mode):
                    position = None

    if position is not None and force_session_close_exit and not bars.empty:
        last_bar = bars.iloc[-1]
        trades.append(_close_position(position, last_bar["Date"], float(last_bar["Close"]), "SESSION_CLOSE"))

    return trades


def _simulate_day_trade_session_task(task: tuple[int, pd.DataFrame, dict[str, Any], dict[pd.Timestamp, dict[str, Any]] | None, dict[str, Any]]) -> tuple[int, list[dict[str, Any]]]:
    index, bars, range_row, direction_by_session, params = task
    return index, _simulate_day_trade_session(
        bars=bars,
        range_row=range_row,
        direction_by_session=direction_by_session,
        **params,
    )


def _simulate_day_trades_stateful(
    h1_session: pd.DataFrame,
    ranges: pd.DataFrame,
    *,
    symbol: str,
    entry_mode: str,
    breakout_buffer_pct: float,
    pierce_buffer_pct: float,
    sl_buffer_pct: float,
    same_bar_exit_priority: str,
    start_date: Any,
    end_date: Any,
    direction_by_session: dict[pd.Timestamp, dict[str, Any]] | None = None,
    higher_timeframe_level_mode: str = "direction_only",
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    all_bars = _prepare_execution_h1(h1_session)
    active_ranges = _assign_active_range_windows(ranges, all_bars)
    bars = _filter_execution_h1_by_date(h1_session, start_date=start_date, end_date=end_date)
    if bars.empty or active_ranges.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS)

    trades: list[dict[str, Any]] = []
    position: dict[str, Any] | None = None
    for _, range_series in active_ranges.iterrows():
        range_row = range_series.to_dict()
        window_bars = _bars_for_active_range(bars, range_row)
        if window_bars.empty:
            continue

        if position is not None:
            _update_position_tp_sl(position, range_row, sl_buffer_pct=sl_buffer_pct)

        for _, bar in window_bars.iterrows():
            if _stop_requested(stop_requested):
                return pd.DataFrame(trades, columns=TRADE_COLUMNS)

            closed_this_bar = False
            if position is not None:
                closed = _exit_position_if_hit(position, bar, same_bar_exit_priority)
                if closed is not None:
                    trades.append(closed)
                    position = None
                    closed_this_bar = True

            if position is None and not closed_this_bar:
                direction_info, allowed_side = _direction_for_bar(bar, direction_by_session)
                if direction_by_session is not None and allowed_side not in {"long", "short"}:
                    continue
                signal = _entry_signal_for_bar(
                    bar,
                    range_row,
                    entry_mode=entry_mode,
                    breakout_buffer_pct=breakout_buffer_pct,
                    pierce_buffer_pct=pierce_buffer_pct,
                    allowed_side=allowed_side,
                )
                if signal is not None:
                    position = _build_position(
                        signal,
                        bar,
                        range_row,
                        symbol=symbol,
                        entry_mode=entry_mode,
                        sl_buffer_pct=sl_buffer_pct,
                    )
                    _apply_direction_metadata(position, direction_info, allowed_side)
                    if not _apply_higher_timeframe_levels(position, direction_info, higher_timeframe_level_mode):
                        position = None

    if position is not None:
        trades.append(_open_position_snapshot(position, bars.iloc[-1]))
    return pd.DataFrame(trades, columns=TRADE_COLUMNS)


def simulate_day_trades(
    h1_session: pd.DataFrame,
    ranges: pd.DataFrame,
    *,
    symbol: str,
    entry_mode: str,
    breakout_buffer_pct: float,
    pierce_buffer_pct: float,
    sl_buffer_pct: float,
    same_bar_exit_priority: str,
    force_session_close_exit: bool,
    start_date: Any,
    end_date: Any,
    direction_by_session: dict[pd.Timestamp, dict[str, Any]] | None = None,
    higher_timeframe_level_mode: str = "direction_only",
    workers: Any = 1,
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    if h1_session.empty or ranges.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS)
    level_mode = normalize_higher_timeframe_level_mode(higher_timeframe_level_mode)

    all_bars = _prepare_execution_h1(h1_session)
    active_ranges = _assign_active_range_windows(ranges, all_bars)
    if all_bars.empty or active_ranges.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS)

    if not bool(force_session_close_exit):
        return _simulate_day_trades_stateful(
            all_bars,
            active_ranges,
            symbol=symbol,
            entry_mode=entry_mode,
            breakout_buffer_pct=breakout_buffer_pct,
            pierce_buffer_pct=pierce_buffer_pct,
            sl_buffer_pct=sl_buffer_pct,
            same_bar_exit_priority=same_bar_exit_priority,
            start_date=start_date,
            end_date=end_date,
            direction_by_session=direction_by_session,
            higher_timeframe_level_mode=level_mode,
            stop_requested=stop_requested,
        )

    bars = _filter_execution_h1_by_date(all_bars, start_date=start_date, end_date=end_date)
    if bars.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS)

    params = {
        "symbol": symbol,
        "entry_mode": entry_mode,
        "breakout_buffer_pct": breakout_buffer_pct,
        "pierce_buffer_pct": pierce_buffer_pct,
        "sl_buffer_pct": sl_buffer_pct,
        "same_bar_exit_priority": same_bar_exit_priority,
        "force_session_close_exit": force_session_close_exit,
        "higher_timeframe_level_mode": level_mode,
    }

    tasks: list[tuple[int, pd.DataFrame, dict[str, Any], dict[pd.Timestamp, dict[str, Any]] | None, dict[str, Any]]] = []
    for _, range_series in active_ranges.iterrows():
        range_row = range_series.to_dict()
        window_bars = _bars_for_active_range(bars, range_row)
        if window_bars.empty:
            continue
        task_index = len(tasks)
        tasks.append((task_index, window_bars, range_row, direction_by_session, params))

    if not tasks:
        return pd.DataFrame(columns=TRADE_COLUMNS)

    worker_count = min(resolve_worker_count(workers), len(tasks))
    session_trade_lists: list[list[dict[str, Any]]] = []
    if worker_count <= 1:
        for _index, window_bars, range_row, task_direction_by_session, task_params in tasks:
            if _stop_requested(stop_requested):
                break
            session_trade_lists.append(
                _simulate_day_trade_session(
                    bars=window_bars,
                    range_row=range_row,
                    direction_by_session=task_direction_by_session,
                    stop_requested=stop_requested,
                    **task_params,
                )
            )
    else:
        session_trade_lists = _run_indexed_process_tasks(
            _simulate_day_trade_session_task,
            tasks,
            workers=worker_count,
            stop_requested=stop_requested,
        )

    trades = [trade for session_trades in session_trade_lists for trade in session_trades]
    return pd.DataFrame(trades, columns=TRADE_COLUMNS)


def simulate_day_trades_from_events(
    h1_session: pd.DataFrame,
    ranges: pd.DataFrame,
    events: pd.DataFrame,
    *,
    symbol: str,
    entry_mode: str,
    sl_buffer_pct: float,
    same_bar_exit_priority: str,
    force_session_close_exit: bool,
    start_date: Any,
    end_date: Any,
    as_of: Any = None,
    direction_by_session: dict[pd.Timestamp, dict[str, Any]] | None = None,
    higher_timeframe_level_mode: str = "direction_only",
    stop_requested: Callable[[], bool] | None = None,
) -> pd.DataFrame:
    """Run the existing TP/SL trade model using causal event nodes as entries."""
    if h1_session.empty or ranges.empty or events.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS)
    mode = normalize_entry_mode(entry_mode)
    level_mode = normalize_higher_timeframe_level_mode(higher_timeframe_level_mode)
    allowed_types: set[str] = set()
    if mode in {"both", "breakout"}:
        allowed_types.update({"TOP_BREAK", "BOTTOM_BREAK"})
    if mode in {"both", "false_breakout"}:
        allowed_types.update({"TOP_FALSE_BREAK", "BOTTOM_FALSE_BREAK"})

    evaluation_as_of = _resolved_analysis_as_of(end_date=end_date, as_of=as_of)
    bars = completed_h1_bars_as_of(h1_session, as_of=evaluation_as_of)
    bars = _filter_by_trade_session_date(
        bars,
        start_date=start_date,
        end_date=end_date,
    )
    active_ranges = _filter_by_trade_session_date(
        ranges,
        start_date=start_date,
        end_date=end_date,
    )
    filtered_events = events[events["event_type"].isin(allowed_types)].copy()
    if filtered_events.empty or bars.empty:
        return pd.DataFrame(columns=TRADE_COLUMNS)
    event_lookup = {
        (str(row.session_id), pd.Timestamp(row.event_time)): row
        for row in filtered_events.itertuples(index=False)
    }
    trades: list[dict[str, Any]] = []
    position: dict[str, Any] | None = None

    for range_row in active_ranges.sort_values("range_start", kind="mergesort").to_dict("records"):
        if _stop_requested(stop_requested):
            break
        session_id = str(range_row.get("session_id", ""))
        window = bars[
            (bars["Date"] >= pd.Timestamp(range_row["range_start"]))
            & (bars["Date"] <= pd.Timestamp(range_row["range_end"]))
        ]
        if "session_id" in window.columns:
            window = window[window["session_id"].astype(str).eq(session_id)]
        window = window.sort_values("Date", kind="mergesort")
        if window.empty:
            continue
        if position is not None:
            _update_position_tp_sl(position, range_row, sl_buffer_pct=sl_buffer_pct)

        for _, bar in window.iterrows():
            if _stop_requested(stop_requested):
                break
            if position is not None:
                closed = _exit_position_if_hit(position, bar, same_bar_exit_priority)
                if closed is not None:
                    trades.append(closed)
                    position = None
            if position is not None:
                continue
            event = event_lookup.get((session_id, pd.Timestamp(bar["Date"])))
            if event is None:
                continue
            event_type = str(event.event_type)
            side = "long" if event_type in {"TOP_BREAK", "BOTTOM_FALSE_BREAK"} else "short"
            signal_type = "breakout" if event_type in {"TOP_BREAK", "BOTTOM_BREAK"} else "false_breakout"
            direction_info, allowed_side = _direction_for_bar(bar, direction_by_session)
            if direction_by_session is not None and allowed_side != side:
                continue
            signal = {
                "signal_type": signal_type,
                "side": side,
                "break_level": float(event.boundary_price),
            }
            position = _build_position(
                signal,
                bar,
                range_row,
                symbol=symbol,
                entry_mode=mode,
                sl_buffer_pct=sl_buffer_pct,
            )
            position["entry_reason"] = event_type
            position["event_id"] = event.event_id
            _apply_direction_metadata(position, direction_info, allowed_side)
            if not _apply_higher_timeframe_levels(position, direction_info, level_mode):
                position = None

        session_complete = _completed_session(
            window,
            session_end=range_row.get("session_end", pd.NaT),
            as_of=evaluation_as_of,
        )
        if position is not None and force_session_close_exit and session_complete:
            last_bar = window.iloc[-1]
            trades.append(_close_position(position, last_bar["Date"], float(last_bar["Close"]), "SESSION_CLOSE"))
            position = None

    if position is not None and not bars.empty:
        trades.append(_open_position_snapshot(position, bars.iloc[-1]))
    return _ensure_columns(pd.DataFrame(trades), TRADE_COLUMNS)


def _entry_signal_for_bar(
    bar: pd.Series,
    range_row: pd.Series,
    *,
    entry_mode: str,
    breakout_buffer_pct: float,
    pierce_buffer_pct: float,
    allowed_side: str = "",
) -> dict[str, Any] | None:
    top = float(range_row["range_high"])
    bottom = float(range_row["range_low"])
    width = float(range_row["range_width"])
    close = float(bar["Close"])
    high = float(bar["High"])
    low = float(bar["Low"])
    breakout_buffer = width * max(float(breakout_buffer_pct), 0.0)
    pierce_buffer = width * max(float(pierce_buffer_pct), 0.0)

    candidates: list[dict[str, Any]] = []
    if entry_mode in {"both", "breakout"}:
        if close > top + breakout_buffer:
            candidates.append({"signal_type": "breakout", "side": "long", "break_level": top, "score": close - top})
        if close < bottom - breakout_buffer:
            candidates.append({"signal_type": "breakout", "side": "short", "break_level": bottom, "score": bottom - close})

    if entry_mode in {"both", "false_breakout"} and bottom <= close <= top:
        if high > top + pierce_buffer:
            candidates.append({"signal_type": "false_breakout", "side": "short", "break_level": top, "score": high - top})
        if low < bottom - pierce_buffer:
            candidates.append({"signal_type": "false_breakout", "side": "long", "break_level": bottom, "score": bottom - low})

    allowed = str(allowed_side or "").strip().lower()
    if allowed in {"long", "short"}:
        candidates = [item for item in candidates if item.get("side") == allowed]
    if not candidates:
        return None
    candidates.sort(key=lambda item: (float(item["score"]), item["signal_type"] == "breakout"), reverse=True)
    return candidates[0]


def _build_position(
    signal: dict[str, Any],
    bar: pd.Series,
    range_row: pd.Series,
    *,
    symbol: str,
    entry_mode: str,
    sl_buffer_pct: float,
) -> dict[str, Any]:
    side = str(signal["side"])
    signal_type = str(signal["signal_type"])
    entry_price = float(bar["Close"])
    top = float(range_row["range_high"])
    bottom = float(range_row["range_low"])
    width = float(range_row["range_width"])
    tp_level, sl_level = _position_tp_sl_levels(
        signal_type=signal_type,
        side=side,
        entry_price=entry_price,
        range_row=range_row,
        sl_buffer_pct=sl_buffer_pct,
    )

    if signal_type == "breakout":
        if side == "long":
            entry_reason = "H1_CLOSE_ABOVE_YDAY_VA_RANGE"
        else:
            entry_reason = "H1_CLOSE_BELOW_YDAY_VA_RANGE"
    else:
        if side == "long":
            entry_reason = "H1_FALSE_BREAK_BELOW_YDAY_VA_RANGE"
        else:
            entry_reason = "H1_FALSE_BREAK_ABOVE_YDAY_VA_RANGE"

    entry_date = pd.Timestamp(bar["Date"])
    return {
        "record_type": "trade",
        "signal_status": "entry",
        "state": STATE_OPEN,
        "symbol": symbol,
        "entry_mode": entry_mode,
        "signal_type": signal_type,
        "side": side,
        "direction": side,
        "tp_sl_source": "h1_range",
        "htf_signal_date": pd.NaT,
        "htf_entry_date": pd.NaT,
        "htf_exit_date": pd.NaT,
        "htf_tp_level": pd.NA,
        "htf_sl_level": pd.NA,
        "htf_sl_level_source": "",
        "range_session_date": pd.Timestamp(range_row["range_session_date"]),
        "trade_session_date": pd.Timestamp(range_row["trade_session_date"]),
        "signal_date": entry_date,
        "entry_date": entry_date,
        "entry_price": entry_price,
        "entry_reason": entry_reason,
        "range_high": top,
        "range_low": bottom,
        "range_width": width,
        "tp_level": float(tp_level),
        "sl_level": float(sl_level),
        "floating_pnl_pct": pd.NA,
        "tp_sl_update_count": 0,
        "tp_sl_range_session_date": pd.Timestamp(range_row["range_session_date"]),
        "tp_sl_trade_session_date": pd.Timestamp(range_row["trade_session_date"]),
        "break_level": float(signal["break_level"]),
        "first_level": float(signal["break_level"]),
        "first_level_date": pd.Timestamp(range_row["range_session_date"]),
        "session_id": range_row.get("session_id", ""),
        "session_type": range_row.get("session_type", ""),
    }


def _position_tp_sl_levels(
    *,
    signal_type: str,
    side: str,
    entry_price: float,
    range_row: pd.Series,
    sl_buffer_pct: float,
) -> tuple[float, float]:
    top = float(range_row["range_high"])
    bottom = float(range_row["range_low"])
    width = float(range_row["range_width"])
    sl_buffer = width * max(float(sl_buffer_pct), 0.0)

    if signal_type == "breakout":
        if side == "long":
            return float(entry_price + width), top
        return float(entry_price - width), bottom

    if side == "long":
        return top, float(bottom - sl_buffer)
    return bottom, float(top + sl_buffer)


def _update_position_tp_sl(position: dict[str, Any], range_row: pd.Series, *, sl_buffer_pct: float) -> None:
    if str(position.get("tp_sl_source", "")).strip().lower() == "higher_timeframe":
        return
    tp_level, sl_level = _position_tp_sl_levels(
        signal_type=str(position["signal_type"]),
        side=str(position["side"]),
        entry_price=float(position["entry_price"]),
        range_row=range_row,
        sl_buffer_pct=sl_buffer_pct,
    )
    position["tp_level"] = float(tp_level)
    position["sl_level"] = float(sl_level)
    position["tp_sl_update_count"] = _next_tp_sl_update_count(position.get("tp_sl_update_count", 0))
    position["tp_sl_range_session_date"] = pd.Timestamp(range_row["range_session_date"])
    position["tp_sl_trade_session_date"] = pd.Timestamp(range_row["trade_session_date"])


def _next_tp_sl_update_count(value: Any) -> int:
    try:
        if pd.isna(value):
            return 1
    except (TypeError, ValueError):
        pass
    try:
        return int(value) + 1
    except (TypeError, ValueError):
        return 1


def _state_from_exit_reason(exit_reason: Any) -> str:
    reason = str(exit_reason or "").strip().upper()
    if "TP" in reason:
        return STATE_TP
    if "SL" in reason:
        return STATE_SL
    return STATE_CLOSED


def _floating_pnl_pct(entry_price: Any, mark_price: Any, side: Any) -> float | Any:
    entry = pd.to_numeric(entry_price, errors="coerce")
    mark = pd.to_numeric(mark_price, errors="coerce")
    if pd.isna(entry) or pd.isna(mark) or float(entry) <= 0 or float(mark) <= 0:
        return pd.NA
    side_text = str(side or "").strip().lower()
    if side_text == "long":
        return (float(mark) / float(entry) - 1.0) * 100.0
    if side_text == "short":
        return (float(entry) / float(mark) - 1.0) * 100.0
    return pd.NA


def _open_position_snapshot(position: dict[str, Any], mark_bar: pd.Series) -> dict[str, Any]:
    mark_date = pd.Timestamp(mark_bar["Date"])
    mark_price = float(mark_bar["Close"])
    entry_date = pd.to_datetime(position.get("entry_date", pd.NaT), errors="coerce")
    holding_hours = pd.NA
    if pd.notna(entry_date):
        holding_hours = (mark_date - pd.Timestamp(entry_date)).total_seconds() / 3600.0

    out = dict(position)
    out.update(
        {
            "record_type": "open_entry",
            "signal_status": "open",
            "state": STATE_OPEN,
            "exit_date": pd.NaT,
            "exit_price": pd.NA,
            "exit_reason": "",
            "pnl": pd.NA,
            "pnl_pct": pd.NA,
            "floating_pnl_pct": _floating_pnl_pct(position.get("entry_price"), mark_price, position.get("side")),
            "win": pd.NA,
            "holding_hours": holding_hours,
        }
    )
    return out


def _waiting_entry_snapshot(range_row: dict[str, Any], *, symbol: str, entry_mode: str) -> dict[str, Any]:
    signal_date = _coerce_naive_timestamp(range_row.get("range_start", pd.NaT))
    if pd.isna(signal_date):
        signal_date = _coerce_naive_timestamp(range_row.get("trade_session_date", pd.NaT))
    return {
        "record_type": "pending_entry",
        "signal_status": "pending",
        "state": STATE_WAITING_ENTRY,
        "symbol": symbol,
        "entry_mode": entry_mode,
        "signal_type": "waiting_entry",
        "side": "",
        "direction": "",
        "direction_filter_side": "",
        "direction_signal_date": pd.NaT,
        "direction_strategy": "",
        "direction_entry_mode": "",
        "tp_sl_source": "h1_range",
        "htf_signal_date": pd.NaT,
        "htf_entry_date": pd.NaT,
        "htf_exit_date": pd.NaT,
        "htf_tp_level": pd.NA,
        "htf_sl_level": pd.NA,
        "htf_sl_level_source": "",
        "range_session_date": range_row.get("range_session_date", pd.NaT),
        "trade_session_date": range_row.get("trade_session_date", pd.NaT),
        "signal_date": signal_date,
        "entry_date": pd.NaT,
        "entry_price": pd.NA,
        "entry_reason": "",
        "exit_date": pd.NaT,
        "exit_price": pd.NA,
        "exit_reason": "",
        "pnl": pd.NA,
        "pnl_pct": pd.NA,
        "floating_pnl_pct": pd.NA,
        "win": pd.NA,
        "range_high": range_row.get("range_high", pd.NA),
        "range_low": range_row.get("range_low", pd.NA),
        "range_width": range_row.get("range_width", pd.NA),
        "tp_level": pd.NA,
        "sl_level": pd.NA,
        "tp_sl_update_count": pd.NA,
        "tp_sl_range_session_date": range_row.get("range_session_date", pd.NaT),
        "tp_sl_trade_session_date": range_row.get("trade_session_date", pd.NaT),
        "break_level": pd.NA,
        "first_level": pd.NA,
        "first_level_date": range_row.get("range_session_date", pd.NaT),
        "holding_hours": pd.NA,
        "session_id": range_row.get("session_id", ""),
        "session_type": range_row.get("session_type", ""),
    }


def _exit_position_if_hit(position: dict[str, Any], bar: pd.Series, same_bar_exit_priority: str) -> dict[str, Any] | None:
    side = str(position["side"])
    high = float(bar["High"])
    low = float(bar["Low"])
    close = float(bar["Close"])
    tp = float(position["tp_level"])
    sl = float(position["sl_level"])

    if side == "long":
        hit_tp = high >= tp
        hit_sl = close <= sl
    else:
        hit_tp = low <= tp
        hit_sl = close >= sl

    if hit_tp and hit_sl:
        if same_bar_exit_priority == "tp_first":
            return _close_position(position, bar["Date"], tp, "TP_LEVEL")
        return _close_position(position, bar["Date"], close, "SL_LEVEL")
    if hit_tp:
        return _close_position(position, bar["Date"], tp, "TP_LEVEL")
    if hit_sl:
        return _close_position(position, bar["Date"], close, "SL_LEVEL")
    return None


def _close_position(position: dict[str, Any], exit_date: Any, exit_price: float, exit_reason: str) -> dict[str, Any]:
    entry_price = float(position["entry_price"])
    side = str(position["side"])
    exit_price = float(exit_price)
    if side == "long":
        pnl = exit_price - entry_price
        pnl_pct = (exit_price / entry_price - 1.0) * 100.0
    else:
        pnl = entry_price - exit_price
        pnl_pct = (entry_price / exit_price - 1.0) * 100.0

    out = dict(position)
    out.update(
        {
            "record_type": "trade",
            "signal_status": "closed",
            "state": _state_from_exit_reason(exit_reason),
            "exit_date": pd.Timestamp(exit_date),
            "exit_price": exit_price,
            "exit_reason": exit_reason,
            "pnl": pnl,
            "pnl_pct": pnl_pct,
            "floating_pnl_pct": pd.NA,
            "win": pnl_pct > 0,
            "holding_hours": (pd.Timestamp(exit_date) - pd.Timestamp(position["entry_date"])).total_seconds() / 3600.0,
        }
    )
    return out


def _parse_local_datetime_series(values: pd.Series, session_timezone: str) -> pd.Series:
    timezone = _get_timezone(session_timezone, "session_timezone")
    parsed = pd.to_datetime(values, errors="coerce")
    try:
        tz = parsed.dt.tz
        if tz is None:
            return parsed.dt.tz_localize(timezone, ambiguous="NaT", nonexistent="shift_forward")
        return parsed.dt.tz_convert(timezone)
    except Exception:
        parsed_utc = pd.to_datetime(values, errors="coerce", utc=True)
        return parsed_utc.dt.tz_convert(timezone)


def _parse_session_time(value: Any, field_name: str) -> int:
    text = str(value or "").strip()
    try:
        parts = text.split(":")
        if len(parts) < 2:
            raise ValueError
        hour = int(parts[0])
        minute = int(parts[1])
    except Exception as exc:
        raise ValueError(f"{field_name} must use HH:MM format.") from exc
    if not (0 <= hour <= 23 and 0 <= minute <= 59):
        raise ValueError(f"{field_name} must use a valid HH:MM time.")
    return hour * 60 + minute


def _parse_session_clock(value: Any, field_name: str) -> time:
    minutes = _parse_session_time(value, field_name)
    return time(minutes // 60, minutes % 60)


def _get_timezone(timezone_name: str, field_name: str):
    text = str(timezone_name or "").strip()
    if not text:
        raise ValueError(f"{field_name} is required.")
    timezone = tz.gettz(text)
    if timezone is None:
        raise ValueError(f"{field_name} is not a recognized timezone: {text}")
    return timezone


def _coerce_reference_date(value: Any) -> date:
    if value is None or str(value).strip() == "":
        return date.today()
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return date.today()
    return pd.Timestamp(ts).date()


def _coerce_naive_timestamp(value: Any) -> pd.Timestamp:
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return pd.NaT
    out = pd.Timestamp(ts)
    if getattr(out, "tzinfo", None) is not None:
        out = out.tz_localize(None)
    return out


def _date_bound(value: Any, *, end_of_day: bool) -> pd.Timestamp | None:
    if value is None or str(value).strip() == "":
        return None
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return None
    ts = pd.Timestamp(ts)
    if getattr(ts, "tzinfo", None) is not None:
        ts = ts.tz_localize(None)
    if end_of_day and not (ts.hour or ts.minute or ts.second or ts.microsecond or ts.nanosecond):
        ts = ts + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return ts


def _ensure_columns(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = df.copy() if df is not None else pd.DataFrame()
    for column in columns:
        if column not in out.columns:
            out[column] = pd.NA
    return out.loc[:, columns].reset_index(drop=True)
