from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


SINGLE_PERIOD_RSI_TRADE_COLUMNS = [
    "side",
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
    "holding_bars",
    "pnl",
    "pnl_pct",
]

SINGLE_PERIOD_RSI_SIDE_LONG = "long"
SINGLE_PERIOD_RSI_SIDE_SHORT = "short"
SINGLE_PERIOD_RSI_EXIT_CROSS = "rsi_cross"
SINGLE_PERIOD_RSI_EXIT_END_OF_RANGE = "end_of_range"
SINGLE_PERIOD_RSI_EXIT_TAKE_PROFIT = "take_profit"


@dataclass(frozen=True)
class SinglePeriodRsiBacktestResult:
    bars: pd.DataFrame
    trades: pd.DataFrame
    summary: dict[str, float | int]


def normalize_period(value: Any) -> str:
    text = str(value or "").strip().lower()
    if text in {"dk", "d", "day", "daily", "daily_k", "日", "日k", "日線"}:
        return "DK"
    if text in {"h4k", "4hk", "h4", "4h", "4hour", "4hourly", "4小時", "四小時"}:
        return "H4K"
    if text in {"wk", "w", "week", "weekly", "週", "周", "週線", "周線"}:
        return "WK"
    if text in {"mk", "m", "month", "monthly", "月", "月線"}:
        return "MK"
    raise ValueError("period must be DK, H4K, WK, or MK")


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


def _clean_ohlcv(data: pd.DataFrame, *, period: str, now: Any | None) -> pd.DataFrame:
    required = {"Date", "Open", "High", "Low", "Close"}
    missing = sorted(required - set(data.columns))
    if missing:
        raise ValueError(f"{period} data is missing required columns: {', '.join(missing)}")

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
        raise ValueError(f"{period} data has no valid OHLC rows")

    completed_at = _normalize_now(now)
    if period == "H4K":
        frame = frame[frame["Date"] + pd.Timedelta(hours=4) <= completed_at].reset_index(drop=True)
    else:
        frame = frame[frame["Date"] <= completed_at].reset_index(drop=True)
    if frame.empty:
        raise ValueError(f"{period} data has no completed rows")
    return frame


def _prepare_bars(data: pd.DataFrame, *, period: str, now: Any | None) -> pd.DataFrame:
    frame = _clean_ohlcv(data, period=period, now=now)
    frame["Rsi5"] = calculate_wilder_rsi(frame["Close"], 5)
    frame["Rsi10"] = calculate_wilder_rsi(frame["Close"], 10)
    previous_rsi5 = frame["Rsi5"].shift(1)
    previous_rsi10 = frame["Rsi10"].shift(1)
    valid_pair = previous_rsi5.notna() & previous_rsi10.notna() & frame["Rsi5"].notna() & frame["Rsi10"].notna()
    frame["golden_cross"] = valid_pair & (previous_rsi5 < previous_rsi10) & (frame["Rsi5"] > frame["Rsi10"])
    frame["death_cross"] = valid_pair & (previous_rsi5 > previous_rsi10) & (frame["Rsi5"] < frame["Rsi10"])
    return frame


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


def summarize_single_period_rsi_trades(trades: pd.DataFrame) -> dict[str, float | int]:
    if trades is None or trades.empty:
        return _empty_summary()

    side = (
        trades["side"].astype(str).str.lower()
        if "side" in trades
        else pd.Series("", index=trades.index, dtype=str)
    )
    long_trades = trades.loc[side == SINGLE_PERIOD_RSI_SIDE_LONG].copy()
    short_trades = trades.loc[side == SINGLE_PERIOD_RSI_SIDE_SHORT].copy()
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


def _holding_bars(entry_index: Any, exit_index: Any) -> int:
    return max(1, int(exit_index) - int(entry_index))


def _trade_row(
    *,
    position: dict[str, Any],
    exit_signal_time: pd.Timestamp,
    exit_date: pd.Timestamp,
    exit_price: float,
    exit_rsi5: float,
    exit_rsi10: float,
    exit_reason: str,
    exit_index: int,
) -> dict[str, Any]:
    side = str(position["side"])
    entry_price = float(position["entry_price"])
    if side == SINGLE_PERIOD_RSI_SIDE_SHORT:
        pnl = entry_price - float(exit_price)
    else:
        pnl = float(exit_price) - entry_price
    return {
        "side": side,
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
        "holding_bars": _holding_bars(position["entry_index"], exit_index),
        "pnl": pnl,
        "pnl_pct": pnl / entry_price * 100.0,
    }


