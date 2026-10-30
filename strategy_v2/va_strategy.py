
from __future__ import annotations

import pandas as pd
import numpy as np
from dataclasses import dataclass, replace
from typing import Optional, Literal, Dict, Any, Tuple

from .contracts import BaseStrategy, StrategyContext, StrategyResult
from .context import context_artifacts


EntryModeSimple = Literal["breakout", "retest", "new_high_breakout_else_retest", "new_extreme_breakout_else_retest"]
StopTF = Literal["day", "week"]
StopLossMode = Literal["turn_level", "recent_va"]
ExitMode = Literal["box", "tp_pct", "ma"]


@dataclass
class BreakoutSummaryBacktestConfig:
    symbol: Optional[str] = None
    entry_mode: EntryModeSimple = "retest"

    signal_tf: str = "week"
    retest_tf: str = "day"
    post_retest_lookahead_periods: int = 1
    retest_tol: float = 0.0

    # keep architecture close to VA_strategy
    allow_prev_retest_entry: bool = False
    prev_retest_lookback_weeks: int = 0

    sl_tf: StopTF = "week"
    stop_loss_mode: StopLossMode = "recent_va"

    exit_mode: ExitMode = "box"
    tp_pct: float = 0.0
    exit_ma_days: int = 20

    enforce_box_state_match: bool = True
    box_tf: str = "day"

    max_gap_weeks: Optional[int] = 8
    show_summary: bool = False
    include_pending_signals: bool = False


def _to_tz_naive_timestamp(value) -> pd.Timestamp:
    ts = pd.to_datetime(value, errors="coerce")
    if pd.isna(ts):
        return pd.NaT
    if getattr(ts, "tzinfo", None) is not None:
        return ts.tz_localize(None)
    return ts


def _normalize_datetime_series(values: pd.Series) -> pd.Series:
    return pd.to_datetime(values.map(_to_tz_naive_timestamp), errors="coerce")


