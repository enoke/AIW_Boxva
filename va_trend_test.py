from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd

from Box.VA_detector import TurnDetector, TurnDetectorConfig


VA_TREND_STATE_BULLISH = "bullish"
VA_TREND_STATE_BEARISH = "bearish"
VA_TREND_STATE_RANGING = "ranging"
VA_TREND_STATES = (
    VA_TREND_STATE_BULLISH,
    VA_TREND_STATE_BEARISH,
    VA_TREND_STATE_RANGING,
)

VA_TREND_BAR_COLUMNS = [
    "Date",
    "Open",
    "High",
    "Low",
    "Close",
    "Volume",
    "trend_state",
    "trend_event",
    "event_level_type",
    "event_level",
    "event_level_date",
    "active_level_type",
    "active_level",
    "active_level_date",
    "latest_support",
    "latest_support_date",
    "latest_resistance",
    "latest_resistance_date",
]

VA_TREND_SEGMENT_COLUMNS = [
    "state",
    "start_date",
    "end_date",
    "bar_count",
    "start_close",
    "end_close",
    "trigger_level_type",
    "trigger_level",
    "trigger_level_date",
    "event_reason",
]

PERIOD_TF_NAMES = {
    "DK": "day",
    "WK": "week",
    "MK": "month",
}


@dataclass(frozen=True)
class VaTrendTestResult:
    bars: pd.DataFrame
    segments: pd.DataFrame
    summary: dict[str, Any]


def normalize_period(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"dk", "d", "day", "daily", "dayk", "daily_k", "日", "日k"}:
        return "DK"
    if text in {"wk", "w", "week", "weekly", "weekk", "weekly_k", "週", "周", "週k", "周k"}:
        return "WK"
    if text in {"mk", "m", "month", "monthly", "monthk", "monthly_k", "月", "月k"}:
        return "MK"
    raise ValueError("period must be DK, WK, or MK")


def run_va_trend_test(
    source_df: pd.DataFrame,
    start: Any,
    end: Any,
    period: Any = "DK",
) -> VaTrendTestResult:
    period_key = normalize_period(period)
    data = _clean_ohlcv(source_df)
    start_ts = _normalize_range_timestamp(start, field_name="start", end_of_day=False)
    end_ts = _normalize_range_timestamp(end, field_name="end", end_of_day=True)
    if start_ts > end_ts:
        raise ValueError("start must be earlier than or equal to end")
    if data.empty:
        return VaTrendTestResult(_empty_bars(), _empty_segments(), _empty_summary())

    turns = _detect_va_turns(data, period_key)
    all_bars = _calculate_trend_bars(data, turns)
    visible = all_bars[(all_bars["Date"] >= start_ts) & (all_bars["Date"] <= end_ts)].copy()
    if visible.empty:
        raise ValueError(
            f"No {period_key} data in selected range: "
            f"{start_ts:%Y-%m-%d} to {end_ts:%Y-%m-%d}"
        )
    visible = visible.reset_index(drop=True)
    segments = _build_segments(visible)
    summary = summarize_va_trend_bars(visible, segments)
    return VaTrendTestResult(
        _ensure_columns(visible, VA_TREND_BAR_COLUMNS),
        _ensure_columns(segments, VA_TREND_SEGMENT_COLUMNS),
        summary,
    )


def summarize_va_trend_bars(
    bars: pd.DataFrame,
    segments: pd.DataFrame | None = None,
) -> dict[str, Any]:
    if bars is None or bars.empty:
        return _empty_summary()
    states = bars["trend_state"].fillna("").astype(str)
    latest = bars.iloc[-1]
    return {
        "bar_count": int(len(bars)),
        "segment_count": int(len(segments)) if isinstance(segments, pd.DataFrame) else 0,
        "bullish_bar_count": int(states.eq(VA_TREND_STATE_BULLISH).sum()),
        "bearish_bar_count": int(states.eq(VA_TREND_STATE_BEARISH).sum()),
        "ranging_bar_count": int(states.eq(VA_TREND_STATE_RANGING).sum()),
        "latest_state": str(latest.get("trend_state", VA_TREND_STATE_RANGING)),
        "latest_support": latest.get("latest_support", pd.NA),
        "latest_support_date": latest.get("latest_support_date", pd.NaT),
        "latest_resistance": latest.get("latest_resistance", pd.NA),
        "latest_resistance_date": latest.get("latest_resistance_date", pd.NaT),
    }


