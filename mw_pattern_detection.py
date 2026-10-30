from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Any

import numpy as np
import pandas as pd

from Box.VA_detector import TurnDetector, TurnDetectorConfig


OHLCV_COLUMNS = ["Date", "Open", "High", "Low", "Close", "Volume"]
TURN_COLUMNS = ["tf", "type", "turn_date", "value", "c1_date", "c2_date"]
PATTERN_COLUMNS = [
    "pattern_id", "pattern_type", "period", "first_date", "first_value",
    "neckline_date", "neckline", "second_date", "second_value", "gap_bars",
    "difference_pct", "depth_pct", "candidate_date", "confirmation_date",
    "confirmation_close", "status", "terminal_date",
]
STATUS_LABELS = {
    "candidate": "候選", "confirmed": "已確認", "invalidated": "失效", "expired": "逾期",
}
TYPE_LABELS = {"M": "M頭", "W": "W底"}
PERIOD_LABELS = {"DK": "日線", "WK": "週線"}


@dataclass(frozen=True)
class MwPatternConfig:
    max_difference_pct: float = 3.0
    min_depth_pct: float = 1.0
    min_gap_bars: int = 3
    max_gap_bars: int = 60
    confirmation_wait_bars: int = 20

    @classmethod
    def for_period(cls, period: Any) -> MwPatternConfig:
        if normalize_period(period) == "WK":
            return cls(min_depth_pct=3.0, min_gap_bars=2, max_gap_bars=26, confirmation_wait_bars=12)
        return cls()


@dataclass(frozen=True)
class MwPatternResult:
    # bars includes pre-start context needed to draw any selected cross-boundary pattern.
    bars: pd.DataFrame
    turns: pd.DataFrame
    patterns: pd.DataFrame
    summary: dict[str, Any]


def normalize_period(value: Any) -> str:
    text = str(value or "").strip().upper()
    if text in {"DK", "D", "DAY", "DAILY", "日線", "日K"}:
        return "DK"
    if text in {"WK", "W", "WEEK", "WEEKLY", "週線", "周線", "週K", "周K"}:
        return "WK"
    raise ValueError("週期必須為日線（DK）或週線（WK）")


def validate_config(config: MwPatternConfig) -> MwPatternConfig:
    for field in ("max_difference_pct", "min_depth_pct"):
        number = float(getattr(config, field))
        if not math.isfinite(number) or number < 0:
            raise ValueError(f"{field} 必須為有限的非負數")
    for field in ("min_gap_bars", "max_gap_bars", "confirmation_wait_bars"):
        number = float(getattr(config, field))
        if not math.isfinite(number) or not number.is_integer() or number < 0:
            raise ValueError(f"{field} 必須為非負整數")
    if config.min_gap_bars < 2 or config.max_gap_bars < config.min_gap_bars:
        raise ValueError("兩端最小間隔須至少 2 根，最大間隔須不小於最小間隔")
    return MwPatternConfig(
        max_difference_pct=float(config.max_difference_pct), min_depth_pct=float(config.min_depth_pct),
        min_gap_bars=int(config.min_gap_bars), max_gap_bars=int(config.max_gap_bars),
        confirmation_wait_bars=int(config.confirmation_wait_bars),
    )


def _timestamp(value: Any, field: str) -> pd.Timestamp:
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        raise ValueError(f"{field} 日期無效")
    ts = pd.Timestamp(ts)
    return ts.tz_localize(None) if ts.tzinfo is not None else ts


def _current_week_start() -> pd.Timestamp:
    today = pd.Timestamp.now(tz="Asia/Taipei").tz_localize(None).normalize()
    return today - pd.Timedelta(days=today.weekday())


def _clean_ohlcv(source_df: pd.DataFrame) -> pd.DataFrame:
    if source_df is None:
        raise ValueError("缺少 OHLCV 資料")
    missing = sorted(set(OHLCV_COLUMNS[:-1]) - set(source_df.columns))
    if missing:
        raise ValueError(f"缺少必要欄位：{', '.join(missing)}")
    data = source_df.copy()
    data["Date"] = data["Date"].map(
        lambda value: pd.to_datetime(value, errors="coerce")
    ).map(lambda ts: ts.tz_localize(None) if pd.notna(ts) and ts.tzinfo is not None else ts)
    data["Date"] = pd.to_datetime(data["Date"])
    for column in OHLCV_COLUMNS[1:]:
        data[column] = pd.to_numeric(data[column], errors="coerce") if column in data else 0.0
    data["Volume"] = data["Volume"].replace([np.inf, -np.inf], np.nan).fillna(0.0)
    data = data.dropna(subset=OHLCV_COLUMNS[:-1])
    prices = data[["Open", "High", "Low", "Close"]]
    data = data[np.isfinite(prices).all(axis=1) & prices.gt(0).all(axis=1)]
    return data.sort_values("Date", kind="stable").drop_duplicates("Date", keep="last")[OHLCV_COLUMNS].reset_index(drop=True)


