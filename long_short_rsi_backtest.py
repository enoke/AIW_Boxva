from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


LONG_SHORT_RSI_TRADE_COLUMNS = [
    "side",
    "trend_period",
    "ma_window",
    "trend_date",
    "trend_close",
    "trend_ma",
    "entry_signal_time",
    "entry_date",
    "entry_price",
    "entry_rsi5",
    "entry_rsi10",
    "exit_signal_time",
    "exit_date",
    "exit_price",
    "exit_rsi5",
    "exit_rsi10",
    "exit_reason",
    "holding_days",
    "pnl",
    "pnl_pct",
]

LONG_SHORT_RSI_SIDE_LONG = "long"
LONG_SHORT_RSI_SIDE_SHORT = "short"
LONG_SHORT_RSI_EXIT_CROSS = "rsi_cross"
LONG_SHORT_RSI_EXIT_END_OF_RANGE = "end_of_range"
LONG_SHORT_RSI_EXIT_TAKE_PROFIT = "take_profit"
LONG_SHORT_RSI_DEFAULT_SHORT_FAST_PERIOD = 5
LONG_SHORT_RSI_DEFAULT_SHORT_SLOW_PERIOD = 10


@dataclass(frozen=True)
class LongShortRsiBacktestResult:
    bars: pd.DataFrame
    long_bars: pd.DataFrame
    trades: pd.DataFrame
    summary: dict[str, float | int]


def normalize_long_period(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"wk", "w", "week", "weekly", "weeks", "weekly_ma", "週", "周", "週線", "周線"}:
        return "WK"
    if text in {"mk", "m", "month", "monthly", "months", "monthly_ma", "月", "月線"}:
        return "MK"
    raise ValueError("long_period must be WK or MK")


def calculate_wilder_rsi(close: pd.Series, period: int) -> pd.Series:
    values = pd.to_numeric(close, errors="coerce")
    delta = values.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / int(period), adjust=False, min_periods=int(period)).mean()
    avg_loss = loss.ewm(alpha=1 / int(period), adjust=False, min_periods=int(period)).mean()
    rs = avg_gain / avg_loss.mask(avg_loss == 0)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(100).where(avg_gain.notna())


def normalize_short_rsi_periods(fast_period: Any, slow_period: Any) -> tuple[int, int]:
    try:
        fast = int(str(fast_period).strip())
        slow = int(str(slow_period).strip())
    except (TypeError, ValueError):
        raise ValueError("short RSI periods must be positive integers") from None
    if fast <= 0 or slow <= 0:
        raise ValueError("short RSI periods must be positive integers")
    if fast >= slow:
        raise ValueError("short RSI fast period must be smaller than slow period")
    return fast, slow


def normalize_take_profit_pct(value: Any) -> float:
    try:
        pct = float(str(value).strip())
    except (TypeError, ValueError):
        raise ValueError("take_profit_pct must be a non-negative number") from None
    if pd.isna(pct) or pct < 0:
        raise ValueError("take_profit_pct must be a non-negative number")
    return float(pct)


def _normalize_timestamp(value: Any) -> pd.Timestamp:
    timestamp = pd.to_datetime(value, errors="coerce")
    if pd.isna(timestamp):
        return pd.NaT
    timestamp = pd.Timestamp(timestamp)
    if timestamp.tzinfo is not None:
        return timestamp.tz_localize(None)
    return timestamp


def _normalize_now(value: Any | None) -> pd.Timestamp:
    if value is None:
        return pd.Timestamp.now(tz="Asia/Taipei").tz_localize(None)
    timestamp = pd.Timestamp(value)
    if pd.isna(timestamp):
        raise ValueError("now is not a valid timestamp")
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("Asia/Taipei").tz_localize(None)
    return timestamp


def _normalize_range_timestamp(value: Any, *, field_name: str, end_of_day: bool) -> pd.Timestamp:
    timestamp = _normalize_timestamp(value)
    if pd.isna(timestamp):
        raise ValueError(f"{field_name} is not a valid timestamp")
    if end_of_day and timestamp == timestamp.normalize():
        timestamp = timestamp + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return pd.Timestamp(timestamp)