def build_breakouts_summary_from_va_weekly(
    va_csv: str,
    weekly_csv: str,
    max_gap_weeks: Optional[int] = None,
) -> pd.DataFrame:
    """
    Build a breakout summary from W_VA.csv + WK.csv.

    Output columns:
      turn_date, level_type, level_price, breakout_week, breakout_close,
      breakout_direction, breakout_type, gap_weeks_from_turn_to_breakout,
      bars_from_turn_to_breakout, still_valid, passes_gap_filter
    """
    va = pd.read_csv(va_csv).copy()
    wk = pd.read_csv(weekly_csv).copy()

    # normalize
    va["turn_date"] = _normalize_datetime_series(va["turn_date"])
    wk["Date"] = _normalize_datetime_series(wk["Date"])

    va = va[va["tf"].astype(str).str.lower() == "week"].copy()
    va["type"] = va["type"].astype(str).str.lower().str.strip()
    va = va.rename(columns={"value": "level_price", "type": "level_type"})
    va = va[va["level_type"].isin(["support", "resistance"])].copy()
    va = va.sort_values("turn_date").reset_index(drop=True)
    wk = wk.sort_values("Date").reset_index(drop=True)

    idx_map = {pd.Timestamp(wk.loc[i, "Date"]): i for i in range(len(wk))}
    rows = []

    for _, r in va.iterrows():
        turn_date = pd.Timestamp(r["turn_date"])
        level_type = str(r["level_type"])
        L = float(r["level_price"])

        future = wk[wk["Date"] > turn_date].copy()
        breakout_week = pd.NaT
        breakout_close = np.nan
        breakout_direction = None
        breakout_type = None

        if level_type == "resistance":
            hit = future[future["Close"] > L]
            breakout_direction = "long"
            breakout_type = "close_above_resistance"
        else:
            hit = future[future["Close"] < L]
            breakout_direction = "short"
            breakout_type = "close_below_support"

        if not hit.empty:
            first = hit.iloc[0]
            breakout_week = pd.Timestamp(first["Date"])
            breakout_close = float(first["Close"])

        if pd.notna(breakout_week):
            turn_idx = idx_map.get(turn_date, None)
            bo_idx = idx_map.get(breakout_week, None)
            if turn_idx is not None and bo_idx is not None:
                gap_weeks = int(bo_idx - turn_idx)
                bars_between = int(max(0, bo_idx - turn_idx - 1))
            else:
                gap_weeks = int((breakout_week - turn_date).days // 7)
                bars_between = max(0, gap_weeks - 1)
            still_valid = False
        else:
            gap_weeks = np.nan
            bars_between = np.nan
            still_valid = True

        passes_gap_filter = True
        if max_gap_weeks is not None and pd.notna(gap_weeks):
            passes_gap_filter = int(gap_weeks) <= int(max_gap_weeks)

        rows.append({
            "turn_date": turn_date,
            "level_type": level_type,
            "level_price": L,
            "breakout_week": breakout_week,
            "breakout_close": breakout_close,
            "breakout_direction": breakout_direction,
            "breakout_type": breakout_type,
            "gap_weeks_from_turn_to_breakout": gap_weeks,
            "bars_from_turn_to_breakout": bars_between,
            "still_valid": still_valid,
            "passes_gap_filter": passes_gap_filter,
        })

    out = pd.DataFrame(rows).sort_values(["breakout_week", "turn_date"], na_position="last").reset_index(drop=True)
    return out


class BreakoutSummaryBacktester:
    """
    Input:
      - breakouts_summary DataFrame
      - DK daily data
      - WK weekly data
      - boxes DataFrame (optional, for exit_mode='box')

    Entry modes:
      - breakout: enter at first daily bar OPEN after breakout_week
      - retest:   after breakout, wait for retest of original level L using
                  the same touch-bounce / two-day logic from VA_strategy
      - new_high_breakout_else_retest:
                  long uses breakout when breakout_week is a new weekly high;
                  short uses breakout when breakout_week is a new weekly low;
                  otherwise uses retest

    Exit modes:
      - box:   TP at box_top/box_bottom, SL at original level L
      - tp_pct
      - ma
    """

    def __init__(self, cfg: Optional[BreakoutSummaryBacktestConfig] = None) -> None:
        self.cfg = cfg or BreakoutSummaryBacktestConfig()

    def run(
        self,
        *,
        breakouts_summary: pd.DataFrame,
        daily_csv: Optional[str] = None,
        weekly_csv: Optional[str] = None,
        boxes_csv: Optional[str] = None,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        daily_df: Optional[pd.DataFrame] = None,
        weekly_df: Optional[pd.DataFrame] = None,
        boxes_df: Optional[pd.DataFrame] = None,
    ) -> pd.DataFrame:
        if daily_df is not None:
            dk = self._prepare_daily(daily_df)
        elif daily_csv is not None:
            dk = self._load_daily(daily_csv)
        else:
            raise ValueError("daily_csv or daily_df is required")
        if weekly_df is not None:
            wk = self._prepare_weekly(weekly_df)
        elif weekly_csv is not None:
            wk = self._load_weekly(weekly_csv)
        else:
            raise ValueError("weekly_csv or weekly_df is required")
        if boxes_df is not None:
            boxes_df = self._prepare_boxes(boxes_df)
        elif boxes_csv:
            boxes_df = self._load_boxes(boxes_csv)

        df = breakouts_summary.copy()
        if df.empty:
            return pd.DataFrame()

        df["turn_date"] = _normalize_datetime_series(df["turn_date"])
        va_levels = df[["turn_date", "level_type", "level_price"]].copy()
        va_levels["level_type"] = va_levels["level_type"].astype(str).str.lower().str.strip()
        va_levels["level_price"] = pd.to_numeric(va_levels["level_price"], errors="coerce")
        va_levels = va_levels.dropna(subset=["turn_date", "level_price"]).sort_values("turn_date").reset_index(drop=True)

        df["breakout_week"] = _normalize_datetime_series(df["breakout_week"])
        df = df.dropna(subset=["turn_date", "breakout_week", "level_type", "level_price", "breakout_direction"]).copy()

        start_ts = _to_tz_naive_timestamp(start_date) if start_date is not None else None
        end_ts = _to_tz_naive_timestamp(end_date) if end_date is not None else None

        wk_idx_map = {pd.Timestamp(wk.loc[i, "Date"]): i for i in range(len(wk))}
        week_end_set = set(pd.to_datetime(wk["Date"], errors="coerce").dt.normalize().dropna().tolist())

        def _is_week_end_date(value) -> bool:
            ts = pd.to_datetime(value, errors="coerce")
            return pd.notna(ts) and ts.normalize() in week_end_set

        stop_loss_mode = str(getattr(self.cfg, "stop_loss_mode", "recent_va") or "recent_va").strip().lower()
        if stop_loss_mode not in ("turn_level", "recent_va"):
            raise ValueError("stop_loss_mode must be 'turn_level' or 'recent_va'")
        sl_tf = str(getattr(self.cfg, "sl_tf", "day") or "day").strip().lower()
        if sl_tf in ("daily", "d"):
            sl_tf = "day"
        elif sl_tf in ("weekly", "w"):
            sl_tf = "week"
        if sl_tf not in ("day", "week"):
            raise ValueError("sl_tf must be 'day' or 'week'")

        trades = []
        tol_up = 1.0 + float(self.cfg.retest_tol)
        tol_dn = 1.0 - float(self.cfg.retest_tol)

        def _sl_level_for_date(side: str, check_date: pd.Timestamp, fallback_level: float):
            if stop_loss_mode != "recent_va":
                return float(fallback_level), pd.NaT, "TURN_LEVEL"
            level_type = "support" if side == "long" else "resistance"
            cutoff = _to_tz_naive_timestamp(check_date)
            candidates = va_levels[
                (va_levels["level_type"] == level_type)
                & (va_levels["turn_date"] <= cutoff)
            ]
            if candidates.empty:
                return float(fallback_level), pd.NaT, "TURN_LEVEL_FALLBACK"
            last = candidates.iloc[-1]
            return float(last["level_price"]), pd.Timestamp(last["turn_date"]), "RECENT_VA"

        def _next_signal_bounds(i: int, n: int = 1):
            if i + 1 >= len(wk):
                return None, None
            n = max(int(n), 1)
            end_i = min(i + n, len(wk) - 1)
            return wk.loc[i, "Date"], wk.loc[end_i, "Date"]

        def _days_in_next_period(i: int, n: int = 1):
            start, end = _next_signal_bounds(i, n=n)
            if start is None:
                return None
            return dk[(dk["Date"] > start) & (dk["Date"] <= end)].copy()

        def _new_extreme_info(breakout_i: int, side: str) -> tuple[bool, str, float, float]:
            if breakout_i <= 0:
                return False, "", np.nan, np.nan
            if side == "long":
                col = "High" if "High" in wk.columns else "Close"
                current_value = pd.to_numeric(pd.Series([wk.loc[breakout_i, col]]), errors="coerce").iloc[0]
                prior_extreme = pd.to_numeric(wk.loc[:breakout_i - 1, col], errors="coerce").max()
                ok = pd.notna(current_value) and pd.notna(prior_extreme) and float(current_value) > float(prior_extreme)
                return bool(ok), f"weekly_{col.lower()}_new_high", float(current_value) if pd.notna(current_value) else np.nan, float(prior_extreme) if pd.notna(prior_extreme) else np.nan

            col = "Low" if "Low" in wk.columns else "Close"
            current_value = pd.to_numeric(pd.Series([wk.loc[breakout_i, col]]), errors="coerce").iloc[0]
            prior_extreme = pd.to_numeric(wk.loc[:breakout_i - 1, col], errors="coerce").min()
            ok = pd.notna(current_value) and pd.notna(prior_extreme) and float(current_value) < float(prior_extreme)
            return bool(ok), f"weekly_{col.lower()}_new_low", float(current_value) if pd.notna(current_value) else np.nan, float(prior_extreme) if pd.notna(prior_extreme) else np.nan

        def _find_box_for_date(d: pd.Timestamp, side: Optional[str] = None, signal_trend: Optional[str] = None):
            if boxes_df is None or boxes_df.empty:
                return None
            _d = _to_tz_naive_timestamp(d)
            b = boxes_df.copy()

            if bool(getattr(self.cfg, "enforce_box_state_match", True)) and (side in ("long", "short")):
                col = None
                if "trend" in b.columns:
                    col = "trend"
                elif "state" in b.columns:
                    col = "state"
                if col is not None:
                    sig = str(signal_trend).strip().lower() if signal_trend is not None else ""
                    series = b[col].astype(str).str.strip().str.lower()
                    if sig == "reverse_up":
                        valid_states = {"up"}
                    elif sig == "reverse_down":
                        valid_states = {"down"}
                    else:
                        valid_states = {"up", "reverse_up"} if side == "long" else {"down", "reverse_down"}
                    b = b[series.isin(valid_states)].copy()
                    if b.empty:
                        return None

            m = (b["start_date"] <= _d) & (b["end_date"].isna() | (b["end_date"] >= _d))
            if m.any():
                return b[m].iloc[-1].to_dict()

            m2 = (b["start_date"] <= _d)
            if m2.any():
                return b[m2].iloc[-1].to_dict()
            return None

        def _exit_by_box_tp(entry_date: pd.Timestamp, side: str, entry_price: float, sl_level: float, tp_target: float):
            future = dk[dk["Date"] > entry_date].copy()
            if future.empty:
                return None
            last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, entry_date, sl_level)
            for _, r in future.iterrows():
                c = float(r["Close"])
                h = float(r["High"])
                l = float(r["Low"])
                check_sl = sl_tf == "day" or (sl_tf == "week" and _is_week_end_date(r["Date"]))
                if check_sl:
                    last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, r["Date"], sl_level)
                if side == "long":
                    if check_sl and c < last_sl_level:
                        return (r["Date"], c, "SL_turn_level_break", last_sl_level, last_sl_date, last_sl_source)
                    if h >= float(tp_target):
                        return (r["Date"], c, "TP_box_top", last_sl_level, last_sl_date, last_sl_source)
                else:
                    if check_sl and c > last_sl_level:
                        return (r["Date"], c, "SL_turn_level_break", last_sl_level, last_sl_date, last_sl_source)
                    if l <= float(tp_target):
                        return (r["Date"], c, "TP_box_bottom", last_sl_level, last_sl_date, last_sl_source)
            r = future.iloc[-1]
            return (r["Date"], float(r["Close"]), "FORCED_LAST", last_sl_level, last_sl_date, last_sl_source)

        def _exit_by_tp(entry_date: pd.Timestamp, side: str, entry_price: float, sl_level: float):
            future = dk[dk["Date"] > entry_date].copy()
            if future.empty:
                return None
            target = entry_price * (1 + float(self.cfg.tp_pct)) if side == "long" else entry_price * (1 - float(self.cfg.tp_pct))
            last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, entry_date, sl_level)
            for _, r in future.iterrows():
                c = float(r["Close"])
                check_sl = sl_tf == "day" or (sl_tf == "week" and _is_week_end_date(r["Date"]))
                if check_sl:
                    last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, r["Date"], sl_level)
                if side == "long":
                    if check_sl and c < last_sl_level:
                        return (r["Date"], c, "SL_turn_level_break", last_sl_level, last_sl_date, last_sl_source)
                    if c >= target:
                        return (r["Date"], c, "TP_pct", last_sl_level, last_sl_date, last_sl_source)
                else:
                    if check_sl and c > last_sl_level:
                        return (r["Date"], c, "SL_turn_level_break", last_sl_level, last_sl_date, last_sl_source)
                    if c <= target:
                        return (r["Date"], c, "TP_pct", last_sl_level, last_sl_date, last_sl_source)
            r = future.iloc[-1]
            return (r["Date"], float(r["Close"]), "FORCED_LAST", last_sl_level, last_sl_date, last_sl_source)

        def _exit_by_ma(entry_date: pd.Timestamp, side: str, sl_level: float):
            col_s = f"EXIT_SMA{int(self.cfg.exit_ma_days)}"
            col_ps = f"prev_EXIT_SMA{int(self.cfg.exit_ma_days)}"
            future = dk[dk["Date"] > entry_date].copy()
            if future.empty:
                return None
            last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, entry_date, sl_level)
            for _, r in future.iterrows():
                c = float(r["Close"])
                pc = float(r["prev_Close"]) if not pd.isna(r["prev_Close"]) else None
                s = float(r[col_s]) if not pd.isna(r[col_s]) else None
                ps = float(r[col_ps]) if not pd.isna(r[col_ps]) else None

                check_sl = sl_tf == "day" or (sl_tf == "week" and _is_week_end_date(r["Date"]))
                if check_sl:
                    last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, r["Date"], sl_level)
                    if (side == "long" and c < last_sl_level) or (side == "short" and c > last_sl_level):
                        return (r["Date"], c, "SL_turn_level_break", last_sl_level, last_sl_date, last_sl_source)

                if s is None or ps is None or pc is None:
                    continue
                if side == "long":
                    if (pc >= ps) and (c < s):
                        return (r["Date"], c, f"MA{int(self.cfg.exit_ma_days)}_cross", last_sl_level, last_sl_date, last_sl_source)
                else:
                    if (pc <= ps) and (c > s):
                        return (r["Date"], c, f"MA{int(self.cfg.exit_ma_days)}_cross", last_sl_level, last_sl_date, last_sl_source)
            r = future.iloc[-1]
            return (r["Date"], float(r["Close"]), "FORCED_LAST", last_sl_level, last_sl_date, last_sl_source)

        for _, b in df.iterrows():
            gap_weeks = b.get("gap_weeks_from_turn_to_breakout", np.nan)
            if self.cfg.max_gap_weeks is not None and pd.notna(gap_weeks) and int(gap_weeks) > int(self.cfg.max_gap_weeks):
                continue

            breakout_week = pd.Timestamp(b["breakout_week"])
            turn_date = pd.Timestamp(b["turn_date"])
            L = float(b["level_price"])
            side = str(b["breakout_direction"]).lower().strip()
            level_type = str(b["level_type"]).lower().strip()

            breakout_idx = wk_idx_map.get(breakout_week, None)
            if breakout_idx is None:
                continue

            # entry
            entry_date = None
            entry_price = None
            retest_mode = None
            trigger_date = None
            configured_entry_mode = str(self.cfg.entry_mode).strip().lower()
            new_extreme_at_breakout = False
            new_extreme_basis = ""
            new_extreme_value = np.nan
            prior_extreme_value = np.nan

            if configured_entry_mode in ("new_high_breakout_else_retest", "new_extreme_breakout_else_retest"):
                new_extreme_at_breakout, new_extreme_basis, new_extreme_value, prior_extreme_value = _new_extreme_info(breakout_idx, side)
                effective_entry_mode = "breakout" if new_extreme_at_breakout else "retest"
            elif configured_entry_mode in ("breakout", "retest"):
                effective_entry_mode = configured_entry_mode
            else:
                raise ValueError(
                    "entry_mode must be 'breakout', 'retest', "
                    "'new_high_breakout_else_retest', or 'new_extreme_breakout_else_retest'"
                )

            if effective_entry_mode == "breakout":
                future = dk[dk["Date"] > breakout_week].copy()
                if future.empty:
                    continue
                d0 = future.iloc[0]
                trigger_date = pd.Timestamp(d0["Date"])
                entry_date = trigger_date
                entry_price = float(d0["Open"]) if not pd.isna(d0.get("Open", np.nan)) else float(d0["Close"])
                retest_mode = "BREAKOUT_NEXT_OPEN"
            else:
                # retest
                n_post = int(getattr(self.cfg, "post_retest_lookahead_periods", 1))
                window = _days_in_next_period(breakout_idx, n_post)
                if window is None or window.empty:
                    continue

                if side == "long":
                    condA = (window["Low"] <= L * tol_up) & (window["Close"] > window["Open"]) & (window["Close"] > L)
                else:
                    condA = (window["High"] >= L * tol_dn) & (window["Close"] < window["Open"]) & (window["Close"] < L)

                if condA.any():
                    r = window[condA].iloc[0]
                    trigger_date = pd.Timestamp(r["Date"])
                    entry_date = trigger_date
                    entry_price = float(r["Close"])
                    retest_mode = "A_touch_bounce"
                else:
                    found = False
                    for i2 in range(len(window) - 1):
                        d1 = window.iloc[i2]
                        d2 = window.iloc[i2 + 1]
                        if side == "long":
                            if (d1["Open"] > d1["Close"] and d1["Close"] < L) and (d2["Open"] < d2["Close"] and d2["Close"] > L):
                                trigger_date = pd.Timestamp(d2["Date"])
                                entry_date = trigger_date
                                entry_price = float(d2["Close"])
                                retest_mode = "B_two_day"
                                found = True
                                break
                        else:
                            if (d1["Open"] < d1["Close"] and d1["Close"] > L) and (d2["Open"] > d2["Close"] and d2["Close"] < L):
                                trigger_date = pd.Timestamp(d2["Date"])
                                entry_date = trigger_date
                                entry_price = float(d2["Close"])
                                retest_mode = "B_two_day"
                                found = True
                                break
                    if not found:
                        continue

            if entry_date is None or entry_price is None:
                continue

            if start_ts is not None and entry_date < start_ts:
                continue
            if end_ts is not None and entry_date > end_ts:
                continue

            tp_box_id = None
            tp_box_top = None
            tp_box_bottom = None
            tp_target = None

            if self.cfg.exit_mode == "box":
                bx = _find_box_for_date(entry_date, side=side, signal_trend=None)
                if bx is None:
                    continue
                tp_box_id = int(bx.get("box_id")) if bx.get("box_id") is not None and not pd.isna(bx.get("box_id")) else None
                tp_box_top = float(bx.get("box_top")) if bx.get("box_top") is not None and not pd.isna(bx.get("box_top")) else None
                tp_box_bottom = float(bx.get("box_bottom")) if bx.get("box_bottom") is not None and not pd.isna(bx.get("box_bottom")) else None
                tp_target = tp_box_top if side == "long" else tp_box_bottom

                unfavorable = True
                if tp_target is not None and not pd.isna(tp_target):
                    unfavorable = (side == "long" and float(tp_target) <= float(entry_price)) or (side == "short" and float(tp_target) >= float(entry_price))
                if unfavorable:
                    bs = boxes_df.sort_values("start_date").reset_index(drop=True).copy()
                    cur_idx = None
                    if tp_box_id is not None and "box_id" in bs.columns:
                        m = (bs["box_id"] == tp_box_id)
                        if m.any():
                            cur_idx = int(bs.index[m][0])
                    if cur_idx is None:
                        m2 = (bs["start_date"] <= pd.to_datetime(entry_date))
                        cur_idx = int(bs.index[m2][-1]) if m2.any() else -1
                    found2 = False
                    for j in range(cur_idx + 1, len(bs)):
                        row = bs.iloc[j].to_dict()
                        _tgt = row.get("box_top") if side == "long" else row.get("box_bottom")
                        if _tgt is None or pd.isna(_tgt):
                            continue
                        _tgt = float(_tgt)
                        if (side == "long" and _tgt > float(entry_price)) or (side == "short" and _tgt < float(entry_price)):
                            tp_box_id = int(row.get("box_id")) if row.get("box_id") is not None and not pd.isna(row.get("box_id")) else tp_box_id
                            tp_box_top = float(row.get("box_top")) if row.get("box_top") is not None and not pd.isna(row.get("box_top")) else tp_box_top
                            tp_box_bottom = float(row.get("box_bottom")) if row.get("box_bottom") is not None and not pd.isna(row.get("box_bottom")) else tp_box_bottom
                            tp_target = _tgt
                            found2 = True
                            break
                    if not found2:
                        continue
                exit_pack = _exit_by_box_tp(entry_date, side, float(entry_price), L, float(tp_target))
            elif self.cfg.exit_mode == "tp_pct":
                exit_pack = _exit_by_tp(entry_date, side, float(entry_price), L)
            else:
                exit_pack = _exit_by_ma(entry_date, side, L)

            if exit_pack is None:
                continue

            exit_date, exit_price, exit_reason, sl_level, sl_level_date, sl_level_source = exit_pack
            if pd.isna(sl_level_date):
                sl_level_date = turn_date
            pnl = (float(exit_price) - float(entry_price)) if side == "long" else (float(entry_price) - float(exit_price))
            pnl_pct = (pnl / float(entry_price)) * 100.0

            trades.append({
                "symbol": self.cfg.symbol,
                "entry_mode": self.cfg.entry_mode,
                "effective_entry_mode": effective_entry_mode,
                "new_extreme_at_breakout": new_extreme_at_breakout,
                "new_extreme_basis": new_extreme_basis,
                "new_extreme_value": new_extreme_value,
                "prior_extreme_value": prior_extreme_value,
                "direction": side,
                "turn_date": turn_date,
                "level_type": level_type,
                "level_price": L,
                "breakout_week": breakout_week,
                "breakout_type": b.get("breakout_type"),
                "gap_weeks_from_turn_to_breakout": gap_weeks,
                "bars_from_turn_to_breakout": b.get("bars_from_turn_to_breakout", np.nan),
                "trigger_date": trigger_date,
                "entry_date": entry_date,
                "entry_price": float(entry_price),
                "retest_mode": retest_mode,
                "exit_mode": self.cfg.exit_mode,
                "tp_box_id": tp_box_id,
                "tp_box_top": tp_box_top,
                "tp_box_bottom": tp_box_bottom,
                "tp_target": tp_target,
                "stop_loss_mode": stop_loss_mode,
                "sl_level": sl_level,
                "sl_level_date": sl_level_date,
                "sl_level_source": sl_level_source,
                "first_level": sl_level,
                "first_level_date": sl_level_date,
                "first_level_source": sl_level_source,
                "exit_date": exit_date,
                "exit_price": float(exit_price),
                "exit_reason": exit_reason,
                "pnl": float(pnl),
                "pnl_pct": float(pnl_pct),
                "holding_days": int((pd.Timestamp(exit_date) - pd.Timestamp(entry_date)).days),
            })

        out = pd.DataFrame(trades)
        if not out.empty:
            out = out.sort_values(["entry_date", "exit_date"]).reset_index(drop=True)
        return out

    def _load_daily(self, path: str) -> pd.DataFrame:
        return self._prepare_daily(pd.read_csv(path))

    def _prepare_daily(self, frame: pd.DataFrame) -> pd.DataFrame:
        dk = frame.copy()
        dk["Date"] = _normalize_datetime_series(dk["Date"])
        dk = dk.sort_values("Date").reset_index(drop=True)
        ma = int(self.cfg.exit_ma_days)
        dk[f"EXIT_SMA{ma}"] = dk["Close"].rolling(ma, min_periods=ma).mean()
        dk["prev_Close"] = dk["Close"].shift(1)
        dk[f"prev_EXIT_SMA{ma}"] = dk[f"EXIT_SMA{ma}"].shift(1)
        return dk

    def _load_weekly(self, path: str) -> pd.DataFrame:
        return self._prepare_weekly(pd.read_csv(path))

    def _prepare_weekly(self, frame: pd.DataFrame) -> pd.DataFrame:
        wk = frame.copy()
        wk["Date"] = _normalize_datetime_series(wk["Date"])
        for c in ["Open", "High", "Low", "Close"]:
            if c in wk.columns:
                wk[c] = pd.to_numeric(wk[c], errors="coerce")
        wk = wk.sort_values("Date").reset_index(drop=True)
        return wk

    def _load_boxes(self, path: str) -> pd.DataFrame:
        return self._prepare_boxes(pd.read_csv(path))

    def _prepare_boxes(self, frame: pd.DataFrame) -> pd.DataFrame:
        b = frame.copy()
        for c in ["anchor_date", "start_date", "end_date", "touch_confirm_date", "break_confirm_date", "progress_confirm_date"]:
            if c in b.columns:
                b[c] = _normalize_datetime_series(b[c])
        if "end_date" not in b.columns:
            b["end_date"] = pd.NaT
        b = b.sort_values(["start_date", "box_id"]).reset_index(drop=True)
        return b


