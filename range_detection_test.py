from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import numpy as np
import pandas as pd


RANGE_BIAS_ACCUMULATION = "accumulation"
RANGE_BIAS_DISTRIBUTION = "distribution"
RANGE_BIAS_NEUTRAL = "neutral"

RANGE_BREAKOUT_UP = "up"
RANGE_BREAKOUT_DOWN = "down"
RANGE_BREAKOUT_NONE = "none"

RANGE_DETECTION_RANGE_COLUMNS = [
    "range_id",
    "start_date",
    "end_date",
    "bar_count",
    "range_high",
    "range_low",
    "range_width",
    "width_pct",
    "width_atr",
    "avg_adx",
    "last_adx",
    "top_touch_count",
    "bottom_touch_count",
    "volume_sum",
    "obv_change",
    "bias",
    "breakout_direction",
    "breakout_date",
    "breakout_close",
    "score",
]

RANGE_DETECTION_BAR_COLUMNS = [
    "Date",
    "Open",
    "High",
    "Low",
    "Close",
    "Volume",
    "ATR",
    "ADX",
    "OBV",
    "range_candidate",
    "range_id",
]


@dataclass(frozen=True)
class RangeDetectionConfig:
    window_bars: int = 40
    atr_period: int = 14
    adx_period: int = 14
    max_width_atr: float = 5.0
    max_width_pct: float = 15.0
    max_adx: float = 22.0
    min_edge_touches: int = 2
    edge_tolerance_atr: float = 0.35
    breakout_lookahead_bars: int = 10


@dataclass(frozen=True)
class RangeDetectionResult:
    bars: pd.DataFrame
    ranges: pd.DataFrame
    summary: dict[str, Any]


def run_range_detection_test(
    source_df: pd.DataFrame,
    start: Any,
    end: Any,
    config: RangeDetectionConfig | None = None,
) -> RangeDetectionResult:
    cfg = _validate_config(config or RangeDetectionConfig())
    data = _clean_ohlcv(source_df)
    start_ts = _normalize_range_timestamp(start, field_name="start", end_of_day=False)
    end_ts = _normalize_range_timestamp(end, field_name="end", end_of_day=True)
    if start_ts > end_ts:
        raise ValueError("start must be earlier than or equal to end")
    if data.empty:
        return RangeDetectionResult(_empty_bars(), _empty_ranges(), _empty_summary())

    data = _add_indicators(data, cfg)
    visible = data[(data["Date"] >= start_ts) & (data["Date"] <= end_ts)].copy().reset_index(drop=True)
    if visible.empty:
        raise ValueError(f"No DK data in selected range: {start_ts:%Y-%m-%d} to {end_ts:%Y-%m-%d}")

    candidate_metrics = _find_candidate_windows(visible, cfg)
    ranges = _merge_candidate_windows(visible, candidate_metrics, cfg)
    bars = _assign_range_ids(visible, ranges)
    summary = summarize_range_detection(bars, ranges)
    return RangeDetectionResult(
        _ensure_columns(bars, RANGE_DETECTION_BAR_COLUMNS),
        _ensure_columns(ranges, RANGE_DETECTION_RANGE_COLUMNS),
        summary,
    )


def summarize_range_detection(bars: pd.DataFrame, ranges: pd.DataFrame | None = None) -> dict[str, Any]:
    if bars is None or bars.empty:
        return _empty_summary()
    ranges = ranges if isinstance(ranges, pd.DataFrame) else _empty_ranges()
    bias = ranges["bias"].fillna("").astype(str) if "bias" in ranges.columns else pd.Series(dtype=str)
    latest = ranges.iloc[-1] if not ranges.empty else {}
    score_values = pd.to_numeric(ranges.get("score", pd.Series(dtype=float)), errors="coerce").dropna()
    return {
        "bar_count": int(len(bars)),
        "range_count": int(len(ranges)),
        "accumulation_count": int(bias.eq(RANGE_BIAS_ACCUMULATION).sum()),
        "distribution_count": int(bias.eq(RANGE_BIAS_DISTRIBUTION).sum()),
        "neutral_count": int(bias.eq(RANGE_BIAS_NEUTRAL).sum()),
        "latest_range_id": str(latest.get("range_id", "")) if len(ranges) else "",
        "latest_bias": str(latest.get("bias", "")) if len(ranges) else "",
        "latest_breakout_direction": str(latest.get("breakout_direction", "")) if len(ranges) else "",
        "average_score": float(score_values.mean()) if not score_values.empty else 0.0,
    }