def _clean_ohlcv(data: pd.DataFrame, *, label: str, now: Any | None) -> pd.DataFrame:
    required = {"Date", "Open", "High", "Low", "Close"}
    missing = sorted(required - set(data.columns))
    if missing:
        raise ValueError(f"{label} data is missing required columns: {', '.join(missing)}")

    frame = data.copy()
    frame["Date"] = frame["Date"].map(_normalize_timestamp)
    for column in ("Open", "High", "Low", "Close"):
        frame[column] = pd.to_numeric(frame[column], errors="coerce")
    if "Volume" not in frame.columns:
        frame["Volume"] = 0.0
    frame["Volume"] = pd.to_numeric(frame["Volume"], errors="coerce").fillna(0.0)
    frame = frame.dropna(subset=["Date", "Open", "High", "Low", "Close"])
    frame = frame[
        (frame["Open"] != 0)
        & (frame["High"] != 0)
        & (frame["Low"] != 0)
        & (frame["Close"] != 0)
    ]
    frame = frame.sort_values("Date").drop_duplicates(subset=["Date"], keep="last").reset_index(drop=True)
    if frame.empty:
        raise ValueError(f"{label} data has no valid OHLC rows")

    completed_at = _normalize_now(now)
    frame = frame[frame["Date"] <= completed_at].reset_index(drop=True)
    if frame.empty:
        raise ValueError(f"{label} data has no completed rows")
    return frame


def _prepare_daily(
    data: pd.DataFrame,
    *,
    short_rsi_fast_period: int,
    short_rsi_slow_period: int,
    now: Any | None,
) -> pd.DataFrame:
    fast_period, slow_period = normalize_short_rsi_periods(
        short_rsi_fast_period,
        short_rsi_slow_period,
    )
    frame = _clean_ohlcv(data, label="daily", now=now)
    frame["Rsi5"] = calculate_wilder_rsi(frame["Close"], fast_period)
    frame["Rsi10"] = calculate_wilder_rsi(frame["Close"], slow_period)
    previous_rsi5 = frame["Rsi5"].shift(1)
    previous_rsi10 = frame["Rsi10"].shift(1)
    valid_pair = previous_rsi5.notna() & previous_rsi10.notna() & frame["Rsi5"].notna() & frame["Rsi10"].notna()
    frame["golden_cross"] = valid_pair & (previous_rsi5 < previous_rsi10) & (frame["Rsi5"] > frame["Rsi10"])
    frame["death_cross"] = valid_pair & (previous_rsi5 > previous_rsi10) & (frame["Rsi5"] < frame["Rsi10"])
    return frame


def _prepare_long(data: pd.DataFrame, *, long_period: str, ma_window: int, now: Any | None) -> pd.DataFrame:
    period = normalize_long_period(long_period)
    window = int(ma_window)
    if window <= 0:
        raise ValueError("ma_window must be a positive integer")

    frame = _clean_ohlcv(data, label=period, now=now)
    frame["trend_ma"] = frame["Close"].rolling(window, min_periods=window).mean()
    frame["Rsi5"] = calculate_wilder_rsi(frame["Close"], 5)
    frame["Rsi10"] = calculate_wilder_rsi(frame["Close"], 10)
    previous_rsi5 = frame["Rsi5"].shift(1)
    previous_rsi10 = frame["Rsi10"].shift(1)
    valid_pair = previous_rsi5.notna() & previous_rsi10.notna() & frame["Rsi5"].notna() & frame["Rsi10"].notna()
    frame["golden_cross"] = valid_pair & (previous_rsi5 < previous_rsi10) & (frame["Rsi5"] > frame["Rsi10"])
    frame["death_cross"] = valid_pair & (previous_rsi5 > previous_rsi10) & (frame["Rsi5"] < frame["Rsi10"])
    frame["long_allowed"] = frame["Close"].notna() & frame["trend_ma"].notna() & (frame["Close"] > frame["trend_ma"])
    frame["short_allowed"] = frame["Close"].notna() & frame["trend_ma"].notna() & (frame["Close"] < frame["trend_ma"])
    columns = [
        "Date",
        "Open",
        "High",
        "Low",
        "Close",
        "Volume",
        "trend_ma",
        "Rsi5",
        "Rsi10",
        "golden_cross",
        "death_cross",
        "long_allowed",
        "short_allowed",
    ]
    return frame.loc[:, columns].sort_values("Date").reset_index(drop=True)