def summarize_trades(trades_df: pd.DataFrame) -> Dict[str, Any]:
    if trades_df is None or trades_df.empty:
        return {
            "trades": 0,
            "win_rate_pct": None,
            "sum_pnl_pct": None,
            "compounded_ret_pct": None,
            "profit_factor": None,
            "max_drawdown_pct": None,
            "avg_holding_days": None,
            "avg_pnl_per_trade_pct": None,
            "long_trades": 0,
            "short_trades": 0,
        }

    df = trades_df.copy()
    pnl_pct = df["pnl_pct"].astype(float)
    pnl = pnl_pct / 100.0

    equity = (1.0 + pnl).cumprod()
    peak = equity.cummax()
    dd = (equity / peak) - 1.0
    max_dd = float(dd.min()) if len(dd) else 0.0

    wins = pnl[pnl > 0].sum()
    losses = -pnl[pnl < 0].sum()
    if losses > 0:
        pf = float(wins / losses)
    elif wins > 0:
        pf = float("inf")
    else:
        pf = None

    return {
        "trades": int(len(df)),
        "win_rate_pct": round(float((pnl > 0).mean() * 100.0), 2),
        "sum_pnl_pct": round(float(pnl_pct.sum()), 2),
        "compounded_ret_pct": round(float((equity.iloc[-1] - 1.0) * 100.0), 2),
        "profit_factor": ("inf" if pf == float("inf") else (round(pf, 3) if pf is not None else None)),
        "max_drawdown_pct": round(float(max_dd * 100.0), 2),
        "avg_holding_days": round(float(df["holding_days"].mean()), 2),
        "avg_pnl_per_trade_pct": round(float(pnl_pct.mean()), 3),
        "long_trades": int((df["direction"] == "long").sum()),
        "short_trades": int((df["direction"] == "short").sum()),
    }