def run_mw_pattern_detection(
    source_df: pd.DataFrame,
    start: Any,
    end: Any,
    period: Any = "DK",
    config: MwPatternConfig | None = None,
) -> MwPatternResult:
    """Detect adjacent classic VA triples using only data available through end.

    Percent parameters use percentage points (3 means 3%). The candidate bar is
    wait age zero, so wait=20 permits confirmation through the twentieth next bar.
    Weekly files use W-FRI labels; the current Taipei calendar week is excluded.
    """
    period = normalize_period(period)
    cfg = validate_config(config or MwPatternConfig.for_period(period))
    start_ts = _timestamp(start, "開始")
    end_ts = _timestamp(end, "結束")
    if isinstance(end, str) and not any(token in end for token in ("T", " ", ":")):
        end_ts = end_ts.normalize() + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    if start_ts > end_ts:
        raise ValueError("開始日期不可晚於結束日期")
    data = _clean_ohlcv(source_df)
    data = data[data["Date"] <= end_ts]
    excluded_week_bars = 0
    if period == "WK":
        incomplete = data["Date"] >= _current_week_start()
        excluded_week_bars = int(incomplete.sum())
        data = data[~incomplete]
    data = data.reset_index(drop=True)
    turns = TurnDetector(TurnDetectorConfig(value_scheme="classic")).detect_from_df(
        data, tf_name="day" if period == "DK" else "week"
    ).reindex(columns=TURN_COLUMNS)
    for column in ("turn_date", "c1_date", "c2_date"):
        turns[column] = pd.to_datetime(turns[column])
    rows: list[dict[str, Any]] = []
    positions = {pd.Timestamp(dt): i for i, dt in enumerate(data["Date"])}
    dates = data["Date"].tolist()
    closes = data["Close"].to_numpy(dtype=float)
    events = turns.to_dict("records")
    for i in range(2, len(events)):
        first, middle, second = events[i - 2 : i + 1]
        types = (first["type"], middle["type"], second["type"])
        if types == ("resistance", "support", "resistance"):
            kind = "M"
        elif types == ("support", "resistance", "support"):
            kind = "W"
        else:
            continue
        a, neck, b = float(first["value"]), float(middle["value"]), float(second["value"])
        if (kind == "M" and neck >= min(a, b)) or (kind == "W" and neck <= max(a, b)):
            continue
        first_index = positions[pd.Timestamp(first["turn_date"])]
        candidate_index = positions[pd.Timestamp(second["turn_date"])]
        gap = candidate_index - first_index
        difference = abs(a - b) / ((a + b) / 2.0) * 100.0
        depth = min(abs(a - neck), abs(b - neck)) / neck * 100.0
        if not cfg.min_gap_bars <= gap <= cfg.max_gap_bars:
            continue
        if difference > cfg.max_difference_pct + 1e-10 or depth + 1e-10 < cfg.min_depth_pct:
            continue
        row = {
            "pattern_id": f"{period}_{kind}_{first['turn_date']:%Y%m%d}_{middle['turn_date']:%Y%m%d}_{second['turn_date']:%Y%m%d}",
            "pattern_type": kind, "period": period,
            "first_date": first["turn_date"], "first_value": a,
            "neckline_date": middle["turn_date"], "neckline": neck,
            "second_date": second["turn_date"], "second_value": b,
            "gap_bars": gap, "difference_pct": difference, "depth_pct": depth,
            "candidate_date": second["turn_date"], "confirmation_date": pd.NaT,
            "confirmation_close": np.nan, "status": "candidate", "terminal_date": pd.NaT,
        }
        for j in range(candidate_index, len(data)):
            if j - candidate_index > cfg.confirmation_wait_bars:
                row.update(status="expired", terminal_date=dates[j])
                break
            close = closes[j]
            confirmed = close < neck if kind == "M" else close > neck
            invalidated = close > max(a, b) if kind == "M" else close < min(a, b)
            if confirmed:
                row.update(status="confirmed", confirmation_date=dates[j], confirmation_close=close, terminal_date=dates[j])
                break
            if invalidated:
                row.update(status="invalidated", terminal_date=dates[j])
                break
        if start_ts <= row["candidate_date"] <= end_ts or (
            pd.notna(row["confirmation_date"]) and start_ts <= row["confirmation_date"] <= end_ts
        ):
            rows.append(row)

    patterns = pd.DataFrame(rows, columns=PATTERN_COLUMNS)
    context_start = min(start_ts, patterns["first_date"].min()) if rows else start_ts
    bars = data[data["Date"] >= context_start].reset_index(drop=True)
    turns = turns[turns["turn_date"] >= context_start].reset_index(drop=True)
    summary = {
        "bar_count": int(data["Date"].ge(start_ts).sum()),
        "context_bar_count": int(len(bars)), "pattern_count": len(patterns),
        "m_count": int(patterns["pattern_type"].eq("M").sum()),
        "w_count": int(patterns["pattern_type"].eq("W").sum()),
        "excluded_week_bars": excluded_week_bars,
        **{f"{status}_count": int(patterns["status"].eq(status).sum()) for status in STATUS_LABELS},
    }
    return MwPatternResult(bars, turns, patterns, summary)