def _take_profit_trade(
    *,
    position: dict[str, Any],
    bar: pd.Series,
    bar_index: int,
    take_profit_pct: float,
) -> dict[str, Any] | None:
    pct = float(take_profit_pct)
    if pct <= 0:
        return None
    side = str(position["side"])
    entry_price = float(position["entry_price"])
    if side == SINGLE_PERIOD_RSI_SIDE_SHORT:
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
        exit_reason=SINGLE_PERIOD_RSI_EXIT_TAKE_PROFIT,
        exit_index=int(bar_index),
    )


def _position_from_signal(
    *,
    side: str,
    signal_bar: pd.Series,
    execution_bar: pd.Series,
    execution_index: int,
) -> dict[str, Any]:
    return {
        "side": side,
        "entry_signal_time": pd.Timestamp(signal_bar["Date"]),
        "entry_date": pd.Timestamp(execution_bar["Date"]),
        "entry_price": float(execution_bar["Open"]),
        "entry_rsi5": float(signal_bar["Rsi5"]),
        "entry_rsi10": float(signal_bar["Rsi10"]),
        "entry_index": int(execution_index),
    }


def _entry_side_for_signal(signal_bar: pd.Series) -> str | None:
    if bool(signal_bar.get("golden_cross")):
        return SINGLE_PERIOD_RSI_SIDE_LONG
    if bool(signal_bar.get("death_cross")):
        return SINGLE_PERIOD_RSI_SIDE_SHORT
    return None


def _exit_signal_for_position(signal_bar: pd.Series, current_side: str) -> bool:
    if current_side == SINGLE_PERIOD_RSI_SIDE_LONG:
        return bool(signal_bar.get("death_cross"))
    return bool(signal_bar.get("golden_cross"))


def _reversal_side(current_side: str) -> str:
    if current_side == SINGLE_PERIOD_RSI_SIDE_LONG:
        return SINGLE_PERIOD_RSI_SIDE_SHORT
    return SINGLE_PERIOD_RSI_SIDE_LONG


def backtest_single_period_rsi_cross(
    data: pd.DataFrame,
    start_date: Any,
    end_date: Any,
    period: Any,
    *,
    take_profit_pct: float = 0.0,
    now: Any | None = None,
) -> SinglePeriodRsiBacktestResult:
    start = _normalize_range_timestamp(start_date, field_name="Start", end_of_day=False)
    end = _normalize_range_timestamp(end_date, field_name="End", end_of_day=True)
    if start > end:
        raise ValueError("Start cannot be later than End")

    normalized_period = normalize_period(period)
    tp_pct = normalize_take_profit_pct(take_profit_pct)
    full = _prepare_bars(data, period=normalized_period, now=now)
    bars = full[(full["Date"] >= start) & (full["Date"] <= end)].copy().reset_index(drop=True)
    if bars.empty:
        raise ValueError(f"No {normalized_period} data in selected range")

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
            )
            continue

        take_profit_trade = _take_profit_trade(
            position=position,
            bar=signal_bar,
            bar_index=int(index),
            take_profit_pct=tp_pct,
        )
        if take_profit_trade is not None:
            rows.append(take_profit_trade)
            position = None
            continue

        current_side = str(position["side"])
        if not _exit_signal_for_position(signal_bar, current_side) or not has_next_bar:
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
                exit_reason=SINGLE_PERIOD_RSI_EXIT_CROSS,
                exit_index=int(execution_index),
            )
        )
        position = _position_from_signal(
            side=_reversal_side(current_side),
            signal_bar=signal_bar,
            execution_bar=execution_bar,
            execution_index=execution_index,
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
                exit_reason=SINGLE_PERIOD_RSI_EXIT_END_OF_RANGE,
                exit_index=len(bars) - 1,
            )
        )

    trades = pd.DataFrame(rows, columns=SINGLE_PERIOD_RSI_TRADE_COLUMNS)
    return SinglePeriodRsiBacktestResult(
        bars=bars,
        trades=trades,
        summary=summarize_single_period_rsi_trades(trades),
    )