def _long_trend_frame(long_bars: pd.DataFrame) -> pd.DataFrame:
    return pd.DataFrame(
        {
            "trend_date": long_bars["Date"],
            "trend_close": long_bars["Close"],
            "trend_ma": long_bars["trend_ma"],
        }
    ).sort_values("trend_date").reset_index(drop=True)


def _attach_trend(daily: pd.DataFrame, long_frame: pd.DataFrame) -> pd.DataFrame:
    out = pd.merge_asof(
        daily.sort_values("Date").reset_index(drop=True),
        long_frame.sort_values("trend_date").reset_index(drop=True),
        left_on="Date",
        right_on="trend_date",
        direction="backward",
    )
    out["long_allowed"] = out["trend_close"].notna() & out["trend_ma"].notna() & (out["trend_close"] > out["trend_ma"])
    out["short_allowed"] = out["trend_close"].notna() & out["trend_ma"].notna() & (out["trend_close"] < out["trend_ma"])
    return out.reset_index(drop=True)


def _performance_stats(trades: pd.DataFrame) -> dict[str, float | int]:
    if trades is None or trades.empty:
        return {
            "count": 0,
            "win_count": 0,
            "loss_count": 0,
            "breakeven_count": 0,
            "win_rate_pct": 0.0,
            "total_pnl": 0.0,
            "average_pnl": 0.0,
            "cumulative_return_pct": 0.0,
            "max_drawdown_pct": 0.0,
        }
    pnl = pd.to_numeric(trades["pnl"], errors="coerce").fillna(0.0)
    pnl_pct = pd.to_numeric(trades["pnl_pct"], errors="coerce").fillna(0.0)
    trade_count = int(len(trades))
    win_count = int((pnl > 0).sum())
    loss_count = int((pnl < 0).sum())
    breakeven_count = trade_count - win_count - loss_count
    equity = (1.0 + pnl_pct / 100.0).cumprod()
    peak = equity.cummax().clip(lower=1.0)
    drawdown = (equity / peak - 1.0) * 100.0
    return {
        "count": trade_count,
        "win_count": win_count,
        "loss_count": loss_count,
        "breakeven_count": breakeven_count,
        "win_rate_pct": float(win_count / trade_count * 100.0) if trade_count else 0.0,
        "total_pnl": float(pnl.sum()),
        "average_pnl": float(pnl.mean()) if trade_count else 0.0,
        "cumulative_return_pct": float((equity.iloc[-1] - 1.0) * 100.0) if not equity.empty else 0.0,
        "max_drawdown_pct": float(drawdown.min()) if not drawdown.empty else 0.0,
    }


def _prefixed_performance_stats(prefix: str, trades: pd.DataFrame) -> dict[str, float | int]:
    stats = _performance_stats(trades)
    return {
        f"{prefix}_win_count": int(stats["win_count"]),
        f"{prefix}_loss_count": int(stats["loss_count"]),
        f"{prefix}_breakeven_count": int(stats["breakeven_count"]),
        f"{prefix}_win_rate_pct": float(stats["win_rate_pct"]),
        f"{prefix}_total_pnl": float(stats["total_pnl"]),
        f"{prefix}_average_pnl": float(stats["average_pnl"]),
        f"{prefix}_cumulative_return_pct": float(stats["cumulative_return_pct"]),
        f"{prefix}_max_drawdown_pct": float(stats["max_drawdown_pct"]),
    }