def _clean_ohlcv(source_df: pd.DataFrame) -> pd.DataFrame:
    if source_df is None:
        raise ValueError("source_df is required")
    required = {"Date", "Open", "High", "Low", "Close"}
    missing = sorted(required - set(source_df.columns))
    if missing:
        raise ValueError(f"source data is missing required columns: {', '.join(missing)}")

    out = source_df.copy()
    out["Date"] = pd.to_datetime(out["Date"], errors="coerce")
    for column in ("Open", "High", "Low", "Close"):
        out[column] = pd.to_numeric(out[column], errors="coerce")
    if "Volume" not in out.columns:
        out["Volume"] = 0.0
    out["Volume"] = pd.to_numeric(out["Volume"], errors="coerce").fillna(0.0)
    out = out.dropna(subset=["Date", "Open", "High", "Low", "Close"])
    out = out[
        (out["Open"] != 0)
        & (out["High"] != 0)
        & (out["Low"] != 0)
        & (out["Close"] != 0)
    ]
    out = out.sort_values("Date").drop_duplicates(subset=["Date"], keep="last")
    return out.reset_index(drop=True)


def _detect_va_turns(data: pd.DataFrame, period: str) -> pd.DataFrame:
    if data.empty:
        return pd.DataFrame(columns=["turn_date", "type", "value"])
    detector = TurnDetector(TurnDetectorConfig(value_scheme="classic"))
    turns = detector.detect_from_df(data, tf_name=PERIOD_TF_NAMES[period])
    if turns.empty:
        return pd.DataFrame(columns=["turn_date", "type", "value"])
    out = turns.copy()
    out["turn_date"] = pd.to_datetime(out["turn_date"], errors="coerce")
    out["type"] = out["type"].fillna("").astype(str).str.strip().str.lower()
    out["value"] = pd.to_numeric(out["value"], errors="coerce")
    out = out[out["type"].isin(["support", "resistance"])]
    out = out.dropna(subset=["turn_date", "value"])
    return out.sort_values(["turn_date", "type"], kind="mergesort").reset_index(drop=True)


def _calculate_trend_bars(data: pd.DataFrame, turns: pd.DataFrame) -> pd.DataFrame:
    latest_support = pd.NA
    latest_support_date = pd.NaT
    latest_resistance = pd.NA
    latest_resistance_date = pd.NaT
    active_level = pd.NA
    active_level_type = ""
    active_level_date = pd.NaT
    state = VA_TREND_STATE_RANGING
    turn_index = 0
    rows: list[dict[str, Any]] = []

    for _, bar in data.iterrows():
        bar_date = pd.Timestamp(bar["Date"])
        while turn_index < len(turns):
            turn = turns.iloc[turn_index]
            turn_date = pd.to_datetime(turn.get("turn_date"), errors="coerce")
            if pd.isna(turn_date) or pd.Timestamp(turn_date) >= bar_date:
                break
            level_type = str(turn.get("type", "")).strip().lower()
            level = pd.to_numeric(turn.get("value"), errors="coerce")
            if pd.notna(level):
                if level_type == "support":
                    latest_support = float(level)
                    latest_support_date = pd.Timestamp(turn_date)
                elif level_type == "resistance":
                    latest_resistance = float(level)
                    latest_resistance_date = pd.Timestamp(turn_date)
            turn_index += 1

        close = float(bar["Close"])
        event_reason = ""
        event_level = pd.NA
        event_level_type = ""
        event_level_date = pd.NaT

        if state == VA_TREND_STATE_BULLISH:
            if pd.notna(active_level) and close <= float(active_level):
                event_reason = "returned_below_resistance"
                event_level = active_level
                event_level_type = active_level_type
                event_level_date = active_level_date
                state = VA_TREND_STATE_RANGING
                active_level = pd.NA
                active_level_type = ""
                active_level_date = pd.NaT
        elif state == VA_TREND_STATE_BEARISH:
            if pd.notna(active_level) and close >= float(active_level):
                event_reason = "returned_above_support"
                event_level = active_level
                event_level_type = active_level_type
                event_level_date = active_level_date
                state = VA_TREND_STATE_RANGING
                active_level = pd.NA
                active_level_type = ""
                active_level_date = pd.NaT
        else:
            bullish_break = pd.notna(latest_resistance) and close > float(latest_resistance)
            bearish_break = pd.notna(latest_support) and close < float(latest_support)
            if bullish_break and bearish_break:
                event_reason = "conflict_breakout_breakdown"
            elif bullish_break:
                state = VA_TREND_STATE_BULLISH
                active_level = float(latest_resistance)
                active_level_type = "resistance"
                active_level_date = latest_resistance_date
                event_reason = "close_above_resistance"
                event_level = active_level
                event_level_type = active_level_type
                event_level_date = active_level_date
            elif bearish_break:
                state = VA_TREND_STATE_BEARISH
                active_level = float(latest_support)
                active_level_type = "support"
                active_level_date = latest_support_date
                event_reason = "close_below_support"
                event_level = active_level
                event_level_type = active_level_type
                event_level_date = active_level_date

        rows.append(
            {
                "Date": bar_date,
                "Open": float(bar["Open"]),
                "High": float(bar["High"]),
                "Low": float(bar["Low"]),
                "Close": close,
                "Volume": float(bar["Volume"]),
                "trend_state": state,
                "trend_event": event_reason,
                "event_level_type": event_level_type,
                "event_level": event_level,
                "event_level_date": event_level_date,
                "active_level_type": active_level_type,
                "active_level": active_level,
                "active_level_date": active_level_date,
                "latest_support": latest_support,
                "latest_support_date": latest_support_date,
                "latest_resistance": latest_resistance,
                "latest_resistance_date": latest_resistance_date,
            }
        )

    return _ensure_columns(pd.DataFrame(rows), VA_TREND_BAR_COLUMNS)


