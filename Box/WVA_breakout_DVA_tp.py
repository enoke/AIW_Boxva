# -*- coding: utf-8 -*-
"""
VA Breakout + BOX targets (from boxes_out_w.csv) + Pivot-based re-entry (Long & Short symmetric)

Inputs:
- weekly OHLC csv: Date, Open, High, Low, Close
- daily  OHLC csv: Date, Open, High, Low, Close
- weekly VA csv (VA_detector output): columns include type/support/resistance, turn_date, value
- daily  VA csv (VA_detector output): columns include type/support/resistance, turn_date, value
- boxes_out_w.csv: per-box ranges with start_date/end_date and box_top/box_bottom

Core differences vs v2:
- Take-profit "box target" is taken from the BOX that contains the entry_date:
    Long target  = box_top  of that box
    Short target = box_bottom of that box
  (If no matching box row is found, fallback to weekly VA anchor ± box_h)

All entries/exits execute on NEXT daily open after a signal day (no lookahead).
"""

from dataclasses import dataclass
from typing import Optional, Any, Literal
import pandas as pd
import numpy as np

Side = Literal["long", "short"]


def _to_dt(s) -> pd.Series:
    return pd.to_datetime(s, errors="coerce")


def _load_ohlc(csv_path: str) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    if "Date" not in df.columns:
        raise ValueError(f"OHLC csv must have 'Date' column: {csv_path}")
    df["Date"] = _to_dt(df["Date"])
    df = df.sort_values("Date").reset_index(drop=True)
    return df


def _load_boxes(boxes_csv: str) -> pd.DataFrame:
    b = pd.read_csv(boxes_csv)
    # required fields
    need = ["start_date", "end_date", "box_top", "box_bottom"]
    for col in need:
        if col not in b.columns:
            raise ValueError(f"boxes csv missing column '{col}'")
    b["start_date"] = _to_dt(b["start_date"])
    b["end_date"] = _to_dt(b["end_date"])
    # if end_date is NaT, treat as far future
    b["end_date"] = b["end_date"].fillna(pd.Timestamp.max)
    # sort by start_date
    b = b.sort_values("start_date").reset_index(drop=True)
    return b


def _find_box_for_date(boxes: pd.DataFrame, d: pd.Timestamp) -> Optional[pd.Series]:
    # box contains: start_date <= d <= end_date
    m = (boxes["start_date"] <= d) & (d <= boxes["end_date"])
    if m.any():
        # if multiple, take the last (latest start_date)
        return boxes.loc[m].iloc[-1]
    # fallback: nearest past box
    m2 = boxes["start_date"] <= d
    if m2.any():
        return boxes.loc[m2].iloc[-1]
    return None


def _load_va_any(va_path_or_df: Any,
                 *,
                 date_col: str = "Date",
                 support_col: str = "support",
                 resistance_col: str = "resistance",
                 type_col: str = "type",
                 price_col: str = "price") -> pd.DataFrame:
    """
    Return VA dataframe in "wide event columns" format:
        Date, support, resistance
    with NaN when no pivot event on that date.
    Supports VA_detector outputs with columns: tf, type, turn_date, value.
    """
    if va_path_or_df is None:
        raise ValueError("VA input is None. Provide weekly_va and daily_va (CSV path or DataFrame).")

    if isinstance(va_path_or_df, (str, bytes)):
        va = pd.read_csv(va_path_or_df)
    else:
        va = va_path_or_df.copy()

    cols_lower = {c.lower(): c for c in va.columns}
    if date_col not in va.columns and "turn_date" in cols_lower:
        date_col = cols_lower["turn_date"]
    if price_col not in va.columns and "value" in cols_lower:
        price_col = cols_lower["value"]
    if type_col not in va.columns and "type" in cols_lower:
        type_col = cols_lower["type"]

    if date_col not in va.columns:
        raise ValueError(f"VA data must have '{date_col}' (or 'turn_date') column")

    va[date_col] = _to_dt(va[date_col])
    va = va.sort_values(date_col).reset_index(drop=True)

    # Case A: already wide
    if support_col in va.columns or resistance_col in va.columns:
        out = va[[date_col] + [c for c in [support_col, resistance_col] if c in va.columns]].copy()
        if support_col not in out.columns:
            out[support_col] = np.nan
        if resistance_col not in out.columns:
            out[resistance_col] = np.nan
        return out.rename(columns={date_col: "Date", support_col: "support", resistance_col: "resistance"})

    # Case B: long events
    if type_col in va.columns and price_col in va.columns:
        tmp = va[[date_col, type_col, price_col]].copy()
        tmp[type_col] = tmp[type_col].astype(str).str.lower()
        tmp = tmp[tmp[type_col].isin(["support", "resistance"])].copy()
        piv = tmp.pivot_table(index=date_col, columns=type_col, values=price_col, aggfunc="last").reset_index()
        if "support" not in piv.columns:
            piv["support"] = np.nan
        if "resistance" not in piv.columns:
            piv["resistance"] = np.nan
        return piv.rename(columns={date_col: "Date"})[["Date", "support", "resistance"]]

    raise ValueError("Unrecognized VA format. Provide wide or (Date/type/price) format.")


