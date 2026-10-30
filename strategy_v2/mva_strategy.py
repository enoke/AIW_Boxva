from __future__ import annotations

from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any, Literal, Optional

import numpy as np
import pandas as pd

from Box.VA_detector import TurnDetector

from .contracts import BaseStrategy, StrategyContext, StrategyResult
from .context import context_artifacts


MVAEntryMode = Literal[
    "monthly_breakout_daily_dva_retest",
    "daily_dva_test_monthly_va",
    "monthly_breakout_no_retest",
]
MVAExitMode = Literal["box"]
MVABoxTF = Literal["day"]


@dataclass
class MVABacktestConfig:
    symbol: str = "UNKNOWN"
    entry_mode: MVAEntryMode = "monthly_breakout_daily_dva_retest"
    entry_modes: list[MVAEntryMode] = field(
        default_factory=lambda: [
            "monthly_breakout_daily_dva_retest",
            "daily_dva_test_monthly_va",
            "monthly_breakout_no_retest",
        ]
    )
    exit_mode: MVAExitMode = "box"
    box_tf: MVABoxTF = "day"
    stop_loss_mode: str = "entry_dva_close"
    sl_tf: str = "day"
    post_retest_lookahead_periods: int = 1
    retest_tol: float = 0.0
    enforce_box_state_match: bool = True
    monthly_csv: Optional[str] = None
    boxes_day_csv: Optional[str] = None
    boxes_csv: Optional[str] = None
    encoding: Optional[str] = None
    show_summary: bool = False