def _build_segments(bars: pd.DataFrame) -> pd.DataFrame:
    if bars is None or bars.empty:
        return _empty_segments()

    rows: list[dict[str, Any]] = []
    current_state = None
    start_index = 0
    for index, state in enumerate(bars["trend_state"].fillna(VA_TREND_STATE_RANGING).astype(str)):
        if current_state is None:
            current_state = state
            start_index = index
            continue
        if state != current_state:
            rows.append(_segment_row(bars.iloc[start_index:index], current_state))
            current_state = state
            start_index = index
    rows.append(_segment_row(bars.iloc[start_index:], str(current_state or VA_TREND_STATE_RANGING)))
    return _ensure_columns(pd.DataFrame(rows), VA_TREND_SEGMENT_COLUMNS)


def _segment_row(segment: pd.DataFrame, state: str) -> dict[str, Any]:
    first = segment.iloc[0]
    last = segment.iloc[-1]
    trigger = _segment_trigger_row(segment, state)
    event_reason = str(trigger.get("trend_event", "") or "")
    trigger_level = trigger.get("event_level", pd.NA)
    trigger_level_type = str(trigger.get("event_level_type", "") or "")
    trigger_level_date = trigger.get("event_level_date", pd.NaT)
    if not event_reason:
        event_reason = f"continued_{state}" if state != VA_TREND_STATE_RANGING else "initial_ranging"
    if pd.isna(trigger_level) and state in {VA_TREND_STATE_BULLISH, VA_TREND_STATE_BEARISH}:
        trigger_level = first.get("active_level", pd.NA)
        trigger_level_type = str(first.get("active_level_type", "") or "")
        trigger_level_date = first.get("active_level_date", pd.NaT)
    return {
        "state": state,
        "start_date": first.get("Date", pd.NaT),
        "end_date": last.get("Date", pd.NaT),
        "bar_count": int(len(segment)),
        "start_close": first.get("Close", pd.NA),
        "end_close": last.get("Close", pd.NA),
        "trigger_level_type": trigger_level_type,
        "trigger_level": trigger_level,
        "trigger_level_date": trigger_level_date,
        "event_reason": event_reason,
    }


def _segment_trigger_row(segment: pd.DataFrame, state: str) -> pd.Series:
    if "trend_event" in segment:
        event_rows = segment[segment["trend_event"].fillna("").astype(str).str.strip().ne("")]
        if not event_rows.empty:
            return event_rows.iloc[0]
    return segment.iloc[0]


def _normalize_range_timestamp(value: Any, *, field_name: str, end_of_day: bool) -> pd.Timestamp:
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        raise ValueError(f"{field_name} is not a valid timestamp")
    timestamp = pd.Timestamp(timestamp)
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_localize(None)
    if end_of_day and timestamp == timestamp.normalize():
        timestamp = timestamp + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return timestamp


def _ensure_columns(frame: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = frame.copy()
    for column in columns:
        if column not in out.columns:
            out[column] = pd.NA
    return out[columns].copy()


def _empty_bars() -> pd.DataFrame:
    return pd.DataFrame(columns=VA_TREND_BAR_COLUMNS)


def _empty_segments() -> pd.DataFrame:
    return pd.DataFrame(columns=VA_TREND_SEGMENT_COLUMNS)


def _empty_summary() -> dict[str, Any]:
    return {
        "bar_count": 0,
        "segment_count": 0,
        "bullish_bar_count": 0,
        "bearish_bar_count": 0,
        "ranging_bar_count": 0,
        "latest_state": VA_TREND_STATE_RANGING,
        "latest_support": pd.NA,
        "latest_support_date": pd.NaT,
        "latest_resistance": pd.NA,
        "latest_resistance_date": pd.NaT,
    }