def _merge_va(base: pd.DataFrame, va_wide: pd.DataFrame) -> pd.DataFrame:
    df = base.merge(va_wide, on="Date", how="left")
    df["last_support"] = df["support"].ffill()
    df["last_resistance"] = df["resistance"].ffill()
    df["support_event"] = df["support"].notna()
    df["resistance_event"] = df["resistance"].notna()
    return df


def _next_daily_index(dk: pd.DataFrame, after_date: pd.Timestamp) -> Optional[int]:
    idx = dk.index[dk["Date"] > after_date]
    return int(idx[0]) if len(idx) else None


def _max_drawdown(series: pd.Series) -> float:
    peak = series.cummax()
    dd = series / peak - 1.0
    return float(dd.min()) if len(dd) else 0.0


@dataclass
class Trade:
    side: Side
    is_reentry: bool
    entry_date: pd.Timestamp
    entry_price: float
    exit_date: pd.Timestamp
    exit_price: float
    reason: str
    pnl: float
    pnl_pct: float
    mae: float
    mae_pct: float
    duration_days: int
    tp_touch_date: Optional[pd.Timestamp] = None
    box_target_at_touch: Optional[float] = None
    reentry_pivot_used: Optional[float] = None
    box_id_at_entry: Optional[int] = None
    box_top_at_entry: Optional[float] = None
    box_bottom_at_entry: Optional[float] = None


