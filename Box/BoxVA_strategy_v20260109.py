
from __future__ import annotations

import pandas as pd
import numpy as np
from typing import Optional, Tuple, Dict, Any, List


def backtest_box_va_retest_strategy_runtime(
    *,
    daily_csv: str,
    boxes: List[Any],
    weekly_turns: pd.DataFrame,
    daily_turns: Optional[pd.DataFrame] = None,
    tp_tolerance: float = 0.0,
    retest_tolerance: float = 0.0,
    TP_method: str = "level",
    box_break_rule: str = "trend_direction_only",
    allow_sameweek_va: bool = True,
    allow_stop_and_reverse_sameweek: bool = True,
    max_pending_weeks: Optional[int] = 5,
    encoding: Optional[str] = None,
    out_trades_path: Optional[str] = None,
    ) -> pd.DataFrame:
    """
    Version: NO touched_top/touched_bottom filter.
    Keep:
      - tp_hit per box: once a trade triggered from a box hits TP, the same box won't generate new entries.
      - max_pending_weeks: pending setups expire after N weeks to prevent blocking.
    """

    # --- new options ---
    TP_method_l = (TP_method or "level").lower().strip()
    if TP_method_l in ("touchclose", "touch_close", "close", "c"):
        TP_method_l = "touch_close"
    elif TP_method_l in ("level", "tp_level", "price_level"):
        TP_method_l = "level"
    else:
        raise ValueError("TP_method must be 'touch_close' or 'level'")

    box_break_rule_l = (box_break_rule or "trend_direction_only").lower().strip()
    if box_break_rule_l in ("trend_direction_only", "trend_only", "direction_only", "trend"):
        box_break_rule_l = "trend_direction_only"
    elif box_break_rule_l in ("any", "any_edge", "no_limit", "all"):
        box_break_rule_l = "any"
    else:
        raise ValueError("box_break_rule must be 'trend_direction_only' or 'any'")

    # 0) Load daily OHLC
    dk = pd.read_csv(daily_csv, encoding=encoding, parse_dates=["Date"])
    dk.columns = [c.strip() for c in dk.columns]
    dk["Date"] = pd.to_datetime(dk["Date"], errors="coerce")
    dk = dk.sort_values("Date").reset_index(drop=True)
    for col in ["Open", "High", "Low", "Close"]:
        dk[col] = pd.to_numeric(dk[col], errors="coerce")
    dk = dk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).reset_index(drop=True)

    # 1) Weekly OHLC (W-FRI)
    x = dk.set_index("Date")[["Open","High","Low","Close"]]
    wk = (
        x.resample("W-FRI")
        .agg(Open=("Open","first"), High=("High","max"), Low=("Low","min"), Close=("Close","last"))
        .dropna()
        .reset_index()
    )
    wk["Date"] = pd.to_datetime(wk["Date"])
    wk = wk.sort_values("Date").reset_index(drop=True)

    wk_dates = np.array(wk["Date"].values, dtype="datetime64[ns]")
    wk_close_map = dict(zip(wk["Date"].map(pd.Timestamp), wk["Close"].astype(float)))

    def map_week_end(d: pd.Timestamp) -> pd.Timestamp:
        pos = wk_dates.searchsorted(np.datetime64(pd.Timestamp(d)), side="left")
        if pos >= len(wk_dates):
            pos = len(wk_dates)-1
        return pd.Timestamp(wk_dates[pos])

    dk["week_end"] = dk["Date"].map(map_week_end)

    # 2) boxes -> df
    boxes_df = pd.DataFrame([b.__dict__ if hasattr(b, "__dict__") else dict(b) for b in boxes])

    need = {"box_id","trend","start_date","end_date","box_top","box_bottom","box_h"}
    miss = need - set(boxes_df.columns)
    if miss:
        raise ValueError(f"boxes missing columns: {miss}")

    boxes_df["box_id"] = pd.to_numeric(boxes_df["box_id"], errors="coerce")
    boxes_df["trend"] = boxes_df["trend"].astype(str).str.strip().str.lower()
    boxes_df["start_date"] = pd.to_datetime(boxes_df["start_date"], errors="coerce")
    boxes_df["end_date"] = pd.to_datetime(boxes_df["end_date"], errors="coerce").fillna(dk["Date"].iloc[-1])
    for col in ["box_top","box_bottom","box_h"]:
        boxes_df[col] = pd.to_numeric(boxes_df[col], errors="coerce")

    boxes_df = boxes_df.dropna(subset=["box_id","start_date","end_date","box_top","box_bottom","box_h"]).sort_values("start_date").reset_index(drop=True)

    if "tp_hit" not in boxes_df.columns:
        boxes_df["tp_hit"] = False
    if "tp_hit_date" not in boxes_df.columns:
        boxes_df["tp_hit_date"] = pd.NaT

    boxes_by_id: Dict[int, pd.Series] = {int(r["box_id"]): r for _, r in boxes_df.iterrows()}
    box_id_to_row = {int(r["box_id"]): i for i, r in boxes_df.iterrows()}

    def active_box(date: pd.Timestamp) -> Optional[pd.Series]:
        m = boxes_df[(boxes_df["start_date"] <= date) & (boxes_df["end_date"] >= date)]
        if not m.empty:
            return m.iloc[-1]
        m = boxes_df[boxes_df["start_date"] <= date]
        return None if m.empty else m.iloc[-1]

    # 3) WVA
    wva = weekly_turns.copy()
    wva.columns = [c.strip() for c in wva.columns]
    if not {"type","turn_date","value"}.issubset(wva.columns):
        raise ValueError("weekly_turns must contain columns: type, turn_date, value")
    wva["type"] = wva["type"].astype(str).str.lower().str.strip()
    wva["turn_date"] = pd.to_datetime(wva["turn_date"], errors="coerce")
    wva["value"] = pd.to_numeric(wva["value"], errors="coerce")
    wva = wva.dropna(subset=["turn_date","value"]).sort_values("turn_date").reset_index(drop=True)

    def wva_latest_since(level_type: str, start_week: pd.Timestamp, current_week: pd.Timestamp) -> Optional[Tuple[float,pd.Timestamp]]:
        cand = wva[(wva["type"]==level_type) & (wva["turn_date"]>=start_week) & (wva["turn_date"]<=current_week)]
        if not allow_sameweek_va:
            cand = cand[cand["turn_date"]>start_week]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def wva_prev_box_nearest(level_type: str, prev_box_id: Optional[int], breakout_week: pd.Timestamp) -> Optional[Tuple[float,pd.Timestamp]]:
        if prev_box_id is None or prev_box_id not in boxes_by_id:
            return None
        pb = boxes_by_id[prev_box_id]
        start = pd.Timestamp(pb["start_date"])
        end = pd.Timestamp(pb["end_date"])
        cand = wva[(wva["type"]==level_type) & (wva["turn_date"]>=start) & (wva["turn_date"]<=end) & (wva["turn_date"]<=breakout_week)]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def compute_first_level(side: str, breakout_week: pd.Timestamp, current_week: pd.Timestamp, prev_box_id: Optional[int]) -> Tuple[Optional[float], pd.Timestamp, str]:
        lt = "support" if side=="long" else "resistance"
        lv = wva_latest_since(lt, breakout_week, current_week)
        if lv is not None:
            return lv[0], lv[1], "WVA_since_breakout"
        pv = wva_prev_box_nearest(lt, prev_box_id, breakout_week)
        if pv is not None:
            return pv[0], pv[1], "WVA_prev_box"
        return None, pd.NaT, "NONE"

    # 4) retest (2-candle)
    def retest_ok_long(d1: pd.Series, d2: pd.Series, level: float) -> bool:
        if not (float(d1["Close"]) < float(d1["Open"]) and float(d2["Close"]) > float(d2["Open"])):
            return False
        low_min = min(float(d1["Low"]), float(d2["Low"]))
        high_max = max(float(d1["High"]), float(d2["High"]))
        return (low_min <= level + retest_tolerance) and (high_max >= level - retest_tolerance)

    def retest_ok_short(d1: pd.Series, d2: pd.Series, level: float) -> bool:
        if not (float(d1["Close"]) > float(d1["Open"]) and float(d2["Close"]) < float(d2["Open"])):
            return False
        high_max = max(float(d1["High"]), float(d2["High"]))
        low_min = min(float(d1["Low"]), float(d2["Low"]))
        return (high_max >= level - retest_tolerance) and (low_min <= level + retest_tolerance)

    # 5) weekly signal with tp_hit skip only
    wk_date_to_idx = {pd.Timestamp(d): i for i, d in enumerate(wk["Date"].map(pd.Timestamp).tolist())}

    def _box_tp_hit(box_id: int, current_week_end: pd.Timestamp) -> bool:
        """Only skip if TP happened before this week (time-aware)."""
        ri = box_id_to_row.get(int(box_id))
        if ri is None:
            return False
        tpdt = boxes_df.at[ri, "tp_hit_date"]
        if pd.isna(tpdt):
            return False
        # if TP happened before this week starts, skip
        week_start = pd.Timestamp(current_week_end) - pd.Timedelta(days=6)
        return pd.Timestamp(tpdt) < week_start

    def weekly_signal(we: pd.Timestamp) -> Optional[Dict[str,Any]]:
        if we not in wk_date_to_idx:
            return None
        i = wk_date_to_idx[we]
        if i==0:
            return None
        prev_close = float(wk.loc[i-1,"Close"])
        close_w = float(wk.loc[i,"Close"])

        b_cur = active_box(we)
        if b_cur is None:
            return None
        cur_id = int(b_cur["box_id"])
        b_prev = boxes_by_id.get(cur_id-1, None)

        def _try_box(b: pd.Series) -> Optional[Dict[str,Any]]:
            top = float(b["box_top"])
            bot = float(b["box_bottom"])
            trend = str(b["trend"])
            box_id = int(b["box_id"])
            h_ = float(b["box_h"])
            prev_box_id = (box_id-1) if (box_id-1) in boxes_by_id else None


            allow_long = True
            allow_short = True
            if box_break_rule_l == "trend_direction_only":
                t = trend.lower().strip()
                if t in ("up", "reverse_up"):
                    allow_short = False
                elif t in ("down", "reverse_down"):
                    allow_long = False
            if _box_tp_hit(box_id, we):
                return None

            if allow_long and (prev_close <= top) and (close_w > top):
                nb = boxes_by_id.get(box_id+1, None)
                tp = float(nb["box_top"]) if nb is not None else (top + h_)
                return dict(side="long", box_id=box_id, box_trend=trend, breakout_week=we,
                            break_level=top, tp_level=tp, prev_box_id=prev_box_id, wk_close=close_w,
                            signal_box="current" if box_id==cur_id else "previous")

            if allow_short and (prev_close >= bot) and (close_w < bot):
                nb = boxes_by_id.get(box_id+1, None)
                tp = float(nb["box_bottom"]) if nb is not None else (bot - h_)
                return dict(side="short", box_id=box_id, box_trend=trend, breakout_week=we,
                            break_level=bot, tp_level=tp, prev_box_id=prev_box_id, wk_close=close_w,
                            signal_box="current" if box_id==cur_id else "previous")
            return None

        sig = _try_box(b_cur)
        if sig is not None:
            return sig
        if b_prev is not None:
            sig = _try_box(b_prev)
            if sig is not None:
                return sig
        return None

    # 6) backtest loop
    trades: list[dict[str,Any]] = []
    position: Optional[dict[str,Any]] = None
    pending: Optional[dict[str,Any]] = None

    def open_pos(entry_date: pd.Timestamp, entry_price: float, side: str, reason: str, setup: dict[str,Any]) -> None:
        nonlocal position
        position = {"side": side, "entry_date": pd.Timestamp(entry_date), "entry_price": float(entry_price), "entry_reason": reason, **setup}

    def _mark_box_tp_hit(box_id: int, hit_date: pd.Timestamp) -> None:
        ri = box_id_to_row.get(int(box_id))
        if ri is None:
            return
        boxes_df.at[ri, "tp_hit_date"] = pd.Timestamp(hit_date)

    def close_pos(exit_date: pd.Timestamp, exit_price: float, reason: str) -> None:
        nonlocal position, pending
        assert position is not None
        side = position["side"]
        entry_price = float(position["entry_price"])
        exit_price = float(exit_price)
        pnl = (exit_price/entry_price - 1.0)*100.0 if side=="long" else (entry_price/exit_price - 1.0)*100.0

        trades.append({
            "side": side,
            "entry_date": position["entry_date"],
            "entry_price": entry_price,
            "entry_reason": position["entry_reason"],
            "box_id": position["box_id"],
            "box_trend": position["box_trend"],
            "breakout_week": position["breakout_week"],
            "break_level": position["break_level"],
            "tp_level": position["tp_level"],
            "first_level": position["first_level"],
            "first_level_date": position["first_level_date"],
            "first_level_source": position["first_level_source"],
            "exit_date": pd.Timestamp(exit_date),
            "exit_price": exit_price,
            "exit_reason": reason,
            "pnl_pct": pnl,
            "win": pnl > 0,
        })

        if reason == "TP":
            _mark_box_tp_hit(int(position["box_id"]), pd.Timestamp(exit_date))

        position = None
        if reason == "TP":
            pending = None

    for i in range(len(dk)):
        r = dk.iloc[i]
        d = pd.Timestamp(r["Date"])
        we = pd.Timestamp(r["week_end"])
        h, l, c = float(r["High"]), float(r["Low"]), float(r["Close"])

        # TP daily
        if position is not None and d > position["entry_date"]:
            if position["side"]=="long" and h >= float(position["tp_level"]) - tp_tolerance:
                tp_exit_price = c if TP_method_l=="touch_close" else float(position["tp_level"])
                close_pos(d, float(tp_exit_price), "TP"); continue
            if position["side"]=="short" and l <= float(position["tp_level"]) + tp_tolerance:
                tp_exit_price = c if TP_method_l=="touch_close" else float(position["tp_level"])
                close_pos(d, float(tp_exit_price), "TP"); continue

        # weekly events
        if d == we:
            sl_this_week = False

            if position is not None:
                lvl, lvl_date, src = compute_first_level(position["side"], position["breakout_week"], we, position["prev_box_id"])
                if lvl is not None:
                    position["first_level"] = lvl
                    position["first_level_date"] = lvl_date
                    position["first_level_source"] = src
                wclose = float(wk_close_map.get(we, c))
                if position["side"]=="long" and position["first_level"] is not None and wclose < float(position["first_level"]):
                    close_pos(we, wclose, "SL"); pending = None; sl_this_week = True
                elif position["side"]=="short" and position["first_level"] is not None and wclose > float(position["first_level"]):
                    close_pos(we, wclose, "SL"); pending = None; sl_this_week = True

            if sl_this_week and (not allow_stop_and_reverse_sameweek):
                continue

            # expire pending after N weeks
            if pending is not None and max_pending_weeks is not None:
                i_now = wk_date_to_idx.get(pd.Timestamp(we), None)
                i_bo = wk_date_to_idx.get(pd.Timestamp(pending.get("breakout_week")), None)
                if (i_now is not None) and (i_bo is not None):
                    if (i_now - i_bo) > int(max_pending_weeks):
                        pending = None
                else:
                    if (pd.Timestamp(we) - pd.Timestamp(pending.get("breakout_week"))).days > int(max_pending_weeks) * 7:
                        pending = None

            # cancel pending if breakout failed before entry
            if pending is not None:
                wclose = float(wk_close_map.get(we, c))
                if pending["side"]=="long" and wclose < float(pending["break_level"]):
                    pending = None
                elif pending["side"]=="short" and wclose > float(pending["break_level"]):
                    pending = None

            if position is None and pending is None:
                sig = weekly_signal(we)
                if sig is not None:
                    lvl, lvl_date, src = compute_first_level(sig["side"], sig["breakout_week"], sig["breakout_week"], sig["prev_box_id"])
                    setup = {
                        "box_id": sig["box_id"],
                        "box_trend": sig["box_trend"],
                        "breakout_week": sig["breakout_week"],
                        "break_level": sig["break_level"],
                        "tp_level": sig["tp_level"],
                        "prev_box_id": sig["prev_box_id"],
                        "first_level": lvl,
                        "first_level_date": lvl_date,
                        "first_level_source": src,
                    }
                    if (sig["side"]=="long" and sig["box_trend"]=="reverse_up") or (sig["side"]=="short" and sig["box_trend"]=="reverse_down"):
                        open_pos(we, float(sig["wk_close"]), sig["side"], "WEEK_BREAK_REVERSE", setup)
                    else:
                        pending = {"side": sig["side"], **setup}

        # daily retest entry
        if position is None and pending is not None:
            if d > pd.Timestamp(pending["breakout_week"]) and i >= 1:
                d1 = dk.iloc[i-1]
                d2 = dk.iloc[i]
                if pending["side"]=="long" and retest_ok_long(d1, d2, float(pending["break_level"])):
                    setup = {k: pending[k] for k in pending.keys() if k != "side"}
                    open_pos(d, c, "long", "DAILY_RETEST", setup)
                    pending = None
                elif pending["side"]=="short" and retest_ok_short(d1, d2, float(pending["break_level"])):
                    setup = {k: pending[k] for k in pending.keys() if k != "side"}
                    open_pos(d, c, "short", "DAILY_RETEST", setup)
                    pending = None

    if position is not None:
        close_pos(pd.Timestamp(dk.iloc[-1]["Date"]), float(dk.iloc[-1]["Close"]), "EOD_EXIT")

    trades_df = pd.DataFrame(trades)
    if not trades_df.empty:
        trades_df = trades_df.sort_values("entry_date").reset_index(drop=True)

    if out_trades_path:
        trades_df.to_csv(out_trades_path, index=False, encoding="utf-8-sig")

    trades_df.attrs["boxes_tp_dates"] = boxes_df[["box_id","trend","tp_hit_date"]].copy()
    return trades_df