def _validate_config(cfg: RangeDetectionConfig) -> RangeDetectionConfig:
    if int(cfg.window_bars) < 5:
        raise ValueError("window_bars must be at least 5")
    if int(cfg.atr_period) < 2:
        raise ValueError("atr_period must be at least 2")
    if int(cfg.adx_period) < 2:
        raise ValueError("adx_period must be at least 2")
    if float(cfg.max_width_atr) <= 0:
        raise ValueError("max_width_atr must be greater than 0")
    if float(cfg.max_width_pct) <= 0:
        raise ValueError("max_width_pct must be greater than 0")
    if float(cfg.max_adx) <= 0:
        raise ValueError("max_adx must be greater than 0")
    if int(cfg.min_edge_touches) < 1:
        raise ValueError("min_edge_touches must be at least 1")
    if float(cfg.edge_tolerance_atr) < 0:
        raise ValueError("edge_tolerance_atr must be greater than or equal to 0")
    if int(cfg.breakout_lookahead_bars) < 0:
        raise ValueError("breakout_lookahead_bars must be greater than or equal to 0")
    return RangeDetectionConfig(
        window_bars=int(cfg.window_bars),
        atr_period=int(cfg.atr_period),
        adx_period=int(cfg.adx_period),
        max_width_atr=float(cfg.max_width_atr),
        max_width_pct=float(cfg.max_width_pct),
        max_adx=float(cfg.max_adx),
        min_edge_touches=int(cfg.min_edge_touches),
        edge_tolerance_atr=float(cfg.edge_tolerance_atr),
        breakout_lookahead_bars=int(cfg.breakout_lookahead_bars),
    )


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


def _normalize_range_timestamp(value: Any, *, field_name: str, end_of_day: bool = False) -> pd.Timestamp:
    raw = str(value).strip()
    ts = pd.to_datetime(raw, errors="coerce")
    if pd.isna(ts):
        raise ValueError(f"Invalid {field_name} date: {value}. Use a date like 2024-01-31.")
    ts = pd.Timestamp(ts)
    if ts.tzinfo is not None:
        ts = ts.tz_localize(None)
    has_time = any(token in raw for token in (" ", "T", ":"))
    if end_of_day and not has_time:
        ts = ts + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return ts


def _add_indicators(data: pd.DataFrame, cfg: RangeDetectionConfig) -> pd.DataFrame:
    out = data.copy()
    high = pd.to_numeric(out["High"], errors="coerce")
    low = pd.to_numeric(out["Low"], errors="coerce")
    close = pd.to_numeric(out["Close"], errors="coerce")
    prev_close = close.shift(1)

    true_range = pd.concat(
        [
            high - low,
            (high - prev_close).abs(),
            (low - prev_close).abs(),
        ],
        axis=1,
    ).max(axis=1)
    out["ATR"] = _wilder_average(true_range, cfg.atr_period)

    high_diff = high.diff()
    low_diff = low.shift(1) - low
    plus_dm = high_diff.where((high_diff > low_diff) & (high_diff > 0), 0.0)
    minus_dm = low_diff.where((low_diff > high_diff) & (low_diff > 0), 0.0)
    plus_di = 100.0 * _wilder_average(plus_dm, cfg.adx_period) / out["ATR"]
    minus_di = 100.0 * _wilder_average(minus_dm, cfg.adx_period) / out["ATR"]
    dx_denominator = plus_di + minus_di
    dx = (100.0 * (plus_di - minus_di).abs() / dx_denominator.replace(0, np.nan)).replace([np.inf, -np.inf], np.nan)
    out["ADX"] = _wilder_average(dx, cfg.adx_period)

    direction = np.sign(close.diff().fillna(0.0))
    out["OBV"] = (pd.to_numeric(out["Volume"], errors="coerce").fillna(0.0) * direction).cumsum()
    out["range_candidate"] = False
    out["range_id"] = ""
    return out