def _empty_summary() -> dict[str, float | int]:
    summary = {
        "trade_count": 0,
        "long_count": 0,
        "short_count": 0,
        "win_count": 0,
        "loss_count": 0,
        "breakeven_count": 0,
        "win_rate_pct": 0.0,
        "total_pnl": 0.0,
        "average_pnl": 0.0,
        "cumulative_return_pct": 0.0,
        "max_drawdown_pct": 0.0,
    }
    summary.update(_prefixed_performance_stats("long", pd.DataFrame()))
    summary.update(_prefixed_performance_stats("short", pd.DataFrame()))
    return summary


def summarize_long_short_rsi_trades(trades: pd.DataFrame) -> dict[str, float | int]:
    if trades is None or trades.empty:
        return _empty_summary()

    side = (
        trades["side"].astype(str).str.lower()
        if "side" in trades
        else pd.Series("", index=trades.index, dtype=str)
    )
    long_trades = trades.loc[side == LONG_SHORT_RSI_SIDE_LONG].copy()
    short_trades = trades.loc[side == LONG_SHORT_RSI_SIDE_SHORT].copy()
    overall = _performance_stats(trades)
    summary = {
        "trade_count": int(overall["count"]),
        "long_count": int(len(long_trades)),
        "short_count": int(len(short_trades)),
        "win_count": int(overall["win_count"]),
        "loss_count": int(overall["loss_count"]),
        "breakeven_count": int(overall["breakeven_count"]),
        "win_rate_pct": float(overall["win_rate_pct"]),
        "total_pnl": float(overall["total_pnl"]),
        "average_pnl": float(overall["average_pnl"]),
        "cumulative_return_pct": float(overall["cumulative_return_pct"]),
        "max_drawdown_pct": float(overall["max_drawdown_pct"]),
    }
    summary.update(_prefixed_performance_stats("long", long_trades))
    summary.update(_prefixed_performance_stats("short", short_trades))
    return summary


def _holding_days(entry_date: Any, exit_date: Any) -> int:
    entry = pd.Timestamp(entry_date).normalize()
    exit_ts = pd.Timestamp(exit_date).normalize()
    return max(1, int((exit_ts - entry).days))


def _trade_row(
    *,
    position: dict[str, Any],
    exit_signal_time: pd.Timestamp,
    exit_date: pd.Timestamp,
    exit_price: float,
    exit_rsi5: float,
    exit_rsi10: float,
    exit_reason: str,
) -> dict[str, Any]:
    side = str(position["side"])
    entry_price = float(position["entry_price"])
    if side == LONG_SHORT_RSI_SIDE_SHORT:
        pnl = entry_price - float(exit_price)
    else:
        pnl = float(exit_price) - entry_price
    return {
        "side": side,
        "trend_period": str(position["trend_period"]),
        "ma_window": int(position["ma_window"]),
        "trend_date": position["trend_date"],
        "trend_close": float(position["trend_close"]),
        "trend_ma": float(position["trend_ma"]),
        "entry_signal_time": position["entry_signal_time"],
        "entry_date": position["entry_date"],
        "entry_price": entry_price,
        "entry_rsi5": float(position["entry_rsi5"]),
        "entry_rsi10": float(position["entry_rsi10"]),
        "exit_signal_time": pd.Timestamp(exit_signal_time),
        "exit_date": pd.Timestamp(exit_date),
        "exit_price": float(exit_price),
        "exit_rsi5": float(exit_rsi5),
        "exit_rsi10": float(exit_rsi10),
        "exit_reason": str(exit_reason),
        "holding_days": _holding_days(position["entry_date"], exit_date),
        "pnl": pnl,
        "pnl_pct": pnl / entry_price * 100.0,
    }