class VABreakoutBoxTPReentryBoxesStrategyV3:
    def __init__(self, *, box_h_fallback: float, initial_capital: float = 1.0):
        self.box_h_fallback = float(box_h_fallback)
        self.initial_capital = float(initial_capital)

    def backtest(
        self,
        *,
        weekly_csv: str,
        daily_csv: str,
        weekly_va: Any,
        daily_va: Any,
        boxes_csv: str,
        symbol: str = "SYMBOL",
        force_flat_at_end: bool = True,
    ) -> tuple[pd.DataFrame, pd.DataFrame, dict]:
        wk = _load_ohlc(weekly_csv)
        dk = _load_ohlc(daily_csv)
        boxes = _load_boxes(boxes_csv)

        wva = _load_va_any(weekly_va)
        dva = _load_va_any(daily_va)

        wk = _merge_va(wk, wva)
        dk = _merge_va(dk, dva)

        # align daily start
        dk = dk[dk["Date"] >= wk["Date"].min()].reset_index(drop=True)

        # --- state ---
        in_pos = False
        side: Optional[Side] = None
        is_reentry = False

        entry_idx: Optional[int] = None
        entry_price = np.nan
        entry_date: Optional[pd.Timestamp] = None

        # box snapshot at entry
        box_id_at_entry: Optional[int] = None
        box_top_at_entry: Optional[float] = None
        box_bottom_at_entry: Optional[float] = None

        # weekly anchors fallback snapshot
        entry_weekly_support: Optional[float] = None
        entry_weekly_resistance: Optional[float] = None

        # TP watch
        tp_watch = False
        tp_touch_date: Optional[pd.Timestamp] = None
        box_target_at_touch: Optional[float] = None

        # re-entry waiting state
        waiting_reentry = False

        # re-entry stop pivot level
        reentry_stop_level: Optional[float] = None

        trades: list[Trade] = []
        equity = pd.Series(index=dk["Date"], dtype=float)
        cash = self.initial_capital

        def _mtm(i: int) -> float:
            if not in_pos or entry_idx is None or side is None:
                return cash
            px = float(dk.loc[i, "Close"])
            if side == "long":
                return cash * (px / float(entry_price))
            else:
                return cash * (float(entry_price) / px)

        def _snapshot_entry_box(ed: pd.Timestamp):
            nonlocal box_id_at_entry, box_top_at_entry, box_bottom_at_entry
            b = _find_box_for_date(boxes, ed)
            if b is None:
                box_id_at_entry = None
                box_top_at_entry = None
                box_bottom_at_entry = None
            else:
                box_id_at_entry = int(b["box_id"]) if "box_id" in b.index and pd.notna(b["box_id"]) else None
                box_top_at_entry = float(b["box_top"]) if pd.notna(b["box_top"]) else None
                box_bottom_at_entry = float(b["box_bottom"]) if pd.notna(b["box_bottom"]) else None

        def _snapshot_weekly_anchors(ed: pd.Timestamp):
            nonlocal entry_weekly_support, entry_weekly_resistance
            m = wk["Date"] <= ed
            w2 = wk.loc[m].iloc[-1]
            entry_weekly_support = float(w2["last_support"]) if pd.notna(w2["last_support"]) else None
            entry_weekly_resistance = float(w2["last_resistance"]) if pd.notna(w2["last_resistance"]) else None

        def _get_tp_target() -> Optional[float]:
            # prefer boxes targets; fallback to weekly anchor ± box_h_fallback
            if side == "long":
                if box_top_at_entry is not None:
                    return float(box_top_at_entry)
                if entry_weekly_support is not None:
                    return float(entry_weekly_support) + self.box_h_fallback
            else:
                if box_bottom_at_entry is not None:
                    return float(box_bottom_at_entry)
                if entry_weekly_resistance is not None:
                    return float(entry_weekly_resistance) - self.box_h_fallback
            return None

        # iterate daily
        for i in range(len(dk)):
            drow = dk.loc[i]
            d = pd.Timestamp(drow["Date"])

            # current week row
            wk_mask = wk["Date"] <= d
            if not wk_mask.any():
                equity.iloc[i] = cash
                continue
            wrow = wk.loc[wk_mask].iloc[-1]
            w_date = pd.Timestamp(wrow["Date"])

            w_close = float(wrow["Close"])
            w_sup = wrow["last_support"]
            w_res = wrow["last_resistance"]

            # --- WEEKLY STOP (trend end) ---
            if in_pos and side == "long" and pd.notna(w_sup) and w_close < float(w_sup):
                exit_i = _next_daily_index(dk, d)
                if exit_i is None:
                    exit_i = i
                exit_px = float(dk.loc[exit_i, "Open"])
                exit_d = pd.Timestamp(dk.loc[exit_i, "Date"])
                pnl = exit_px - float(entry_price)
                pnl_pct = pnl / float(entry_price)
                lows = dk.loc[entry_idx:exit_i, "Low"].astype(float)
                mae = float(lows.min() - float(entry_price))
                mae_pct = mae / float(entry_price)
                trades.append(Trade(
                    side="long", is_reentry=is_reentry,
                    entry_date=entry_date, entry_price=float(entry_price),
                    exit_date=exit_d, exit_price=exit_px,
                    reason="weekly_stop",
                    pnl=pnl, pnl_pct=pnl_pct, mae=mae, mae_pct=mae_pct,
                    duration_days=int((exit_d - entry_date).days),
                    tp_touch_date=tp_touch_date,
                    box_target_at_touch=box_target_at_touch,
                    reentry_pivot_used=reentry_stop_level if is_reentry else None,
                    box_id_at_entry=box_id_at_entry,
                    box_top_at_entry=box_top_at_entry,
                    box_bottom_at_entry=box_bottom_at_entry,
                ))
                cash = cash * (exit_px / float(entry_price))
                # reset everything
                in_pos = False
                side = None
                is_reentry = False
                entry_idx = None
                entry_price = np.nan
                entry_date = None
                box_id_at_entry = None
                box_top_at_entry = None
                box_bottom_at_entry = None
                entry_weekly_support = None
                entry_weekly_resistance = None
                tp_watch = False
                tp_touch_date = None
                box_target_at_touch = None
                waiting_reentry = False
                reentry_stop_level = None

            elif in_pos and side == "short" and pd.notna(w_res) and w_close > float(w_res):
                exit_i = _next_daily_index(dk, d)
                if exit_i is None:
                    exit_i = i
                exit_px = float(dk.loc[exit_i, "Open"])
                exit_d = pd.Timestamp(dk.loc[exit_i, "Date"])
                pnl = float(entry_price) - exit_px
                pnl_pct = pnl / float(entry_price)
                highs = dk.loc[entry_idx:exit_i, "High"].astype(float)
                mae = float(float(entry_price) - highs.max())
                mae_pct = mae / float(entry_price)
                trades.append(Trade(
                    side="short", is_reentry=is_reentry,
                    entry_date=entry_date, entry_price=float(entry_price),
                    exit_date=exit_d, exit_price=exit_px,
                    reason="weekly_stop",
                    pnl=pnl, pnl_pct=pnl_pct, mae=mae, mae_pct=mae_pct,
                    duration_days=int((exit_d - entry_date).days),
                    tp_touch_date=tp_touch_date,
                    box_target_at_touch=box_target_at_touch,
                    reentry_pivot_used=reentry_stop_level if is_reentry else None,
                    box_id_at_entry=box_id_at_entry,
                    box_top_at_entry=box_top_at_entry,
                    box_bottom_at_entry=box_bottom_at_entry,
                ))
                cash = cash * (float(entry_price) / exit_px)
                # reset
                in_pos = False
                side = None
                is_reentry = False
                entry_idx = None
                entry_price = np.nan
                entry_date = None
                box_id_at_entry = None
                box_top_at_entry = None
                box_bottom_at_entry = None
                entry_weekly_support = None
                entry_weekly_resistance = None
                tp_watch = False
                tp_touch_date = None
                box_target_at_touch = None
                waiting_reentry = False
                reentry_stop_level = None

            # --- if position exists, handle TP and re-entry stop ---
            if in_pos and entry_idx is not None and side is not None:
                target = _get_tp_target()

                if side == "long":
                    if (not tp_watch) and (target is not None):
                        if float(drow["High"]) >= float(target):
                            tp_watch = True
                            tp_touch_date = d
                            box_target_at_touch = float(target)

                    if tp_watch and bool(drow["resistance_event"]):
                        exit_i = _next_daily_index(dk, d)
                        if exit_i is None:
                            exit_i = i
                        exit_px = float(dk.loc[exit_i, "Open"])
                        exit_d = pd.Timestamp(dk.loc[exit_i, "Date"])
                        pnl = exit_px - float(entry_price)
                        pnl_pct = pnl / float(entry_price)
                        lows = dk.loc[entry_idx:exit_i, "Low"].astype(float)
                        mae = float(lows.min() - float(entry_price))
                        mae_pct = mae / float(entry_price)
                        trades.append(Trade(
                            side="long", is_reentry=is_reentry,
                            entry_date=entry_date, entry_price=float(entry_price),
                            exit_date=exit_d, exit_price=exit_px,
                            reason="tp_daily_resistance",
                            pnl=pnl, pnl_pct=pnl_pct, mae=mae, mae_pct=mae_pct,
                            duration_days=int((exit_d - entry_date).days),
                            tp_touch_date=tp_touch_date,
                            box_target_at_touch=box_target_at_touch,
                            reentry_pivot_used=reentry_stop_level if is_reentry else None,
                            box_id_at_entry=box_id_at_entry,
                            box_top_at_entry=box_top_at_entry,
                            box_bottom_at_entry=box_bottom_at_entry,
                        ))
                        cash = cash * (exit_px / float(entry_price))
                        in_pos = False
                        side = "long"
                        is_reentry = False
                        entry_idx = None
                        entry_price = np.nan
                        entry_date = None
                        box_id_at_entry = None
                        box_top_at_entry = None
                        box_bottom_at_entry = None
                        entry_weekly_support = None
                        entry_weekly_resistance = None
                        tp_watch = False
                        tp_touch_date = None
                        box_target_at_touch = None
                        waiting_reentry = True
                        reentry_stop_level = None

                    if in_pos and is_reentry and pd.notna(reentry_stop_level):
                        if float(drow["Close"]) < float(reentry_stop_level):
                            exit_i = _next_daily_index(dk, d)
                            if exit_i is None:
                                exit_i = i
                            exit_px = float(dk.loc[exit_i, "Open"])
                            exit_d = pd.Timestamp(dk.loc[exit_i, "Date"])
                            pnl = exit_px - float(entry_price)
                            pnl_pct = pnl / float(entry_price)
                            lows = dk.loc[entry_idx:exit_i, "Low"].astype(float)
                            mae = float(lows.min() - float(entry_price))
                            mae_pct = mae / float(entry_price)
                            trades.append(Trade(
                                side="long", is_reentry=True,
                                entry_date=entry_date, entry_price=float(entry_price),
                                exit_date=exit_d, exit_price=exit_px,
                                reason="reentry_support_break",
                                pnl=pnl, pnl_pct=pnl_pct, mae=mae, mae_pct=mae_pct,
                                duration_days=int((exit_d - entry_date).days),
                                tp_touch_date=tp_touch_date,
                                box_target_at_touch=box_target_at_touch,
                                reentry_pivot_used=float(reentry_stop_level),
                                box_id_at_entry=box_id_at_entry,
                                box_top_at_entry=box_top_at_entry,
                                box_bottom_at_entry=box_bottom_at_entry,
                            ))
                            cash = cash * (exit_px / float(entry_price))
                            in_pos = False
                            side = "long"
                            is_reentry = False
                            entry_idx = None
                            entry_price = np.nan
                            entry_date = None
                            box_id_at_entry = None
                            box_top_at_entry = None
                            box_bottom_at_entry = None
                            entry_weekly_support = None
                            entry_weekly_resistance = None
                            tp_watch = False
                            tp_touch_date = None
                            box_target_at_touch = None
                            waiting_reentry = True
                            reentry_stop_level = None

                else:  # short
                    if (not tp_watch) and (target is not None):
                        if float(drow["Low"]) <= float(target):
                            tp_watch = True
                            tp_touch_date = d
                            box_target_at_touch = float(target)

                    if tp_watch and bool(drow["support_event"]):
                        exit_i = _next_daily_index(dk, d)
                        if exit_i is None:
                            exit_i = i
                        exit_px = float(dk.loc[exit_i, "Open"])
                        exit_d = pd.Timestamp(dk.loc[exit_i, "Date"])
                        pnl = float(entry_price) - exit_px
                        pnl_pct = pnl / float(entry_price)
                        highs = dk.loc[entry_idx:exit_i, "High"].astype(float)
                        mae = float(float(entry_price) - highs.max())
                        mae_pct = mae / float(entry_price)
                        trades.append(Trade(
                            side="short", is_reentry=is_reentry,
                            entry_date=entry_date, entry_price=float(entry_price),
                            exit_date=exit_d, exit_price=exit_px,
                            reason="tp_daily_support",
                            pnl=pnl, pnl_pct=pnl_pct, mae=mae, mae_pct=mae_pct,
                            duration_days=int((exit_d - entry_date).days),
                            tp_touch_date=tp_touch_date,
                            box_target_at_touch=box_target_at_touch,
                            reentry_pivot_used=reentry_stop_level if is_reentry else None,
                            box_id_at_entry=box_id_at_entry,
                            box_top_at_entry=box_top_at_entry,
                            box_bottom_at_entry=box_bottom_at_entry,
                        ))
                        cash = cash * (float(entry_price) / exit_px)
                        in_pos = False
                        side = "short"
                        is_reentry = False
                        entry_idx = None
                        entry_price = np.nan
                        entry_date = None
                        box_id_at_entry = None
                        box_top_at_entry = None
                        box_bottom_at_entry = None
                        entry_weekly_support = None
                        entry_weekly_resistance = None
                        tp_watch = False
                        tp_touch_date = None
                        box_target_at_touch = None
                        waiting_reentry = True
                        reentry_stop_level = None

                    if in_pos and is_reentry and pd.notna(reentry_stop_level):
                        if float(drow["Close"]) > float(reentry_stop_level):
                            exit_i = _next_daily_index(dk, d)
                            if exit_i is None:
                                exit_i = i
                            exit_px = float(dk.loc[exit_i, "Open"])
                            exit_d = pd.Timestamp(dk.loc[exit_i, "Date"])
                            pnl = float(entry_price) - exit_px
                            pnl_pct = pnl / float(entry_price)
                            highs = dk.loc[entry_idx:exit_i, "High"].astype(float)
                            mae = float(float(entry_price) - highs.max())
                            mae_pct = mae / float(entry_price)
                            trades.append(Trade(
                                side="short", is_reentry=True,
                                entry_date=entry_date, entry_price=float(entry_price),
                                exit_date=exit_d, exit_price=exit_px,
                                reason="reentry_resistance_break",
                                pnl=pnl, pnl_pct=pnl_pct, mae=mae, mae_pct=mae_pct,
                                duration_days=int((exit_d - entry_date).days),
                                tp_touch_date=tp_touch_date,
                                box_target_at_touch=box_target_at_touch,
                                reentry_pivot_used=float(reentry_stop_level),
                                box_id_at_entry=box_id_at_entry,
                                box_top_at_entry=box_top_at_entry,
                                box_bottom_at_entry=box_bottom_at_entry,
                            ))
                            cash = cash * (float(entry_price) / exit_px)
                            in_pos = False
                            side = "short"
                            is_reentry = False
                            entry_idx = None
                            entry_price = np.nan
                            entry_date = None
                            box_id_at_entry = None
                            box_top_at_entry = None
                            box_bottom_at_entry = None
                            entry_weekly_support = None
                            entry_weekly_resistance = None
                            tp_watch = False
                            tp_touch_date = None
                            box_target_at_touch = None
                            waiting_reentry = True
                            reentry_stop_level = None

            # --- handle entries (when flat) ---
            if not in_pos:
                # (A) Re-entry mode
                if waiting_reentry and side in ("long", "short"):
                    if side == "long":
                        if bool(drow["support_event"]):
                            ent_i = _next_daily_index(dk, d)
                            if ent_i is None:
                                ent_i = i
                            entry_price = float(dk.loc[ent_i, "Open"])
                            entry_date = pd.Timestamp(dk.loc[ent_i, "Date"])
                            entry_idx = ent_i
                            in_pos = True
                            is_reentry = True
                            # snapshots
                            _snapshot_entry_box(entry_date)
                            _snapshot_weekly_anchors(entry_date)
                            reentry_stop_level = float(drow["support"])
                            tp_watch = False
                            tp_touch_date = None
                            box_target_at_touch = None
                            waiting_reentry = False
                    else:
                        if bool(drow["resistance_event"]):
                            ent_i = _next_daily_index(dk, d)
                            if ent_i is None:
                                ent_i = i
                            entry_price = float(dk.loc[ent_i, "Open"])
                            entry_date = pd.Timestamp(dk.loc[ent_i, "Date"])
                            entry_idx = ent_i
                            in_pos = True
                            is_reentry = True
                            _snapshot_entry_box(entry_date)
                            _snapshot_weekly_anchors(entry_date)
                            reentry_stop_level = float(drow["resistance"])
                            tp_watch = False
                            tp_touch_date = None
                            box_target_at_touch = None
                            waiting_reentry = False

                # (B) Trend-start weekly entry
                if (not in_pos) and (not waiting_reentry):
                    wk_pos = wk.index[wk["Date"] == w_date]
                    prev_close = None
                    if len(wk_pos) and int(wk_pos[0]) > 0:
                        prev_close = float(wk.loc[int(wk_pos[0]) - 1, "Close"])

                    # Long breakout above last weekly resistance
                    if (prev_close is not None) and pd.notna(w_res):
                        if (prev_close <= float(w_res)) and (w_close > float(w_res)):
                            ent_i = _next_daily_index(dk, d)
                            if ent_i is None:
                                ent_i = i
                            entry_price = float(dk.loc[ent_i, "Open"])
                            entry_date = pd.Timestamp(dk.loc[ent_i, "Date"])
                            entry_idx = ent_i
                            in_pos = True
                            side = "long"
                            is_reentry = False
                            _snapshot_entry_box(entry_date)
                            _snapshot_weekly_anchors(entry_date)
                            tp_watch = False
                            tp_touch_date = None
                            box_target_at_touch = None
                            reentry_stop_level = None
                            waiting_reentry = False

                    # Short breakdown below last weekly support
                    if (not in_pos) and (prev_close is not None) and pd.notna(w_sup):
                        if (prev_close >= float(w_sup)) and (w_close < float(w_sup)):
                            ent_i = _next_daily_index(dk, d)
                            if ent_i is None:
                                ent_i = i
                            entry_price = float(dk.loc[ent_i, "Open"])
                            entry_date = pd.Timestamp(dk.loc[ent_i, "Date"])
                            entry_idx = ent_i
                            in_pos = True
                            side = "short"
                            is_reentry = False
                            _snapshot_entry_box(entry_date)
                            _snapshot_weekly_anchors(entry_date)
                            tp_watch = False
                            tp_touch_date = None
                            box_target_at_touch = None
                            reentry_stop_level = None
                            waiting_reentry = False

            equity.iloc[i] = _mtm(i)

        # force flat at end
        if force_flat_at_end and in_pos and entry_idx is not None and entry_date is not None and side is not None:
            exit_px = float(dk.loc[len(dk) - 1, "Close"])
            exit_d = pd.Timestamp(dk.loc[len(dk) - 1, "Date"])
            if side == "long":
                pnl = exit_px - float(entry_price)
                pnl_pct = pnl / float(entry_price)
                lows = dk.loc[entry_idx:len(dk) - 1, "Low"].astype(float)
                mae = float(lows.min() - float(entry_price))
                mae_pct = mae / float(entry_price)
                cash = cash * (exit_px / float(entry_price))
            else:
                pnl = float(entry_price) - exit_px
                pnl_pct = pnl / float(entry_price)
                highs = dk.loc[entry_idx:len(dk) - 1, "High"].astype(float)
                mae = float(float(entry_price) - highs.max())
                mae_pct = mae / float(entry_price)
                cash = cash * (float(entry_price) / exit_px)

            trades.append(Trade(
                side=side, is_reentry=is_reentry,
                entry_date=entry_date, entry_price=float(entry_price),
                exit_date=exit_d, exit_price=exit_px,
                reason="force_flat_end",
                pnl=pnl, pnl_pct=pnl_pct, mae=mae, mae_pct=mae_pct,
                duration_days=int((exit_d - entry_date).days),
                tp_touch_date=tp_touch_date,
                box_target_at_touch=box_target_at_touch,
                reentry_pivot_used=reentry_stop_level if is_reentry else None,
                box_id_at_entry=box_id_at_entry,
                box_top_at_entry=box_top_at_entry,
                box_bottom_at_entry=box_bottom_at_entry,
            ))
            in_pos = False

        trades_df = pd.DataFrame([t.__dict__ for t in trades])
        equity_df = equity.to_frame("equity")

        win_rate = float((trades_df["pnl"] > 0).mean()) if len(trades_df) else 0.0
        total_return = float(equity_df["equity"].iloc[-1] / equity_df["equity"].iloc[0] - 1.0)
        days = (equity_df.index.max() - equity_df.index.min()).days
        years = days / 365.25 if days > 0 else 1.0
        cagr = float((equity_df["equity"].iloc[-1] / equity_df["equity"].iloc[0]) ** (1 / years) - 1.0)
        mdd = _max_drawdown(equity_df["equity"])

        summary = {
            "symbol": symbol,
            "start": str(equity_df.index.min().date()),
            "end": str(equity_df.index.max().date()),
            "trades": int(len(trades_df)),
            "win_rate": win_rate,
            "total_return": total_return,
            "cagr": cagr,
            "max_drawdown": mdd,
            "box_h_fallback": self.box_h_fallback,
        }
        return trades_df, equity_df, summary