def _wilder_average(values: pd.Series, period: int) -> pd.Series:
    return pd.to_numeric(values, errors="coerce").ewm(
        alpha=1.0 / float(period),
        adjust=False,
        min_periods=period,
    ).mean()


def _find_candidate_windows(data: pd.DataFrame, cfg: RangeDetectionConfig) -> list[dict[str, Any]]:
    metrics: list[dict[str, Any]] = []
    if len(data) < cfg.window_bars:
        return metrics

    for end_idx in range(cfg.window_bars - 1, len(data)):
        start_idx = end_idx - cfg.window_bars + 1
        window = data.iloc[start_idx : end_idx + 1]
        previous = data.iloc[start_idx:end_idx]
        close = pd.to_numeric(window["Close"], errors="coerce")
        high = pd.to_numeric(window["High"], errors="coerce")
        low = pd.to_numeric(window["Low"], errors="coerce")
        atr = pd.to_numeric(window["ATR"], errors="coerce")
        adx = pd.to_numeric(window["ADX"], errors="coerce")
        last_close = close.iloc[-1]
        avg_atr = atr.dropna().mean()
        last_adx = adx.iloc[-1]
        if pd.isna(last_close) or pd.isna(avg_atr) or avg_atr <= 0 or pd.isna(last_adx):
            continue

        if not previous.empty:
            previous_high = pd.to_numeric(previous["High"], errors="coerce").max()
            previous_low = pd.to_numeric(previous["Low"], errors="coerce").min()
            if pd.notna(previous_high) and float(last_close) > float(previous_high):
                continue
            if pd.notna(previous_low) and float(last_close) < float(previous_low):
                continue

        range_high = float(high.max())
        range_low = float(low.min())
        range_width = range_high - range_low
        if range_width <= 0 or float(last_close) == 0:
            continue
        width_pct = range_width / abs(float(last_close)) * 100.0
        width_atr = range_width / float(avg_atr)
        tolerance = float(avg_atr) * cfg.edge_tolerance_atr
        top_touches = int((high >= range_high - tolerance).sum())
        bottom_touches = int((low <= range_low + tolerance).sum())

        if width_atr > cfg.max_width_atr:
            continue
        if width_pct > cfg.max_width_pct:
            continue
        if float(last_adx) > cfg.max_adx:
            continue
        if top_touches < cfg.min_edge_touches or bottom_touches < cfg.min_edge_touches:
            continue

        metrics.append(
            {
                "start_idx": start_idx,
                "end_idx": end_idx,
                "range_high": range_high,
                "range_low": range_low,
                "range_width": range_width,
                "width_pct": width_pct,
                "width_atr": width_atr,
                "avg_adx": float(adx.dropna().mean()) if adx.notna().any() else np.nan,
                "last_adx": float(last_adx),
                "top_touch_count": top_touches,
                "bottom_touch_count": bottom_touches,
            }
        )
    return metrics


def _merge_candidate_windows(
    data: pd.DataFrame,
    candidates: list[dict[str, Any]],
    cfg: RangeDetectionConfig,
) -> pd.DataFrame:
    if not candidates:
        return _empty_ranges()
    ranges: list[dict[str, Any]] = []
    run_start = candidates[0]
    run_end = candidates[0]
    previous_end_idx = int(candidates[0]["end_idx"])

    for candidate in candidates[1:]:
        end_idx = int(candidate["end_idx"])
        if end_idx == previous_end_idx + 1:
            run_end = candidate
        else:
            ranges.append(_build_range_row(data, run_start, run_end, cfg, len(ranges) + 1))
            run_start = candidate
            run_end = candidate
        previous_end_idx = end_idx
    ranges.append(_build_range_row(data, run_start, run_end, cfg, len(ranges) + 1))
    return pd.DataFrame(ranges, columns=RANGE_DETECTION_RANGE_COLUMNS)