def _take_profit_trade(
    *,
    position: dict[str, Any],
    bar: pd.Series,
    take_profit_pct: float,
) -> dict[str, Any] | None:
    pct = float(take_profit_pct)
    if pct <= 0:
        return None
    side = str(position["side"])
    entry_price = float(position["entry_price"])
    if side == LONG_SHORT_RSI_SIDE_SHORT:
        target_price = entry_price * (1.0 - pct / 100.0)
        low_price = pd.to_numeric(bar.get("Low"), errors="coerce")
        if pd.isna(low_price) or float(low_price) > target_price:
            return None
    else:
        target_price = entry_price * (1.0 + pct / 100.0)
        high_price = pd.to_numeric(bar.get("High"), errors="coerce")
        if pd.isna(high_price) or float(high_price) < target_price:
            return None
    return _trade_row(
        position=position,
        exit_signal_time=pd.Timestamp(bar["Date"]),
        exit_date=pd.Timestamp(bar["Date"]),
        exit_price=float(target_price),
        exit_rsi5=float(bar["Rsi5"]),
        exit_rsi10=float(bar["Rsi10"]),
        exit_reason=LONG_SHORT_RSI_EXIT_TAKE_PROFIT,
    )


def _position_from_signal(
    *,
    side: str,
    signal_bar: pd.Series,
    execution_bar: pd.Series,
    execution_index: int,
    long_period: str,
    ma_window: int,
) -> dict[str, Any]:
    return {
        "side": side,
        "trend_period": long_period,
        "ma_window": int(ma_window),
        "trend_date": pd.Timestamp(signal_bar["trend_date"]),
        "trend_close": float(signal_bar["trend_close"]),
        "trend_ma": float(signal_bar["trend_ma"]),
        "entry_signal_time": pd.Timestamp(signal_bar["Date"]),
        "entry_date": pd.Timestamp(execution_bar["Date"]),
        "entry_price": float(execution_bar["Open"]),
        "entry_rsi5": float(signal_bar["Rsi5"]),
        "entry_rsi10": float(signal_bar["Rsi10"]),
        "entry_index": int(execution_index),
    }


def _entry_side_for_signal(signal_bar: pd.Series) -> str | None:
    if bool(signal_bar.get("golden_cross")) and bool(signal_bar.get("long_allowed")):
        return LONG_SHORT_RSI_SIDE_LONG
    if bool(signal_bar.get("death_cross")) and bool(signal_bar.get("short_allowed")):
        return LONG_SHORT_RSI_SIDE_SHORT
    return None


def _reversal_side_for_exit(signal_bar: pd.Series, current_side: str) -> str | None:
    if current_side == LONG_SHORT_RSI_SIDE_LONG:
        return LONG_SHORT_RSI_SIDE_SHORT if bool(signal_bar.get("short_allowed")) else None
    return LONG_SHORT_RSI_SIDE_LONG if bool(signal_bar.get("long_allowed")) else None


