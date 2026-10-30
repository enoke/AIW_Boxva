from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import pandas as pd


H4_RSI_TRADE_COLUMNS = [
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

H4_RSI_EXIT_DEATH_CROSS = "death_cross"
H4_RSI_EXIT_END_OF_RANGE = "end_of_range"


@dataclass(frozen=True)
class H4RsiBacktestResult:
    bars: pd.DataFrame
    trades: pd.DataFrame
    summary: dict[str, float | int]


def calculate_wilder_rsi(close: pd.Series, period: int) -> pd.Series:
    """Calculate RSI with the same Wilder/EWM convention as kline_data_updater."""
    values = pd.to_numeric(close, errors="coerce")
    delta = values.diff()
    gain = delta.clip(lower=0)
    loss = -delta.clip(upper=0)
    avg_gain = gain.ewm(alpha=1 / int(period), adjust=False, min_periods=int(period)).mean()
    avg_loss = loss.ewm(alpha=1 / int(period), adjust=False, min_periods=int(period)).mean()
    rs = avg_gain / avg_loss.mask(avg_loss == 0)
    rsi = 100 - (100 / (1 + rs))
    return rsi.fillna(100).where(avg_gain.notna())


def _normalize_h4_timestamp(value: Any) -> pd.Timestamp:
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
        raise ValueError("now 必須是有效日期時間。")
    if timestamp.tzinfo is not None:
        timestamp = timestamp.tz_convert("Asia/Taipei").tz_localize(None)
    return timestamp


def _normalize_range_timestamp(value: Any, *, field_name: str, end_of_day: bool) -> pd.Timestamp:
    timestamp = _normalize_h4_timestamp(value)
    if pd.isna(timestamp):
        raise ValueError(f"{field_name} 必須是有效日期。")
    timestamp = pd.Timestamp(timestamp)
    if end_of_day and timestamp == timestamp.normalize():
        timestamp = timestamp + pd.Timedelta(days=1) - pd.Timedelta(nanoseconds=1)
    return timestamp


def _empty_summary() -> dict[str, float | int]:
    return {
        "trade_count": 0,
        "win_count": 0,
        "loss_count": 0,
        "breakeven_count": 0,
        "win_rate_pct": 0.0,
        "total_pnl": 0.0,
        "average_pnl": 0.0,
        "cumulative_return_pct": 0.0,
        "max_drawdown_pct": 0.0,
    }


def summarize_h4_rsi_trades(trades: pd.DataFrame) -> dict[str, float | int]:
    if trades is None or trades.empty:
        return _empty_summary()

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
        "trade_count": trade_count,
        "win_count": win_count,
        "loss_count": loss_count,
        "breakeven_count": breakeven_count,
        "win_rate_pct": float(win_count / trade_count * 100.0) if trade_count else 0.0,
        "total_pnl": float(pnl.sum()),
        "average_pnl": float(pnl.mean()) if trade_count else 0.0,
        "cumulative_return_pct": float((equity.iloc[-1] - 1.0) * 100.0) if not equity.empty else 0.0,
        "max_drawdown_pct": float(drawdown.min()) if not drawdown.empty else 0.0,
    }


def _clean_h4_data(data: pd.DataFrame, *, now: Any | None) -> pd.DataFrame:
    required = {"Date", "Open", "High", "Low", "Close"}
    missing = sorted(required - set(data.columns))
    if missing:
        raise ValueError(f"H4K 缺少必要欄位：{', '.join(missing)}")

    frame = data.copy()
    frame["Date"] = frame["Date"].map(_normalize_h4_timestamp)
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
        raise ValueError("H4K 沒有有效的 OHLC 資料。")

    completed_at = _normalize_now(now)
    frame = frame[frame["Date"] + pd.Timedelta(hours=4) <= completed_at].reset_index(drop=True)
    if frame.empty:
        raise ValueError("H4K 沒有已完成的 K 棒。")

    frame["Rsi5"] = calculate_wilder_rsi(frame["Close"], 5)
    frame["Rsi10"] = calculate_wilder_rsi(frame["Close"], 10)
    previous_rsi5 = frame["Rsi5"].shift(1)
    previous_rsi10 = frame["Rsi10"].shift(1)
    valid_pair = previous_rsi5.notna() & previous_rsi10.notna() & frame["Rsi5"].notna() & frame["Rsi10"].notna()
    frame["golden_cross"] = (
        valid_pair & (previous_rsi5 < previous_rsi10) & (frame["Rsi5"] > frame["Rsi10"])
    )
    frame["death_cross"] = (
        valid_pair & (previous_rsi5 > previous_rsi10) & (frame["Rsi5"] < frame["Rsi10"])
    )
    return frame