def _build_range_row(
    data: pd.DataFrame,
    first_candidate: dict[str, Any],
    last_candidate: dict[str, Any],
    cfg: RangeDetectionConfig,
    range_number: int,
) -> dict[str, Any]:
    start_idx = int(first_candidate["start_idx"])
    end_idx = int(last_candidate["end_idx"])
    bars = data.iloc[start_idx : end_idx + 1].copy()
    high = pd.to_numeric(bars["High"], errors="coerce")
    low = pd.to_numeric(bars["Low"], errors="coerce")
    close = pd.to_numeric(bars["Close"], errors="coerce")
    atr = pd.to_numeric(bars["ATR"], errors="coerce")
    adx = pd.to_numeric(bars["ADX"], errors="coerce")
    volume = pd.to_numeric(bars["Volume"], errors="coerce").fillna(0.0)
    obv = pd.to_numeric(bars["OBV"], errors="coerce")

    range_high = float(high.max())
    range_low = float(low.min())
    range_width = range_high - range_low
    last_close = float(close.iloc[-1])
    avg_atr = float(atr.dropna().mean()) if atr.notna().any() else np.nan
    width_pct = range_width / abs(last_close) * 100.0 if last_close else np.nan
    width_atr = range_width / avg_atr if avg_atr and not np.isnan(avg_atr) else np.nan
    avg_adx = float(adx.dropna().mean()) if adx.notna().any() else np.nan
    last_adx = float(adx.dropna().iloc[-1]) if adx.notna().any() else np.nan
    tolerance = (avg_atr if not np.isnan(avg_atr) else 0.0) * cfg.edge_tolerance_atr
    top_touches = int((high >= range_high - tolerance).sum())
    bottom_touches = int((low <= range_low + tolerance).sum())
    obv_change = float(obv.iloc[-1] - obv.iloc[0]) if len(obv) else 0.0
    price_change = float(close.iloc[-1] - close.iloc[0]) if len(close) else 0.0
    bias = _classify_bias(obv_change, price_change, range_width)
    breakout_direction, breakout_date, breakout_close = _find_breakout(data, end_idx, range_high, range_low, cfg)
    score = _range_quality_score(
        width_pct=width_pct,
        width_atr=width_atr,
        last_adx=last_adx,
        top_touches=top_touches,
        bottom_touches=bottom_touches,
        bar_count=len(bars),
        cfg=cfg,
    )
    return {
        "range_id": f"R{range_number:03d}",
        "start_date": pd.Timestamp(bars["Date"].iloc[0]),
        "end_date": pd.Timestamp(bars["Date"].iloc[-1]),
        "bar_count": int(len(bars)),
        "range_high": range_high,
        "range_low": range_low,
        "range_width": range_width,
        "width_pct": width_pct,
        "width_atr": width_atr,
        "avg_adx": avg_adx,
        "last_adx": last_adx,
        "top_touch_count": top_touches,
        "bottom_touch_count": bottom_touches,
        "volume_sum": float(volume.sum()),
        "obv_change": obv_change,
        "bias": bias,
        "breakout_direction": breakout_direction,
        "breakout_date": breakout_date,
        "breakout_close": breakout_close,
        "score": score,
    }


def _classify_bias(obv_change: float, price_change: float, range_width: float) -> str:
    contradiction_limit = max(abs(float(range_width)) * 0.25, 1e-9)
    if obv_change > 0 and price_change >= -contradiction_limit:
        return RANGE_BIAS_ACCUMULATION
    if obv_change < 0 and price_change <= contradiction_limit:
        return RANGE_BIAS_DISTRIBUTION
    return RANGE_BIAS_NEUTRAL