def backtest_long_short_rsi_cross(
    daily_data: pd.DataFrame,
    long_data: pd.DataFrame,
    start_date: Any,
    end_date: Any,
    long_period: Any,
    ma_window: int,
    *,
    take_profit_pct: float = 0.0,
    short_rsi_fast_period: int = LONG_SHORT_RSI_DEFAULT_SHORT_FAST_PERIOD,
    short_rsi_slow_period: int = LONG_SHORT_RSI_DEFAULT_SHORT_SLOW_PERIOD,
    now: Any | None = None,
) -> LongShortRsiBacktestResult:
    start = _normalize_range_timestamp(start_date, field_name="Start", end_of_day=False)
    end = _normalize_range_timestamp(end_date, field_name="End", end_of_day=True)
    if start > end:
        raise ValueError("Start cannot be later than End")

    period = normalize_long_period(long_period)
    window = int(ma_window)
    if window <= 0:
        raise ValueError("ma_window must be a positive integer")
    fast_period, slow_period = normalize_short_rsi_periods(
        short_rsi_fast_period,
        short_rsi_slow_period,
    )
    tp_pct = normalize_take_profit_pct(take_profit_pct)

    daily = _prepare_daily(
        daily_data,
        short_rsi_fast_period=fast_period,
        short_rsi_slow_period=slow_period,
        now=now,
    )
    long_bars = _prepare_long(long_data, long_period=period, ma_window=window, now=now)
    long_frame = _long_trend_frame(long_bars)
    full = _attach_trend(daily, long_frame)
    bars = full[(full["Date"] >= start) & (full["Date"] <= end)].copy().reset_index(drop=True)
    if bars.empty:
        raise ValueError("No daily data in selected range")
    long_display_start = start
    trend_dates = pd.to_datetime(bars.get("trend_date", pd.Series(dtype="datetime64[ns]")), errors="coerce").dropna()
    if not trend_dates.empty:
        first_trend = pd.Timestamp(trend_dates.min())
        if first_trend < long_display_start:
            long_display_start = first_trend
    long_bars = long_bars[
        (long_bars["Date"] >= long_display_start)
        & (long_bars["Date"] <= end)
    ].copy().reset_index(drop=True)

    rows: list[dict[str, Any]] = []
    position: dict[str, Any] | None = None
    for index, signal_bar in bars.iterrows():
        execution_index = index + 1
        has_next_bar = execution_index < len(bars)

        if position is None:
            entry_side = _entry_side_for_signal(signal_bar)
            if entry_side is None or not has_next_bar:
                continue
            execution_bar = bars.iloc[execution_index]
            position = _position_from_signal(
                side=entry_side,
                signal_bar=signal_bar,
                execution_bar=execution_bar,
                execution_index=execution_index,
                long_period=period,
                ma_window=window,
            )
            continue

        take_profit_trade = _take_profit_trade(
            position=position,
            bar=signal_bar,
            take_profit_pct=tp_pct,
        )
        if take_profit_trade is not None:
            rows.append(take_profit_trade)
            position = None
            continue

        current_side = str(position["side"])
        exit_signal = (
            current_side == LONG_SHORT_RSI_SIDE_LONG and bool(signal_bar.get("death_cross"))
        ) or (
            current_side == LONG_SHORT_RSI_SIDE_SHORT and bool(signal_bar.get("golden_cross"))
        )
        if not exit_signal or not has_next_bar:
            continue

        execution_bar = bars.iloc[execution_index]
        rows.append(
            _trade_row(
                position=position,
                exit_signal_time=pd.Timestamp(signal_bar["Date"]),
                exit_date=pd.Timestamp(execution_bar["Date"]),
                exit_price=float(execution_bar["Open"]),
                exit_rsi5=float(signal_bar["Rsi5"]),
                exit_rsi10=float(signal_bar["Rsi10"]),
                exit_reason=LONG_SHORT_RSI_EXIT_CROSS,
            )
        )

        reversal_side = _reversal_side_for_exit(signal_bar, current_side)
        if reversal_side is None:
            position = None
        else:
            position = _position_from_signal(
                side=reversal_side,
                signal_bar=signal_bar,
                execution_bar=execution_bar,
                execution_index=execution_index,
                long_period=period,
                ma_window=window,
            )

    if position is not None:
        final_bar = bars.iloc[-1]
        rows.append(
            _trade_row(
                position=position,
                exit_signal_time=pd.Timestamp(final_bar["Date"]),
                exit_date=pd.Timestamp(final_bar["Date"]),
                exit_price=float(final_bar["Close"]),
                exit_rsi5=float(final_bar["Rsi5"]),
                exit_rsi10=float(final_bar["Rsi10"]),
                exit_reason=LONG_SHORT_RSI_EXIT_END_OF_RANGE,
            )
        )

    trades = pd.DataFrame(rows, columns=LONG_SHORT_RSI_TRADE_COLUMNS)
    return LongShortRsiBacktestResult(
        bars=bars,
        long_bars=long_bars,
        trades=trades,
        summary=summarize_long_short_rsi_trades(trades),
    )