def run_breakout_and_retest_modes(
    *,
    breakouts_summary: pd.DataFrame,
    daily_csv: str,
    weekly_csv: str,
    boxes_csv: Optional[str],
    base_cfg: BreakoutSummaryBacktestConfig,
    start_date: str,
    end_date: str,
) -> Dict[str, Any]:
    out: Dict[str, Any] = {"per_mode": {}}
    for mode in ("breakout", "retest"):
        cfg = BreakoutSummaryBacktestConfig(**{**base_cfg.__dict__, "entry_mode": mode})
        bt = BreakoutSummaryBacktester(cfg)
        trades_df = bt.run(
            breakouts_summary=breakouts_summary,
            daily_csv=daily_csv,
            weekly_csv=weekly_csv,
            boxes_csv=boxes_csv,
            start_date=start_date,
            end_date=end_date,
        )
        out["per_mode"][mode] = {
            "trades_df": trades_df,
            "summary": summarize_trades(trades_df),
        }
    return out


VAConfig = BreakoutSummaryBacktestConfig


def _pending_va_signals(
    context: StrategyContext,
    config: BreakoutSummaryBacktestConfig,
    trades: pd.DataFrame,
) -> pd.DataFrame:
    if not bool(config.include_pending_signals) or context.breakout_summary.empty:
        return pd.DataFrame()

    weekly = context.weekly.copy()
    daily = context.daily.copy()
    weekly["Date"] = _normalize_datetime_series(weekly["Date"])
    daily["Date"] = _normalize_datetime_series(daily["Date"])
    weekly = weekly.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)
    daily = daily.dropna(subset=["Date"]).sort_values("Date").reset_index(drop=True)
    weekly_index = {
        pd.Timestamp(value): index for index, value in enumerate(weekly["Date"])
    }

    entered: set[tuple[pd.Timestamp, pd.Timestamp, str, float]] = set()
    if trades is not None and not trades.empty:
        for row in trades.itertuples(index=False):
            turn_date = _to_tz_naive_timestamp(getattr(row, "turn_date", pd.NaT))
            breakout_week = _to_tz_naive_timestamp(
                getattr(row, "breakout_week", pd.NaT)
            )
            side = str(
                getattr(row, "direction", getattr(row, "side", ""))
            ).strip().lower()
            level = pd.to_numeric(
                pd.Series(
                    [
                        getattr(
                            row,
                            "level_price",
                            getattr(row, "break_level", np.nan),
                        )
                    ]
                ),
                errors="coerce",
            ).iloc[0]
            if pd.notna(turn_date) and pd.notna(breakout_week) and pd.notna(level):
                entered.add(
                    (
                        pd.Timestamp(turn_date),
                        pd.Timestamp(breakout_week),
                        side,
                        float(level),
                    )
                )

    rows: list[dict[str, Any]] = []
    summary = context.breakout_summary.copy()
    summary["turn_date"] = _normalize_datetime_series(summary["turn_date"])
    summary["breakout_week"] = _normalize_datetime_series(summary["breakout_week"])
    summary = summary.dropna(
        subset=[
            "turn_date",
            "breakout_week",
            "level_price",
            "breakout_direction",
        ]
    )
    for breakout in summary.itertuples(index=False):
        gap_weeks = getattr(breakout, "gap_weeks_from_turn_to_breakout", np.nan)
        if (
            config.max_gap_weeks is not None
            and pd.notna(gap_weeks)
            and int(gap_weeks) > int(config.max_gap_weeks)
        ):
            continue

        turn_date = pd.Timestamp(breakout.turn_date)
        breakout_week = pd.Timestamp(breakout.breakout_week)
        side = str(breakout.breakout_direction).strip().lower()
        level = float(breakout.level_price)
        key = (turn_date, breakout_week, side, level)
        if key in entered:
            continue

        breakout_index = weekly_index.get(breakout_week)
        if breakout_index is None:
            continue
        configured_mode = str(config.entry_mode).strip().lower()
        effective_mode = configured_mode
        if configured_mode in (
            "new_high_breakout_else_retest",
            "new_extreme_breakout_else_retest",
        ):
            if breakout_index <= 0:
                effective_mode = "retest"
            elif side == "long":
                column = "High" if "High" in weekly.columns else "Close"
                current = pd.to_numeric(
                    pd.Series([weekly.loc[breakout_index, column]]),
                    errors="coerce",
                ).iloc[0]
                previous = pd.to_numeric(
                    weekly.loc[: breakout_index - 1, column],
                    errors="coerce",
                ).max()
                effective_mode = (
                    "breakout"
                    if pd.notna(current)
                    and pd.notna(previous)
                    and float(current) > float(previous)
                    else "retest"
                )

        if effective_mode == "breakout":
            if bool((daily["Date"] > breakout_week).any()):
                continue
            status = "pending_va_breakout_next_open"
        elif effective_mode == "retest":
            periods = max(int(config.post_retest_lookahead_periods), 1)
            if breakout_index + periods < len(weekly):
                continue
            available_end = pd.Timestamp(weekly["Date"].max())
            window = daily[
                (daily["Date"] > breakout_week) & (daily["Date"] <= available_end)
            ].copy()
            tolerance_up = 1.0 + float(config.retest_tol)
            tolerance_down = 1.0 - float(config.retest_tol)
            found = False
            if not window.empty:
                if side == "long":
                    condition = (
                        (window["Low"] <= level * tolerance_up)
                        & (window["Close"] > window["Open"])
                        & (window["Close"] > level)
                    )
                else:
                    condition = (
                        (window["High"] >= level * tolerance_down)
                        & (window["Close"] < window["Open"])
                        & (window["Close"] < level)
                    )
                found = bool(condition.any())
                if not found:
                    for index in range(len(window) - 1):
                        first = window.iloc[index]
                        second = window.iloc[index + 1]
                        if side == "long":
                            found = bool(
                                first["Open"] > first["Close"]
                                and first["Close"] < level
                                and second["Open"] < second["Close"]
                                and second["Close"] > level
                            )
                        else:
                            found = bool(
                                first["Open"] < first["Close"]
                                and first["Close"] > level
                                and second["Open"] > second["Close"]
                                and second["Close"] < level
                            )
                        if found:
                            break
            if found:
                continue
            status = "pending_va_retest"
        else:
            continue

        rows.append(
            {
                "record_type": "pending_breakout",
                "signal_status": status,
                "signal_date": breakout_week,
                "turn_date": turn_date,
                "breakout_week": breakout_week,
                "breakout_type": getattr(breakout, "breakout_type", ""),
                "direction": side,
                "side": side,
                "level_type": str(getattr(breakout, "level_type", "")),
                "level_price": level,
                "break_level": level,
                "entry_mode": configured_mode,
                "effective_entry_mode": effective_mode,
                "entry_reason": "PENDING_VA_ENTRY",
                "entry_date": pd.NaT,
                "entry_price": pd.NA,
            }
        )
    return pd.DataFrame(rows)


class VAStrategy(BaseStrategy):
    def __init__(self, config: BreakoutSummaryBacktestConfig) -> None:
        self.config = config

    def run(self, context: StrategyContext) -> StrategyResult:
        engine = BreakoutSummaryBacktester(
            replace(self.config, symbol=context.symbol)
        )
        source_boxes = (
            context.weekly_boxes
            if str(self.config.box_tf).strip().lower() == "week"
            else context.daily_boxes
        )
        boxes = pd.DataFrame(
            [item.__dict__ if hasattr(item, "__dict__") else dict(item) for item in source_boxes]
        )
        trades = engine.run(
            breakouts_summary=context.breakout_summary,
            daily_df=context.daily,
            weekly_df=context.weekly,
            boxes_df=boxes if not boxes.empty else None,
        )
        pending_signals = _pending_va_signals(context, self.config, trades)
        return StrategyResult(
            trades=trades,
            pending_signals=pending_signals,
            artifacts=context_artifacts(context),
            diagnostics={"strategy": "VA", "product": context.product},
        )