def _find_breakout(
    data: pd.DataFrame,
    range_end_idx: int,
    range_high: float,
    range_low: float,
    cfg: RangeDetectionConfig,
) -> tuple[str, Any, Any]:
    if cfg.breakout_lookahead_bars <= 0:
        return RANGE_BREAKOUT_NONE, pd.NaT, pd.NA
    start = int(range_end_idx) + 1
    stop = min(len(data), start + int(cfg.breakout_lookahead_bars))
    if start >= stop:
        return RANGE_BREAKOUT_NONE, pd.NaT, pd.NA
    future = data.iloc[start:stop]
    for _, row in future.iterrows():
        close = pd.to_numeric(row.get("Close"), errors="coerce")
        if pd.isna(close):
            continue
        if float(close) > float(range_high):
            return RANGE_BREAKOUT_UP, pd.Timestamp(row["Date"]), float(close)
        if float(close) < float(range_low):
            return RANGE_BREAKOUT_DOWN, pd.Timestamp(row["Date"]), float(close)
    return RANGE_BREAKOUT_NONE, pd.NaT, pd.NA


def _range_quality_score(
    *,
    width_pct: float,
    width_atr: float,
    last_adx: float,
    top_touches: int,
    bottom_touches: int,
    bar_count: int,
    cfg: RangeDetectionConfig,
) -> float:
    width_pct_score = 1.0 - min(max(float(width_pct) / cfg.max_width_pct, 0.0), 1.0)
    width_atr_score = 1.0 - min(max(float(width_atr) / cfg.max_width_atr, 0.0), 1.0)
    width_score = min(width_pct_score, width_atr_score)
    adx_score = 1.0 - min(max(float(last_adx) / cfg.max_adx, 0.0), 1.0)
    touch_score = min(min(top_touches, bottom_touches) / max(float(cfg.min_edge_touches) * 2.0, 1.0), 1.0)
    duration_score = min(float(bar_count) / max(float(cfg.window_bars) * 2.0, 1.0), 1.0)
    score = 100.0 * (
        width_score * 0.35
        + adx_score * 0.30
        + touch_score * 0.25
        + duration_score * 0.10
    )
    return round(float(max(0.0, min(100.0, score))), 2)


def _assign_range_ids(bars: pd.DataFrame, ranges: pd.DataFrame) -> pd.DataFrame:
    out = bars.copy()
    out["range_candidate"] = False
    out["range_id"] = ""
    if ranges.empty:
        return out
    dates = pd.to_datetime(out["Date"], errors="coerce")
    for _, row in ranges.iterrows():
        start = pd.to_datetime(row.get("start_date"), errors="coerce")
        end = pd.to_datetime(row.get("end_date"), errors="coerce")
        range_id = str(row.get("range_id", ""))
        if pd.isna(start) or pd.isna(end) or not range_id:
            continue
        mask = (dates >= pd.Timestamp(start)) & (dates <= pd.Timestamp(end))
        out.loc[mask, "range_candidate"] = True
        out.loc[mask & out["range_id"].eq(""), "range_id"] = range_id
    return out


def _ensure_columns(df: pd.DataFrame, columns: list[str]) -> pd.DataFrame:
    out = df.copy() if isinstance(df, pd.DataFrame) else pd.DataFrame()
    for column in columns:
        if column not in out.columns:
            out[column] = pd.NA
    return out.loc[:, columns].reset_index(drop=True)


def _empty_bars() -> pd.DataFrame:
    return pd.DataFrame(columns=RANGE_DETECTION_BAR_COLUMNS)


def _empty_ranges() -> pd.DataFrame:
    return pd.DataFrame(columns=RANGE_DETECTION_RANGE_COLUMNS)


def _empty_summary() -> dict[str, Any]:
    return {
        "bar_count": 0,
        "range_count": 0,
        "accumulation_count": 0,
        "distribution_count": 0,
        "neutral_count": 0,
        "latest_range_id": "",
        "latest_bias": "",
        "latest_breakout_direction": "",
        "average_score": 0.0,
    }