def _trade_row(
    *,
    entry: dict[str, Any],
    exit_signal_time: pd.Timestamp,
    exit_date: pd.Timestamp,
    exit_price: float,
    exit_rsi5: float,
    exit_rsi10: float,
    exit_reason: str,
    holding_bars: int,
) -> dict[str, Any]:
    entry_price = float(entry["entry_price"])
    pnl = float(exit_price) - entry_price
    return {
        "entry_signal_time": entry["entry_signal_time"],
        "entry_date": entry["entry_date"],
        "entry_price": entry_price,
        "entry_rsi5": float(entry["entry_rsi5"]),
        "entry_rsi10": float(entry["entry_rsi10"]),
        "exit_signal_time": pd.Timestamp(exit_signal_time),
        "exit_date": pd.Timestamp(exit_date),
        "exit_price": float(exit_price),
        "exit_rsi5": float(exit_rsi5),
        "exit_rsi10": float(exit_rsi10),
        "exit_reason": str(exit_reason),
        "holding_bars": max(1, int(holding_bars)),
        "pnl": pnl,
        "pnl_pct": pnl / entry_price * 100.0,
    }


def backtest_h4_rsi_cross(
    data: pd.DataFrame,
    start_date: Any,
    end_date: Any,
    *,
    now: Any | None = None,
) -> H4RsiBacktestResult:
    """Backtest a long-only H4 RSI5/RSI10 cross using next-bar-open fills."""
    start = _normalize_range_timestamp(start_date, field_name="Start", end_of_day=False)
    end = _normalize_range_timestamp(end_date, field_name="End", end_of_day=True)
    if start > end:
        raise ValueError("Start 不可晚於 End。")

    full = _clean_h4_data(data, now=now)
    bars = full[(full["Date"] >= start) & (full["Date"] <= end)].copy().reset_index(drop=True)
    if bars.empty:
        raise ValueError("指定日期區間沒有已完成的 H4K。")

    rows: list[dict[str, Any]] = []
    position: dict[str, Any] | None = None
    for index, signal_bar in bars.iterrows():
        if position is None:
            if not bool(signal_bar["golden_cross"]) or index + 1 >= len(bars):
                continue
            execution_bar = bars.iloc[index + 1]
            position = {
                "entry_signal_time": pd.Timestamp(signal_bar["Date"]),
                "entry_date": pd.Timestamp(execution_bar["Date"]),
                "entry_price": float(execution_bar["Open"]),
                "entry_rsi5": float(signal_bar["Rsi5"]),
                "entry_rsi10": float(signal_bar["Rsi10"]),
                "entry_index": int(index + 1),
            }
            continue

        if not bool(signal_bar["death_cross"]) or index + 1 >= len(bars):
            continue
        execution_bar = bars.iloc[index + 1]
        rows.append(
            _trade_row(
                entry=position,
                exit_signal_time=pd.Timestamp(signal_bar["Date"]),
                exit_date=pd.Timestamp(execution_bar["Date"]),
                exit_price=float(execution_bar["Open"]),
                exit_rsi5=float(signal_bar["Rsi5"]),
                exit_rsi10=float(signal_bar["Rsi10"]),
                exit_reason=H4_RSI_EXIT_DEATH_CROSS,
                holding_bars=int(index + 1) - int(position["entry_index"]),
            )
        )
        position = None

    if position is not None:
        final_bar = bars.iloc[-1]
        rows.append(
            _trade_row(
                entry=position,
                exit_signal_time=pd.Timestamp(final_bar["Date"]),
                exit_date=pd.Timestamp(final_bar["Date"]),
                exit_price=float(final_bar["Close"]),
                exit_rsi5=float(final_bar["Rsi5"]),
                exit_rsi10=float(final_bar["Rsi10"]),
                exit_reason=H4_RSI_EXIT_END_OF_RANGE,
                holding_bars=len(bars) - int(position["entry_index"]),
            )
        )

    trades = pd.DataFrame(rows, columns=H4_RSI_TRADE_COLUMNS)
    return H4RsiBacktestResult(
        bars=bars,
        trades=trades,
        summary=summarize_h4_rsi_trades(trades),
    )
