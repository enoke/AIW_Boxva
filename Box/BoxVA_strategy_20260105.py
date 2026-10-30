from __future__ import annotations

import pandas as pd
import numpy as np
from typing import Optional, Tuple, Dict, Any, List


def backtest_box_va_retest_strategy_runtime(
    *,
    daily_csv: str,
    boxes: List[Any],                 # List[Box] from BoxEngine
    weekly_turns: pd.DataFrame,        # from TurnDetector (WVA)
    daily_turns: Optional[pd.DataFrame] = None,  # accepted, not required by this strategy
    # --- params ---
    tp_tolerance: float = 0.0,
    retest_tolerance: float = 0.0,
    allow_sameweek_va: bool = True,
    allow_stop_and_reverse_sameweek: bool = True,
    encoding: Optional[str] = None,
    out_trades_path: Optional[str] = None,
) -> pd.DataFrame:
    """
    Inputs are the outputs you already computed:
      - boxes: List[Box] from BoxEngine.build_from_csv()
      - weekly_turns: WVA from TurnDetector.detect_daily_weekly_from_csvs()
      - daily_turns: accepted (not needed for SL/TP in this version)
      - daily_csv: used to load daily OHLC and to build weekly OHLC (resample)

    Strategy (long/short symmetric):
      - Weekly breakout of active box top/bottom triggers setup
      - reverse_up/reverse_down -> enter immediately on week close
      - up/down -> wait daily 2-candle retest to enter
      - SL uses WVA (weekly close only): long close < support, short close > resistance
      - TP uses daily touch of next-box target
      - optional same-week SAR allowed
    """

    # -----------------------------
    # 0) Load daily OHLC
    # -----------------------------
    dk = pd.read_csv(daily_csv, encoding=encoding, parse_dates=["Date"])
    dk.columns = [c.strip() for c in dk.columns]
    dk["Date"] = pd.to_datetime(dk["Date"], errors="coerce")
    dk = dk.sort_values("Date").reset_index(drop=True)
    for col in ["Open", "High", "Low", "Close"]:
        dk[col] = pd.to_numeric(dk[col], errors="coerce")
    dk = dk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).reset_index(drop=True)

    # -----------------------------
    # 1) Build weekly OHLC from daily (so no weekly_csv is needed)
    #    Use Friday week-end (matches common weekly CSV convention)
    # -----------------------------
    x = dk.set_index("Date")[["Open", "High", "Low", "Close"]].copy()
    wk = x.resample("W-FRI").agg(
        Open=("Open", "first"),
        High=("High", "max"),
        Low=("Low", "min"),
        Close=("Close", "last"),
    ).dropna().reset_index().rename(columns={"Date": "Date"})
    wk.rename(columns={"Date": "Date"}, inplace=True)
    wk["Date"] = pd.to_datetime(wk["Date"])
    wk = wk.sort_values("Date").reset_index(drop=True)

    wk_dates = np.array(wk["Date"].values, dtype="datetime64[ns]")
    wk_close_map = dict(zip(wk["Date"].map(pd.Timestamp), wk["Close"].astype(float)))

    def map_week_end(d: pd.Timestamp) -> pd.Timestamp:
        pos = wk_dates.searchsorted(np.datetime64(d), side="left")
        if pos >= len(wk_dates):
            return pd.Timestamp(wk_dates[-1])
        return pd.Timestamp(wk_dates[pos])

    dk["week_end"] = dk["Date"].map(map_week_end)

    # -----------------------------
    # 2) Convert boxes list -> boxes_df
    # -----------------------------
    boxes_df = pd.DataFrame([b.__dict__ if hasattr(b, "__dict__") else dict(b) for b in boxes])

    need = {"box_id", "trend", "start_date", "end_date", "box_top", "box_bottom", "box_h"}
    miss = need - set(boxes_df.columns)
    if miss:
        raise ValueError(f"boxes missing columns: {miss}")

    boxes_df["box_id"] = pd.to_numeric(boxes_df["box_id"], errors="coerce")
    boxes_df["trend"] = boxes_df["trend"].astype(str).str.strip()
    boxes_df["start_date"] = pd.to_datetime(boxes_df["start_date"], errors="coerce")
    boxes_df["end_date"] = pd.to_datetime(boxes_df["end_date"], errors="coerce")
    boxes_df["box_top"] = pd.to_numeric(boxes_df["box_top"], errors="coerce")
    boxes_df["box_bottom"] = pd.to_numeric(boxes_df["box_bottom"], errors="coerce")
    boxes_df["box_h"] = pd.to_numeric(boxes_df["box_h"], errors="coerce")

    boxes_df = boxes_df.dropna(subset=["box_id","start_date","end_date","box_top","box_bottom","box_h"]).sort_values("start_date").reset_index(drop=True)
    boxes_by_id: Dict[int, pd.Series] = {int(r["box_id"]): r for _, r in boxes_df.iterrows()}

    def active_box(date: pd.Timestamp) -> Optional[pd.Series]:
        m = boxes_df[(boxes_df["start_date"] <= date) & (boxes_df["end_date"] >= date)]
        if not m.empty:
            return m.iloc[-1]
        m = boxes_df[boxes_df["start_date"] <= date]
        return None if m.empty else m.iloc[-1]

    # -----------------------------
    # 3) Normalize weekly_turns (WVA)
    # -----------------------------
    wva = weekly_turns.copy()
    wva.columns = [c.strip() for c in wva.columns]
    if not {"type", "turn_date", "value"}.issubset(wva.columns):
        raise ValueError("weekly_turns must contain columns: type, turn_date, value")

    wva["type"] = wva["type"].astype(str).str.lower().str.strip()
    wva["turn_date"] = pd.to_datetime(wva["turn_date"], errors="coerce")
    wva["value"] = pd.to_numeric(wva["value"], errors="coerce")
    wva = wva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

    # -----------------------------
    # 4) WVA first support/resistance helper
    # -----------------------------
    def wva_latest_since(level_type: str, start_week: pd.Timestamp, current_week: pd.Timestamp) -> Optional[Tuple[float, pd.Timestamp]]:
        cand = wva[(wva["type"] == level_type) & (wva["turn_date"] >= start_week) & (wva["turn_date"] <= current_week)]
        if not allow_sameweek_va:
            cand = cand[cand["turn_date"] > start_week]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def wva_prev_box_nearest(level_type: str, prev_box_id: Optional[int], breakout_week: pd.Timestamp) -> Optional[Tuple[float, pd.Timestamp]]:
        if prev_box_id is None or prev_box_id not in boxes_by_id:
            return None
        pb = boxes_by_id[prev_box_id]
        start = pd.Timestamp(pb["start_date"])
        end = pd.Timestamp(pb["end_date"])
        cand = wva[(wva["type"] == level_type) & (wva["turn_date"] >= start) & (wva["turn_date"] <= end) & (wva["turn_date"] <= breakout_week)]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def compute_first_level(side: str, breakout_week: pd.Timestamp, current_week: pd.Timestamp, prev_box_id: Optional[int]) -> Tuple[Optional[float], pd.Timestamp, str]:
        lt = "support" if side == "long" else "resistance"
        lv = wva_latest_since(lt, breakout_week, current_week)
        if lv is not None:
            return lv[0], lv[1], "WVA_since_breakout"
        pv = wva_prev_box_nearest(lt, prev_box_id, breakout_week)
        if pv is not None:
            return pv[0], pv[1], "WVA_prev_box"
        return None, pd.NaT, "NONE"

    # -----------------------------
    # 5) Retest detection (2-candle)
    # -----------------------------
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

    # -----------------------------
    # 6) Weekly signal (breakout)
    # -----------------------------
    wk_date_to_idx = {pd.Timestamp(d): i for i, d in enumerate(wk["Date"].map(pd.Timestamp).tolist())}

    def weekly_signal_old(we: pd.Timestamp) -> Optional[Dict[str, Any]]:
        if we not in wk_date_to_idx:
            return None
        i = wk_date_to_idx[we]
        if i == 0:
            return None

        prev_close = float(wk.loc[i - 1, "Close"])
        close_w = float(wk.loc[i, "Close"])

        # 該週第一個交易日（用 dk 的 week_end 對應回去）
        #week_days = dk.loc[dk["week_end"] == we, "Date"]
        #if len(week_days) == 0:
        #    return None
        #week_start = pd.Timestamp(week_days.min())
        b = active_box(we)   # 用週五當天的箱子（會週中換箱造成漏訊號）
        #b = active_box(week_start)  # ✅ 用週初箱子判斷突破/跌破
        if b is None:
            return None

        top = float(b["box_top"])
        bot = float(b["box_bottom"])
        trend = str(b["trend"])
        box_id = int(b["box_id"])
        h_ = float(b["box_h"])
        prev_box_id = (box_id - 1) if (box_id - 1) in boxes_by_id else None

        if (prev_close <= top) and (close_w > top):
            return dict(side="long", box_id=box_id, box_trend=trend, breakout_week=we, break_level=top, tp_level=top + h_, prev_box_id=prev_box_id, wk_close=close_w)

        if (prev_close >= bot) and (close_w < bot):
            return dict(side="short", box_id=box_id, box_trend=trend, breakout_week=we, break_level=bot, tp_level=bot - h_, prev_box_id=prev_box_id, wk_close=close_w)

        return None

    def weekly_signal(we: pd.Timestamp) -> Optional[Dict[str, Any]]:
        if we not in wk_date_to_idx:
            return None
        i = wk_date_to_idx[we]
        if i == 0:
            return None

        prev_close = float(wk.loc[i - 1, "Close"])
        close_w = float(wk.loc[i, "Close"])

        # 當週週末的箱子
        b_cur = active_box(we)
        if b_cur is None:
            return None

        cur_id = int(b_cur["box_id"])
        b_prev = boxes_by_id.get(cur_id - 1, None)

        def _try_box(b: pd.Series) -> Optional[Dict[str, Any]]:
            top = float(b["box_top"])
            bot = float(b["box_bottom"])
            trend = str(b["trend"])
            box_id = int(b["box_id"])
            h_ = float(b["box_h"])
            prev_box_id = (box_id - 1) if (box_id - 1) in boxes_by_id else None

            # long breakout
            if (prev_close <= top) and (close_w > top):
                nb = boxes_by_id.get(box_id + 1, None)  # next box
                tp = float(nb["box_top"]) if nb is not None else (top + h_)
                return dict(
                    side="long",
                    box_id=box_id,
                    box_trend=trend,
                    breakout_week=we,
                    break_level=top,
                    tp_level=tp,                 # ✅ TP = 新箱箱頂
                    prev_box_id=prev_box_id,
                    wk_close=close_w,
                    signal_box="current" if box_id == cur_id else "previous",
                )

            # short breakdown
            if (prev_close >= bot) and (close_w < bot):
                nb = boxes_by_id.get(box_id + 1, None)  # next box
                tp = float(nb["box_bottom"]) if nb is not None else (bot - h_)
                return dict(
                    side="short",
                    box_id=box_id,
                    box_trend=trend,
                    breakout_week=we,
                    break_level=bot,
                    tp_level=tp,                 # ✅ TP = 新箱箱底
                    prev_box_id=prev_box_id,
                    wk_close=close_w,
                    signal_box="current" if box_id == cur_id else "previous",
                )

            return None

        # ✅ 先檢查「當前箱子」，沒訊號再檢查「上一個箱子」
        sig = _try_box(b_cur)
        if sig is not None:
            return sig
        if b_prev is not None:
            sig = _try_box(b_prev)
            if sig is not None:
                return sig

        return None

    # -----------------------------
    # 7) Backtest loop
    # -----------------------------
    trades: list[dict[str, Any]] = []
    position: Optional[dict[str, Any]] = None
    pending: Optional[dict[str, Any]] = None

    def open_pos(entry_date: pd.Timestamp, entry_price: float, side: str, reason: str, setup: dict[str, Any]) -> None:
        nonlocal position
        position = {"side": side, "entry_date": pd.Timestamp(entry_date), "entry_price": float(entry_price), "entry_reason": reason, **setup}

    def close_pos(exit_date: pd.Timestamp, exit_price: float, reason: str) -> None:
        nonlocal position, pending
        assert position is not None
        side = position["side"]
        entry_price = float(position["entry_price"])
        exit_price = float(exit_price)
        pnl = (exit_price / entry_price - 1.0) * 100.0 if side == "long" else (entry_price / exit_price - 1.0) * 100.0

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
        position = None
        if reason == "TP":
            pending = None

    for i in range(len(dk)):
        r = dk.iloc[i]
        d = pd.Timestamp(r["Date"])
        we = pd.Timestamp(r["week_end"])
        h, l, c = float(r["High"]), float(r["Low"]), float(r["Close"])

        # TP (daily)
        if position is not None and d > position["entry_date"]:
            if position["side"] == "long" and h >= float(position["tp_level"]) - tp_tolerance:
                close_pos(d, float(position["tp_level"]), "TP")
                continue
            if position["side"] == "short" and l <= float(position["tp_level"]) + tp_tolerance:
                close_pos(d, float(position["tp_level"]), "TP")
                continue

        # Weekly logic on week_end
        if d == we:
            sl_this_week = False

            # SL check (weekly close)
            if position is not None:
                lvl, lvl_date, src = compute_first_level(position["side"], position["breakout_week"], we, position["prev_box_id"])
                if lvl is not None:
                    position["first_level"] = lvl
                    position["first_level_date"] = lvl_date
                    position["first_level_source"] = src

                wclose = float(wk_close_map.get(we, c))
                if position["side"] == "long" and position["first_level"] is not None and wclose < float(position["first_level"]):
                    close_pos(we, wclose, "SL")
                    pending = None
                    sl_this_week = True
                elif position["side"] == "short" and position["first_level"] is not None and wclose > float(position["first_level"]):
                    close_pos(we, wclose, "SL")
                    pending = None
                    sl_this_week = True

            if sl_this_week and (not allow_stop_and_reverse_sameweek):
                continue

            # Cancel pending if breakout failed before entry
            if pending is not None:
                wclose = float(wk_close_map.get(we, c))
                if pending["side"] == "long" and wclose < float(pending["break_level"]):
                    pending = None
                elif pending["side"] == "short" and wclose > float(pending["break_level"]):
                    pending = None

            # New breakout signal if flat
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

                    if (sig["side"] == "long" and sig["box_trend"] == "reverse_up") or (sig["side"] == "short" and sig["box_trend"] == "reverse_down"):
                        open_pos(we, float(sig["wk_close"]), sig["side"], "WEEK_BREAK_REVERSE", setup)
                    else:
                        pending = {"side": sig["side"], **setup}

        # Daily retest entry
        if position is None and pending is not None:
            if d > pd.Timestamp(pending["breakout_week"]) and i >= 1:
                d1 = dk.iloc[i - 1]
                d2 = dk.iloc[i]
                if pending["side"] == "long" and retest_ok_long(d1, d2, float(pending["break_level"])):
                    setup = {k: pending[k] for k in pending.keys() if k != "side"}
                    open_pos(d, c, "long", "DAILY_RETEST", setup)
                    pending = None
                elif pending["side"] == "short" and retest_ok_short(d1, d2, float(pending["break_level"])):
                    setup = {k: pending[k] for k in pending.keys() if k != "side"}
                    open_pos(d, c, "short", "DAILY_RETEST", setup)
                    pending = None

    # EOD close
    if position is not None:
        close_pos(pd.Timestamp(dk.iloc[-1]["Date"]), float(dk.iloc[-1]["Close"]), "EOD_EXIT")

    trades_df = pd.DataFrame(trades)
    if not trades_df.empty:
        trades_df = trades_df.sort_values("entry_date").reset_index(drop=True)

    if out_trades_path:
        trades_df.to_csv(out_trades_path, index=False, encoding="utf-8-sig")

    return trades_df