class MVA_strategy:
    """Monthly VA level with daily VA confirmation strategy."""

    def __init__(self, config: MVABacktestConfig) -> None:
        self.cfg = config

    def run(
        self,
        *,
        daily_csv: Optional[str] = None,
        monthly_csv: Optional[str] = None,
        daily_turns: Optional[pd.DataFrame] = None,
        daily_df: Optional[pd.DataFrame] = None,
        monthly_df: Optional[pd.DataFrame] = None,
        boxes_df: Optional[pd.DataFrame] = None,
    ) -> pd.DataFrame:
        cfg = self.cfg
        if daily_df is not None:
            dk = self._prepare_ohlcv_frame(daily_df)
        elif daily_csv:
            dk = self._load_ohlcv(daily_csv, encoding=cfg.encoding)
        else:
            raise ValueError("daily_csv or daily_df is required")
        if monthly_df is not None and not monthly_df.empty:
            mk = self._prepare_ohlcv_frame(monthly_df)
        else:
            mk = self._load_monthly(dk, monthly_csv or cfg.monthly_csv, encoding=cfg.encoding)
        dva = self._prepare_dva(daily_turns, dk)
        mva = self._monthly_levels(mk)
        boxes_df = self._load_boxes(boxes_df)

        if dk.empty or mk.empty or mva.empty:
            return pd.DataFrame()

        modes = self._selected_modes()
        trades: list[dict[str, Any]] = []
        if "monthly_breakout_daily_dva_retest" in modes and not dva.empty:
            trades.extend(self._mode_monthly_breakout(dk, mk, mva, dva, boxes_df))
        if "daily_dva_test_monthly_va" in modes and not dva.empty:
            trades.extend(self._mode_daily_test_monthly_va(dk, mva, dva, boxes_df))
        if "monthly_breakout_no_retest" in modes:
            trades.extend(self._mode_monthly_breakout_no_retest(dk, mva, boxes_df))

        if not trades:
            return pd.DataFrame()
        out = pd.DataFrame(trades)
        out = out.sort_values(["entry_date", "mva_turn_date", "dva_turn_date", "entry_mode"]).reset_index(drop=True)
        if cfg.show_summary:
            print(f"[{cfg.symbol}] MVA trades: {len(out)}")
        return out

    def _selected_modes(self) -> list[str]:
        cfg = self.cfg
        raw_modes: list[str]
        if cfg.entry_modes:
            raw_modes = [str(m).strip() for m in cfg.entry_modes if str(m).strip()]
        else:
            raw_modes = [str(cfg.entry_mode).strip()]
        if str(cfg.entry_mode).strip() and str(cfg.entry_mode).strip() not in raw_modes:
            raw_modes = [str(cfg.entry_mode).strip()]

        valid = {
            "monthly_breakout_daily_dva_retest",
            "daily_dva_test_monthly_va",
            "monthly_breakout_no_retest",
        }
        out: list[str] = []
        for mode in raw_modes:
            if mode not in valid:
                raise ValueError(f"Unsupported MVA entry_mode {mode!r}.")
            if mode not in out:
                out.append(mode)
        return out or ["monthly_breakout_daily_dva_retest"]

    @staticmethod
    def _load_ohlcv(path: str, *, encoding: Optional[str] = None) -> pd.DataFrame:
        return MVA_strategy._prepare_ohlcv_frame(pd.read_csv(path, encoding=encoding))

    @staticmethod
    def _prepare_ohlcv_frame(df: pd.DataFrame) -> pd.DataFrame:
        df = df.copy()
        df.columns = [str(c).strip() for c in df.columns]
        need = {"Date", "Open", "High", "Low", "Close"}
        miss = need - set(df.columns)
        if miss:
            raise ValueError(f"OHLC CSV missing columns: {miss}. Got: {list(df.columns)}")
        df = df[["Date", "Open", "High", "Low", "Close"]].copy()
        df["Date"] = pd.to_datetime(df["Date"], errors="coerce")
        for col in ["Open", "High", "Low", "Close"]:
            df[col] = pd.to_numeric(df[col], errors="coerce")
        return df.dropna(subset=["Date", "Open", "High", "Low", "Close"]).sort_values("Date").reset_index(drop=True)

    def _load_monthly(self, dk: pd.DataFrame, monthly_csv: Optional[str], *, encoding: Optional[str] = None) -> pd.DataFrame:
        if monthly_csv and Path(monthly_csv).exists():
            return self._load_ohlcv(monthly_csv, encoding=encoding)

        if dk.empty:
            return pd.DataFrame(columns=["Date", "Open", "High", "Low", "Close"])
        indexed = dk.set_index("Date").sort_index()
        monthly = (
            indexed.resample("ME")
            .agg(Open=("Open", "first"), High=("High", "max"), Low=("Low", "min"), Close=("Close", "last"))
            .dropna()
            .reset_index()
        )
        return monthly[["Date", "Open", "High", "Low", "Close"]].copy()

    def _prepare_dva(self, daily_turns: Optional[pd.DataFrame], dk: pd.DataFrame) -> pd.DataFrame:
        if daily_turns is None or daily_turns.empty:
            daily_turns = TurnDetector().detect_from_df(dk, tf_name="day")
        dva = daily_turns.copy()
        dva.columns = [str(c).strip() for c in dva.columns]
        if "turn_date" not in dva.columns or "type" not in dva.columns or "value" not in dva.columns:
            return pd.DataFrame()
        dva["type"] = dva["type"].astype(str).str.strip().str.lower()
        dva["turn_date"] = pd.to_datetime(dva["turn_date"], errors="coerce")
        dva["value"] = pd.to_numeric(dva["value"], errors="coerce")
        for col in ["c1_date", "c2_date"]:
            if col in dva.columns:
                dva[col] = pd.to_datetime(dva[col], errors="coerce")
            else:
                dva[col] = pd.NaT
        dva = dva[dva["type"].isin(["support", "resistance"])].copy()
        return dva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

    def _monthly_levels(self, mk: pd.DataFrame) -> pd.DataFrame:
        turns = TurnDetector().detect_from_df(mk, tf_name="month")
        if turns.empty:
            return pd.DataFrame()
        turns = turns.copy()
        turns["turn_date"] = pd.to_datetime(turns["turn_date"], errors="coerce")
        turns["value"] = pd.to_numeric(turns["value"], errors="coerce")
        turns["type"] = turns["type"].astype(str).str.strip().str.lower()
        turns = turns.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

        month_rows = mk[["Date", "Close"]].copy()
        month_rows["Date"] = pd.to_datetime(month_rows["Date"], errors="coerce")
        month_rows["Close"] = pd.to_numeric(month_rows["Close"], errors="coerce")
        month_rows = month_rows.dropna(subset=["Date", "Close"]).sort_values("Date").reset_index(drop=True)

        levels: list[dict[str, Any]] = []
        for _, turn in turns.iterrows():
            level_type = str(turn["type"])
            level = float(turn["value"])
            turn_date = pd.Timestamp(turn["turn_date"])
            future = month_rows[month_rows["Date"] > turn_date]
            if level_type == "resistance":
                invalid = future[future["Close"] > level]
                side = "long"
            elif level_type == "support":
                invalid = future[future["Close"] < level]
                side = "short"
            else:
                continue

            invalid_date = pd.NaT
            if not invalid.empty:
                invalid_date = pd.Timestamp(invalid.iloc[0]["Date"])
            levels.append(
                {
                    "mva_turn_date": turn_date,
                    "mva_level_type": level_type,
                    "mva_level": level,
                    "invalid_date": invalid_date,
                    "breakout_date": invalid_date,
                    "breakout_side": side,
                }
            )
        return pd.DataFrame(levels).sort_values("mva_turn_date").reset_index(drop=True)

    def _load_boxes(self, boxes_df: Optional[pd.DataFrame] = None) -> pd.DataFrame:
        if boxes_df is not None:
            boxes = boxes_df.copy()
        else:
            path = self.cfg.boxes_day_csv or self.cfg.boxes_csv
            if not path:
                return pd.DataFrame()
            boxes = pd.read_csv(path, encoding="utf-8-sig")
        boxes.columns = [str(c).strip() for c in boxes.columns]
        need = {"box_id", "box_top", "box_bottom", "start_date"}
        if not need.issubset(set(boxes.columns)):
            return pd.DataFrame()
        if "end_date" not in boxes.columns:
            boxes["end_date"] = pd.NaT
        if "trend" not in boxes.columns and "state" in boxes.columns:
            boxes["trend"] = boxes["state"]
        if "trend" not in boxes.columns:
            boxes["trend"] = ""
        boxes["start_date"] = pd.to_datetime(boxes["start_date"], errors="coerce")
        boxes["end_date"] = pd.to_datetime(boxes["end_date"], errors="coerce")
        for col in ["box_id", "box_top", "box_bottom"]:
            boxes[col] = pd.to_numeric(boxes[col], errors="coerce")
        boxes["trend"] = boxes["trend"].fillna("").astype(str).str.strip().str.lower()
        return boxes.dropna(subset=["box_id", "box_top", "box_bottom", "start_date"]).sort_values(["start_date", "box_id"]).reset_index(drop=True)

    def _mode_monthly_breakout(
        self,
        dk: pd.DataFrame,
        mk: pd.DataFrame,
        mva: pd.DataFrame,
        dva: pd.DataFrame,
        boxes_df: pd.DataFrame,
    ) -> list[dict[str, Any]]:
        trades: list[dict[str, Any]] = []
        breakouts = mva.dropna(subset=["breakout_date"]).copy()
        for _, level in breakouts.iterrows():
            side = str(level["breakout_side"])
            if side == "long":
                dva_type = "support"
            elif side == "short":
                dva_type = "resistance"
            else:
                continue
            breakout_date = pd.Timestamp(level["breakout_date"])
            window_end = self._lookahead_end(mk, breakout_date)
            if pd.isna(window_end):
                continue
            candidates = dva[
                (dva["type"] == dva_type)
                & (dva["turn_date"] > breakout_date)
                & (dva["turn_date"] <= window_end)
            ]
            for _, turn in candidates.iterrows():
                if not self._dva_confirms_mva(dk, turn, side, float(level["mva_level"])):
                    continue
                trade = self._build_trade(
                    dk,
                    boxes_df,
                    entry_mode="monthly_breakout_daily_dva_retest",
                    side=side,
                    mva_row=level,
                    dva_row=turn,
                    signal_date=breakout_date,
                )
                if trade is not None:
                    trades.append(trade)
                break
        return trades

    def _mode_monthly_breakout_no_retest(
        self,
        dk: pd.DataFrame,
        mva: pd.DataFrame,
        boxes_df: pd.DataFrame,
    ) -> list[dict[str, Any]]:
        trades: list[dict[str, Any]] = []
        breakouts = mva.dropna(subset=["breakout_date"]).copy()
        for _, level in breakouts.iterrows():
            side = str(level["breakout_side"])
            if side not in {"long", "short"}:
                continue
            breakout_date = pd.Timestamp(level["breakout_date"])
            entry_row = self._daily_row_for_monthly_breakout(dk, breakout_date)
            if entry_row is None:
                continue
            entry_date = pd.Timestamp(entry_row["Date"])
            trade = self._build_trade(
                dk,
                boxes_df,
                entry_mode="monthly_breakout_no_retest",
                side=side,
                mva_row=level,
                dva_row=None,
                signal_date=breakout_date,
                entry_date=entry_date,
                entry_price=float(entry_row["Close"]),
                sl_level=float(level["mva_level"]),
                sl_level_date=breakout_date,
                sl_level_source="MVA_BREAKOUT",
                sl_exit_reason="SL_mva_breakout_close",
            )
            if trade is not None:
                trades.append(trade)
        return trades

    def _mode_daily_test_monthly_va(
        self,
        dk: pd.DataFrame,
        mva: pd.DataFrame,
        dva: pd.DataFrame,
        boxes_df: pd.DataFrame,
    ) -> list[dict[str, Any]]:
        trades: list[dict[str, Any]] = []
        used: set[tuple[pd.Timestamp, pd.Timestamp, str]] = set()

        for _, turn in dva.sort_values("turn_date").iterrows():
            turn_date = pd.Timestamp(turn["turn_date"])
            if str(turn["type"]) == "support":
                side = "long"
                active = mva[
                    (mva["mva_level_type"] == "support")
                    & (mva["mva_turn_date"] < turn_date)
                    & (mva["invalid_date"].isna() | (mva["invalid_date"] > turn_date))
                ]
            elif str(turn["type"]) == "resistance":
                side = "short"
                active = mva[
                    (mva["mva_level_type"] == "resistance")
                    & (mva["mva_turn_date"] < turn_date)
                    & (mva["invalid_date"].isna() | (mva["invalid_date"] > turn_date))
                ]
            else:
                continue
            if active.empty:
                continue

            active = active.sort_values("mva_turn_date", ascending=False)
            for _, level in active.iterrows():
                if not self._dva_confirms_mva(dk, turn, side, float(level["mva_level"])):
                    continue
                key = (pd.Timestamp(level["mva_turn_date"]), turn_date, side)
                if key in used:
                    break
                trade = self._build_trade(
                    dk,
                    boxes_df,
                    entry_mode="daily_dva_test_monthly_va",
                    side=side,
                    mva_row=level,
                    dva_row=turn,
                    signal_date=turn_date,
                )
                if trade is not None:
                    trades.append(trade)
                    used.add(key)
                break
        return trades

    @staticmethod
    def _daily_row_for_monthly_breakout(dk: pd.DataFrame, breakout_date: pd.Timestamp) -> Optional[pd.Series]:
        breakout_date = pd.Timestamp(breakout_date)
        month_start = breakout_date.to_period("M").start_time
        month_rows = dk[
            (dk["Date"] >= month_start)
            & (dk["Date"] <= breakout_date)
            & (dk["Date"].dt.to_period("M") == breakout_date.to_period("M"))
        ].copy()
        if month_rows.empty:
            return None
        return month_rows.sort_values("Date").iloc[-1]

    def _lookahead_end(self, mk: pd.DataFrame, breakout_date: pd.Timestamp) -> pd.Timestamp:
        month_dates = pd.to_datetime(mk["Date"], errors="coerce").dropna().sort_values().reset_index(drop=True)
        idx_values = month_dates[month_dates == pd.Timestamp(breakout_date)].index
        if len(idx_values) == 0:
            pos = month_dates.searchsorted(pd.Timestamp(breakout_date), side="left")
        else:
            pos = int(idx_values[0])
        end_pos = pos + max(int(self.cfg.post_retest_lookahead_periods), 1)
        if end_pos >= len(month_dates):
            return pd.NaT
        return pd.Timestamp(month_dates.iloc[end_pos])

    def _dva_confirms_mva(self, dk: pd.DataFrame, dva_row: pd.Series, side: str, mva_level: float) -> bool:
        dates: list[pd.Timestamp] = []
        for col in ["c1_date", "c2_date"]:
            val = dva_row.get(col, pd.NaT)
            if pd.notna(val):
                dates.append(pd.Timestamp(val))
        if len(dates) < 2:
            val = dva_row.get("turn_date", pd.NaT)
            if pd.notna(val):
                dates.append(pd.Timestamp(val))
        if not dates:
            return False

        rows = dk[dk["Date"].isin(dates)]
        if rows.empty:
            return False
        c2_date = pd.Timestamp(dva_row.get("c2_date", dva_row.get("turn_date")))
        c2_rows = dk[dk["Date"] == c2_date]
        if c2_rows.empty:
            return False
        c2_close = float(c2_rows.iloc[-1]["Close"])
        tol = float(self.cfg.retest_tol or 0.0)
        if side == "long":
            touch_level = float(mva_level) * (1.0 + tol)
            return float(rows["Low"].min()) <= touch_level and c2_close > float(mva_level)
        touch_level = float(mva_level) * (1.0 - tol)
        return float(rows["High"].max()) >= touch_level and c2_close < float(mva_level)

    def _build_trade(
        self,
        dk: pd.DataFrame,
        boxes_df: pd.DataFrame,
        *,
        entry_mode: str,
        side: str,
        mva_row: pd.Series,
        dva_row: Optional[pd.Series],
        signal_date: pd.Timestamp,
        entry_date: Optional[pd.Timestamp] = None,
        entry_price: Optional[float] = None,
        sl_level: Optional[float] = None,
        sl_level_date: Optional[pd.Timestamp] = None,
        sl_level_source: str = "ENTRY_DVA",
        sl_exit_reason: str = "SL_entry_dva_close",
    ) -> Optional[dict[str, Any]]:
        if entry_date is None:
            if dva_row is None:
                return None
            entry_date = pd.Timestamp(dva_row["turn_date"])
        else:
            entry_date = pd.Timestamp(entry_date)

        if entry_price is None:
            entry_row = dk[dk["Date"] == entry_date]
            if entry_row.empty:
                return None
            entry_price = float(entry_row.iloc[-1]["Close"])
        else:
            entry_price = float(entry_price)

        if sl_level is None:
            if dva_row is None:
                return None
            sl_level = float(dva_row["value"])
        else:
            sl_level = float(sl_level)
        sl_level_date = pd.Timestamp(sl_level_date) if sl_level_date is not None else entry_date

        tp_pack = self._select_tp_box(boxes_df, entry_date, side, entry_price)
        if tp_pack is None:
            return None
        tp_box, tp_level = tp_pack
        exit_pack = self._exit_after_entry(dk, entry_date, side, sl_level, tp_level, sl_exit_reason=sl_exit_reason)
        if exit_pack is None:
            return None
        exit_date, exit_price, exit_reason = exit_pack

        pnl = (exit_price - entry_price) if side == "long" else (entry_price - exit_price)
        pnl_pct = (pnl / entry_price) * 100.0 if entry_price else np.nan
        win = pnl > 0
        dva_level = float(dva_row["value"]) if dva_row is not None else np.nan
        dva_turn_date = pd.Timestamp(dva_row["turn_date"]) if dva_row is not None else pd.NaT
        dva_c1_date = pd.to_datetime(dva_row.get("c1_date"), errors="coerce") if dva_row is not None else pd.NaT
        dva_c2_date = pd.to_datetime(dva_row.get("c2_date"), errors="coerce") if dva_row is not None else pd.NaT
        retest_date = entry_date if dva_row is not None else pd.NaT
        return {
            "symbol": self.cfg.symbol,
            "entry_mode": entry_mode,
            "direction": side,
            "side": side,
            "record_type": "trade",
            "signal_status": "entry",
            "signal_date": signal_date,
            "entry_date": entry_date,
            "entry_price": entry_price,
            "entry_reason": entry_mode,
            "exit_mode": self.cfg.exit_mode,
            "exit_date": exit_date,
            "exit_price": float(exit_price),
            "exit_reason": exit_reason,
            "pnl": float(pnl),
            "pnl_pct": float(pnl_pct),
            "win": bool(win),
            "box_id": int(tp_box["box_id"]) if pd.notna(tp_box.get("box_id")) else None,
            "box_trend": str(tp_box.get("trend", "")),
            "tp_box_id": int(tp_box["box_id"]) if pd.notna(tp_box.get("box_id")) else None,
            "tp_box_top": float(tp_box["box_top"]),
            "tp_box_bottom": float(tp_box["box_bottom"]),
            "tp_target": float(tp_level),
            "tp_level": float(tp_level),
            "stop_loss_mode": self.cfg.stop_loss_mode,
            "sl_tf": self.cfg.sl_tf,
            "sl_level": sl_level,
            "sl_level_date": sl_level_date,
            "sl_level_source": sl_level_source,
            "first_level": sl_level,
            "first_level_date": sl_level_date,
            "first_level_source": sl_level_source,
            "turn_price": float(mva_row["mva_level"]),
            "breakout_week": pd.to_datetime(mva_row.get("breakout_date"), errors="coerce"),
            "mva_level": float(mva_row["mva_level"]),
            "mva_level_type": str(mva_row["mva_level_type"]),
            "mva_turn_date": pd.Timestamp(mva_row["mva_turn_date"]),
            "mva_breakout_date": pd.to_datetime(mva_row.get("breakout_date"), errors="coerce"),
            "dva_level": dva_level,
            "dva_turn_date": dva_turn_date,
            "dva_c1_date": dva_c1_date,
            "dva_c2_date": dva_c2_date,
            "retest_date": retest_date,
        }

    def _select_tp_box(
        self,
        boxes_df: pd.DataFrame,
        entry_date: pd.Timestamp,
        side: str,
        entry_price: float,
    ) -> Optional[tuple[pd.Series, float]]:
        if boxes_df.empty:
            return None
        boxes = boxes_df.copy()
        if bool(self.cfg.enforce_box_state_match):
            valid = {"up", "reverse_up"} if side == "long" else {"down", "reverse_down"}
            filtered = boxes[boxes["trend"].isin(valid)].copy()
            if not filtered.empty:
                boxes = filtered

        current = boxes[(boxes["start_date"] <= entry_date) & (boxes["end_date"].isna() | (boxes["end_date"] >= entry_date))]
        if current.empty:
            current = boxes[boxes["start_date"] <= entry_date]
        if current.empty:
            current = boxes[boxes["start_date"] > entry_date]
        if current.empty:
            return None

        current = current.sort_values(["start_date", "box_id"])
        start_idx = int(current.index[-1])
        ordered = boxes.sort_values(["start_date", "box_id"])
        candidate_indices = [start_idx] + [int(idx) for idx in ordered.index if int(idx) > start_idx]
        for idx in candidate_indices:
            if idx not in boxes.index:
                continue
            row = boxes.loc[idx]
            target = float(row["box_top"] if side == "long" else row["box_bottom"])
            if (side == "long" and target > entry_price) or (side == "short" and target < entry_price):
                return row, target
        return None

    @staticmethod
    def _exit_after_entry(
        dk: pd.DataFrame,
        entry_date: pd.Timestamp,
        side: str,
        sl_level: float,
        tp_level: float,
        *,
        sl_exit_reason: str = "SL_entry_dva_close",
    ) -> Optional[tuple[pd.Timestamp, float, str]]:
        future = dk[dk["Date"] > entry_date].copy()
        if future.empty:
            return None

        for _, row in future.iterrows():
            close = float(row["Close"])
            high = float(row["High"])
            low = float(row["Low"])
            date = pd.Timestamp(row["Date"])
            if side == "long":
                if close < sl_level:
                    return date, close, sl_exit_reason
                if high >= tp_level:
                    return date, close, "TP_box_top"
            else:
                if close > sl_level:
                    return date, close, sl_exit_reason
                if low <= tp_level:
                    return date, close, "TP_box_bottom"

        row = future.iloc[-1]
        return pd.Timestamp(row["Date"]), float(row["Close"]), "FORCED_LAST"


MVAConfig = MVABacktestConfig


class MVAStrategy(BaseStrategy):
    def __init__(self, config: MVABacktestConfig) -> None:
        self.config = config

    def run(self, context: StrategyContext) -> StrategyResult:
        engine = MVA_strategy(replace(self.config, symbol=context.symbol))
        boxes = pd.DataFrame(
            [item.__dict__ if hasattr(item, "__dict__") else dict(item) for item in context.daily_boxes]
        )
        trades = engine.run(
            daily_df=context.daily,
            monthly_df=context.monthly,
            daily_turns=context.daily_turns,
            boxes_df=boxes,
        )
        return StrategyResult(
            trades=trades,
            artifacts=context_artifacts(context),
            diagnostics={"strategy": "MVA", "product": context.product},
        )
