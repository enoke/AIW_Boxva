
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
    tp_next_box_requires_same_trend: bool = False,  # ✅ 新增：TP 只有在下一箱同趨勢時才用 next box 邊界
    box_break_rule: str = "trend_direction_only",
    allow_sameweek_va: bool = True,
    allow_stop_and_reverse_sameweek: bool = True,
    use_retest_entry_for_normal_boxes: bool = False,
    max_pending_weeks: Optional[int] = 5,
    use_ma5_exit_reentry: bool = False,
    ma_days: int = 5,
    entry_requires_retest: bool = False,   # ✅ 新增：True=reverse/normal 都必須回測才進
    allow_prev_retest_entry: bool = False,  # ✅ 新增：若突破前N週內已出現2K回測，則突破當週可直接進場
    prev_retest_lookback_weeks: int = 1,        # ✅ 新增：回看幾週（N）；1=只看前一週，2=看前兩週...（需 allow_prev_retest_entry=True）
    stop_loss_mode: str = 'weekly_va',   # ✅ 選項：'weekly_va'(原本) / 'daily_retest_va'(僅對 DAILY_RETEST 用日線VA停損) / 'retest_va'(用回測VA點(break_level)當SL；無回測則維持原本)
    force_eod_exit: bool = True,  # True=資料結尾強制平倉(EOD_EXIT)；False=保留未平倉(不回填exit欄位)
    encoding: Optional[str] = None,
    out_trades_path: Optional[str] = None,
    ) -> pd.DataFrame:
    """
    Version: NO touched_top/touched_bottom filter.
    Keep:
      - tp_hit per box: once a trade triggered from a box hits TP, the same box won't generate new entries.
      - max_pending_weeks: pending setups expire after N weeks to prevent blocking.
      - use_retest_entry_for_normal_boxes: if False, non-reverse box breakouts enter immediately at week close (no daily retest pending).
      - use_ma5_exit_reentry: if True, after entry (reverse or normal), exit on 5-day MA cross (no SL hit), then re-enter on MA cross-back until SL/TP.
      - tp_next_box_requires_same_trend: if True, TP uses next box boundary only when next box trend matches:
          * current trend in ('up','reverse_up') -> next box must be 'up' to use next box_top
          * current trend in ('down','reverse_down') -> next box must be 'down' to use next box_bottom
        Otherwise fallback to current box boundary +/- box_h.
      - stop_loss_mode: 'weekly_va'(default), 'daily_retest_va'(only for DAILY_RETEST; uses daily_turns), or 'retest_va'(use retest VA point = break_level as SL for retest-based entries).
      - allow_prev_retest_entry: if True, and the N WEEKS BEFORE breakout already formed a valid 2-candle retest
        against the break_level, then we enter immediately on breakout week close (instead of waiting for post-breakout retest).
      - prev_retest_lookback_weeks: N (how many weeks to look back).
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

    stop_loss_mode_l = (stop_loss_mode or 'weekly_va').lower().strip()
    if stop_loss_mode_l in ('weekly_va','weekly','wva'):
        stop_loss_mode_l = 'weekly_va'
    elif stop_loss_mode_l in ('daily_retest_va','daily_va','dva','daily'):
        stop_loss_mode_l = 'daily_retest_va'
    elif stop_loss_mode_l in ('retest_va','retest','retest_level','retest_point'):
        # ✅ 新增：若該筆進場是「突破後回測」或「突破前N週已回測」，則用該回測VA點(break_level)當SL
        #    若該筆沒有回測，則自動回到原本 weekly_va 的 SL 規則。
        stop_loss_mode_l = 'retest_va'
    else:
        raise ValueError("stop_loss_mode must be 'weekly_va', 'daily_retest_va', or 'retest_va'")

    # 0) Load daily OHLC
    dk = pd.read_csv(daily_csv, encoding=encoding, parse_dates=["Date"])
    dk.columns = [c.strip() for c in dk.columns]
    dk["Date"] = pd.to_datetime(dk["Date"], errors="coerce")
    dk = dk.sort_values("Date").reset_index(drop=True)
    for col in ["Open", "High", "Low", "Close"]:
        dk[col] = pd.to_numeric(dk[col], errors="coerce")
    dk = dk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).reset_index(drop=True)

    # --- daily MA (for optional MA exit/re-entry) ---
    ma_days = int(ma_days)
    if ma_days < 1:
        raise ValueError('ma_days must be >= 1')
    dk['MA'] = dk['Close'].rolling(ma_days, min_periods=ma_days).mean()
    dk['prev_Close'] = dk['Close'].shift(1)
    dk['prev_MA'] = dk['MA'].shift(1)

    # --- close series for max-drawdown calculations (daily close based) ---
    close_ser = dk.set_index('Date')['Close'].astype(float)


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
    #查找當下有效的box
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

    # 3b) DVA (daily VA) - optional, used for daily retest stop-loss
    dva = None
    if stop_loss_mode_l == 'daily_retest_va':
        if daily_turns is None:
            raise ValueError("daily_turns is required when stop_loss_mode='daily_retest_va'")
        dva = daily_turns.copy()
        dva.columns = [c.strip() for c in dva.columns]
        if not {"type","turn_date","value"}.issubset(dva.columns):
            raise ValueError("daily_turns must contain columns: type, turn_date, value")
        dva["type"] = dva["type"].astype(str).str.lower().str.strip()
        dva["turn_date"] = pd.to_datetime(dva["turn_date"], errors='coerce')
        dva["value"] = pd.to_numeric(dva["value"], errors='coerce')
        dva = dva.dropna(subset=["turn_date","value"]).sort_values("turn_date").reset_index(drop=True)

    def dva_latest_between(level_type: str, start_d: pd.Timestamp, end_d: pd.Timestamp) -> Optional[Tuple[float,pd.Timestamp]]:
        if dva is None:
            return None
        cand = dva[(dva["type"]==level_type) & (dva["turn_date"]>=start_d) & (dva["turn_date"]<=end_d)]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def compute_retest_sl_level(side: str, breakout_week: pd.Timestamp, entry_date: pd.Timestamp) -> Tuple[Optional[float], pd.Timestamp, str]:
        # For DAILY_RETEST entry, pick the latest daily VA support/resistance between breakout_week and entry_date.
        lt = 'support' if side=='long' else 'resistance'
        lv = dva_latest_between(lt, pd.Timestamp(breakout_week), pd.Timestamp(entry_date))
        if lv is not None:
            return lv[0], lv[1], 'DVA_retest'
        return None, pd.NaT, 'NONE'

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

    

    # 4b) prev-N-week retest scan (optional)
    # 4b) prev-N-week retest scan (optional)
    def prev_weeks_has_retest(side: str, breakout_week_end: pd.Timestamp, level: float) -> Tuple[bool, Optional[pd.Timestamp]]:
        """
        Return (ok, retest_date) where:
          - ok=True if ANY of the N WEEKS BEFORE breakout_week_end contains a valid 2-candle retest vs level.
          - retest_date is the date of the 2nd candle (d2) of the *latest* retest found within the lookback window.
        """
        if not allow_prev_retest_entry:
            return False, None
        try:
            n = int(prev_retest_lookback_weeks)
        except Exception:
            n = 1
        if n < 1:
            return False, None

        i_we = wk_date_to_idx.get(pd.Timestamp(breakout_week_end), None)
        if i_we is None or i_we <= 0:
            return False, None

        latest_date: Optional[pd.Timestamp] = None
        # scan previous weeks: i_we-1, i_we-2, ... up to N weeks back
        max_k = min(n, i_we)  # can't go beyond index 0
        for k in range(1, max_k + 1):
            prev_we = pd.Timestamp(wk.loc[i_we - k, "Date"])
            dsub = dk[dk["week_end"] == prev_we].reset_index(drop=True)
            if len(dsub) < 2:
                continue
            for j in range(1, len(dsub)):
                d1 = dsub.iloc[j - 1]
                d2 = dsub.iloc[j]
                ok = False
                if side == "long" and retest_ok_long(d1, d2, float(level)):
                    ok = True
                elif side == "short" and retest_ok_short(d1, d2, float(level)):
                    ok = True
                if ok:
                    d2_date = pd.Timestamp(d2["Date"]) if "Date" in d2 else None
                    if d2_date is not None and (latest_date is None or d2_date > latest_date):
                        latest_date = d2_date
        return (latest_date is not None), latest_date


    def recent_weeks_has_retest(side: str, breakout_week_end: pd.Timestamp, level: float, *, lookback_weeks: int) -> Tuple[bool, Optional[pd.Timestamp]]:
        """
        Ungated retest scan used for stop-loss preference when entry does NOT require a retest.
        - Scans the breakout week (k=0) and the previous (lookback_weeks-1) weeks.
        - Returns the date of the 2nd candle (d2) of the latest retest found.
        """
        try:
            n = int(lookback_weeks)
        except Exception:
            n = 1
        if n < 1:
            return False, None

        i_we = wk_date_to_idx.get(pd.Timestamp(breakout_week_end), None)
        if i_we is None or i_we < 0:
            return False, None

        latest_date: Optional[pd.Timestamp] = None
        max_k = min(n, i_we + 1)  # include current week index
        for k in range(0, max_k):
            we_k = pd.Timestamp(wk.loc[i_we - k, "Date"])
            dsub = dk[dk["week_end"] == we_k].reset_index(drop=True)
            if len(dsub) < 2:
                continue
            for j in range(1, len(dsub)):
                d1 = dsub.iloc[j - 1]
                d2 = dsub.iloc[j]
                ok = False
                if side == "long" and retest_ok_long(d1, d2, float(level)):
                    ok = True
                elif side == "short" and retest_ok_short(d1, d2, float(level)):
                    ok = True
                if ok:
                    d2_date = pd.Timestamp(d2["Date"]) if "Date" in d2 else None
                    if d2_date is not None and (latest_date is None or d2_date > latest_date):
                        latest_date = d2_date
        return (latest_date is not None), latest_date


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
                # TP: default uses next box boundary; optional trend-lock requires next box trend match
                tp = None
                if nb is not None:
                    nb_trend = str(nb.get("trend", "")).strip().lower()
                    cur_trend = str(trend).strip().lower()
                    if (not tp_next_box_requires_same_trend):
                        tp = float(nb["box_top"])
                    else:
                        # up / reverse_up -> next must be up
                        if cur_trend in ("up", "reverse_up") and nb_trend == "up":
                            tp = float(nb["box_top"])
                        # other trends: disallow next-box TP
                if tp is None:
                    tp = (top + h_)
                return dict(side="long", box_id=box_id, box_trend=trend, breakout_week=we,
                            break_level=top, tp_level=tp, prev_box_id=prev_box_id, wk_close=close_w,
                            signal_box="current" if box_id==cur_id else "previous")

            if allow_short and (prev_close >= bot) and (close_w < bot):
                nb = boxes_by_id.get(box_id+1, None)
                # TP: default uses next box boundary; optional trend-lock requires next box trend match
                tp = None
                if nb is not None:
                    nb_trend = str(nb.get("trend", "")).strip().lower()
                    cur_trend = str(trend).strip().lower()
                    if (not tp_next_box_requires_same_trend):
                        tp = float(nb["box_bottom"])
                    else:
                        # down / reverse_down -> next must be down
                        if cur_trend in ("down", "reverse_down") and nb_trend == "down":
                            tp = float(nb["box_bottom"])
                if tp is None:
                    tp = (bot - h_)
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
    ma_pause: Optional[dict[str,Any]] = None  # MA-exited campaign waiting for MA re-entry
    ma_pause: Optional[dict[str,Any]] = None  # set when MA exit triggers; re-enter on MA cross-back until SL/TP
    reentry_watch: Optional[dict[str,Any]] = None  # DVA-SL re-entry: wait for price to cross back over original SL level

    def open_pos(entry_date: pd.Timestamp, entry_price: float, side: str, reason: str, setup: dict[str,Any]) -> None:
        nonlocal position
        pos = {"side": side, "entry_date": pd.Timestamp(entry_date), "entry_price": float(entry_price), "entry_reason": reason, **setup}

        # ✅ stop-loss mode
        # - weekly_va: 原本邏輯（每週更新 first_level，週收盤跌破/突破則 SL）
        # - daily_retest_va: 僅對 DAILY_RETEST 進場，使用 breakout_week ~ entry_date 之間最新的「日線VA 支撐/壓力」作為 SL
        # - retest_va: 若該筆進場是「突破後回測(DAILY_RETEST)」或「突破前N週已回測(WEEK_BREAK_PREV_RETEST)」，
        #             則用回測的 VA 點（break_level）作為固定 SL；若沒有回測則維持 weekly_va
        # stop-loss mode
        # - weekly_va: 原本邏輯（每週更新 first_level，週收盤跌破/突破則 SL）
        # - daily_retest_va: 僅對 DAILY_RETEST 進場，使用 breakout_week ~ entry_date 之間最新的「日線VA 支撐/壓力」作為 SL
        # - retest_va:
        #     * 若該筆進場本身是回測型（DAILY_RETEST / WEEK_BREAK_PREV_RETEST），固定用回測的 VA 點（break_level）作為 SL
        #     * 若 entry_requires_retest=False（允許直接突破進場），仍「優先」嘗試在 breakout week + 前N週內尋找 2K 日線回測；
        #       找到則用 break_level 當 SL；找不到才回到 weekly_va（原本規則）
        if stop_loss_mode_l == 'retest_va':
            lvl = pos.get('break_level', None)
            if lvl is not None:
                if reason in ('DAILY_RETEST','WEEK_BREAK_PREV_RETEST'):
                    pos['first_level'] = float(lvl)
                    pos['first_level_date'] = pd.Timestamp(pos.get('retest_date', entry_date))
                    pos['first_level_source'] = 'RETEST_VA_POINT'
                    pos['sl_mode'] = 'retest_va'
                else:
                    ok_rt, rt_date = recent_weeks_has_retest(
                        side,
                        pd.Timestamp(pos.get('breakout_week', entry_date)),
                        float(lvl),
                        lookback_weeks=int(prev_retest_lookback_weeks) if prev_retest_lookback_weeks is not None else 1,
                    )
                    if ok_rt:
                        pos['first_level'] = float(lvl)
                        pos['first_level_date'] = pd.Timestamp(rt_date) if rt_date is not None else pd.Timestamp(entry_date)
                        pos['first_level_source'] = 'RETEST_FOUND_LOOKBACK'
                        pos['sl_mode'] = 'retest_va'
                    else:
                        pos['sl_mode'] = 'weekly_va'
            else:
                pos['sl_mode'] = 'weekly_va'
        elif reason == 'DVA_SL_REENTRY':
            # Re-entry after a VA-based stop-loss: keep the same first_level that triggered SL.
            # Works for both sl_mode: daily_retest_va / retest_va (setup should carry first_level... and sl_mode).
            pos['sl_mode'] = setup.get('sl_mode', 'daily_retest_va')
            if pos['sl_mode'] not in ('daily_retest_va', 'retest_va', 'weekly_va'):
                pos['sl_mode'] = 'weekly_va'
        elif reason == 'DAILY_RETEST' and stop_loss_mode_l == 'daily_retest_va':
            lvl, lvl_date, src = compute_retest_sl_level(side, pos.get('breakout_week'), pd.Timestamp(entry_date))
            if lvl is not None:
                pos['first_level'] = lvl
                pos['first_level_date'] = lvl_date
                pos['first_level_source'] = src
                pos['sl_mode'] = 'daily_retest_va'
            else:
                pos['sl_mode'] = 'weekly_va'
        else:
            pos['sl_mode'] = 'weekly_va'


        # Record the entry immediately (even if SL/TP not hit yet). Exit fields will be filled on close.
        trade_idx = len(trades)
        pos["trade_idx"] = trade_idx
        trades.append({
            "side": side,
            "entry_date": pos["entry_date"],
            "entry_price": pos["entry_price"],
            "entry_reason": pos.get("entry_reason", ""),
            "box_id": pos.get("box_id", np.nan),
            "box_trend": pos.get("box_trend", ""),
            "breakout_week": pos.get("breakout_week", pd.NaT),
            "break_level": pos.get("break_level", np.nan),
            "tp_level": pos.get("tp_level", np.nan),
            "first_level": pos.get("first_level", np.nan),
            "first_level_date": pos.get("first_level_date", pd.NaT),
            "first_level_source": pos.get("first_level_source", ""),
            "sl_mode": pos.get("sl_mode", 'weekly_va'),
            "exit_date": pd.NaT,
            "exit_price": np.nan,
            "exit_reason": "",
            "pnl_pct": np.nan,
            "max_drawdown_close": np.nan,
            "max_drawdown_vs_first_level": np.nan,
            "win": np.nan,
        })

        position = pos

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

        # --- max drawdown (price units) computed from DAILY CLOSE between entry and exit ---
        try:
            closes = close_ser.loc[pd.Timestamp(position["entry_date"]):pd.Timestamp(exit_date)]
            if isinstance(closes, pd.Series) and not closes.empty:
                min_close = float(closes.min())
                max_close = float(closes.max())
            else:
                min_close = np.nan
                max_close = np.nan
        except Exception:
            min_close = np.nan
            max_close = np.nan

        if side == "long":
            # adverse move = price falling below entry
            max_drawdown_close = (entry_price - min_close) if np.isfinite(min_close) else np.nan
        else:
            # adverse move = price rising above entry
            max_drawdown_close = (max_close - entry_price) if np.isfinite(max_close) else np.nan

        # --- max drawdown vs first_level (support/resistance) using DAILY CLOSE ---
        fl = position.get("first_level", None)
        if fl is None or (isinstance(fl, float) and np.isnan(fl)):
            max_drawdown_vs_first_level = np.nan
        else:
            flv = float(fl)
            if side == "long":
                # how far CLOSE went below support (0 if never below)
                max_drawdown_vs_first_level = max(0.0, flv - min_close) if np.isfinite(min_close) else np.nan
            else:
                # how far CLOSE went above resistance (0 if never above)
                max_drawdown_vs_first_level = max(0.0, max_close - flv) if np.isfinite(max_close) else np.nan

        exit_record = {
            "exit_date": pd.Timestamp(exit_date),
            "exit_price": exit_price,
            "exit_reason": reason,
            "pnl_pct": pnl,
            "max_drawdown_close": max_drawdown_close,
            "max_drawdown_vs_first_level": max_drawdown_vs_first_level,
            "win": pnl > 0,
            # refresh sl_mode in case it was updated during the trade
            "sl_mode": position.get("sl_mode", 'weekly_va'),
        }

        # If we already recorded the entry, update that row; otherwise fall back to appending on exit.
        trade_idx = position.get("trade_idx", None)
        if trade_idx is not None and 0 <= int(trade_idx) < len(trades):
            trades[int(trade_idx)].update(exit_record)
        else:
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
                "sl_mode": position.get("sl_mode", 'weekly_va'),
                "exit_date": pd.Timestamp(exit_date),
                "exit_price": exit_price,
                "exit_reason": reason,
                "pnl_pct": pnl,
                "max_drawdown_close": max_drawdown_close,
                "max_drawdown_vs_first_level": max_drawdown_vs_first_level,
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


        
        # SL daily (for daily_retest_va / retest_va entries)
        if position is not None and d > position['entry_date']:
            if position.get('sl_mode') in ('daily_retest_va','retest_va') and position.get('first_level') is not None:
                slv = float(position['first_level'])
                if position['side']=='long' and c < slv:
                    if position.get('sl_mode') in ('daily_retest_va','retest_va'):
                        reentry_watch = {k: position.get(k) for k in [
                            "side","box_id","box_trend","breakout_week","break_level","tp_level",
                            "prev_box_id","first_level","first_level_date","first_level_source","sl_mode"
                        ]}
                        reentry_watch["watch_start"] = d
                    close_pos(d, c, 'SL'); pending = None; continue
                if position['side']=='short' and c > slv:
                    if position.get('sl_mode') in ('daily_retest_va','retest_va'):
                        reentry_watch = {k: position.get(k) for k in [
                            "side","box_id","box_trend","breakout_week","break_level","tp_level",
                            "prev_box_id","first_level","first_level_date","first_level_source","sl_mode"
                        ]}
                        reentry_watch["watch_start"] = d
                    close_pos(d, c, 'SL'); pending = None; continue


        # Re-entry after VA-based SL: when price crosses back over the original SL(first_level)
        if position is None and pending is None and ma_pause is None and reentry_watch is not None and i >= 1:
            prev_c = float(r.get("prev_Close", np.nan))
            lvl = float(reentry_watch.get("first_level"))
            if np.isfinite(prev_c) and np.isfinite(lvl):
                if reentry_watch.get("side") == "long" and (prev_c <= lvl) and (c > lvl):
                    setup = {k: reentry_watch[k] for k in reentry_watch.keys() if k not in ("side","watch_start")}
                    open_pos(d, c, "long", "DVA_SL_REENTRY", setup)
                    reentry_watch = None
                elif reentry_watch.get("side") == "short" and (prev_c >= lvl) and (c < lvl):
                    setup = {k: reentry_watch[k] for k in reentry_watch.keys() if k not in ("side","watch_start")}
                    open_pos(d, c, "short", "DVA_SL_REENTRY", setup)
                    reentry_watch = None
        # weekly events
        if d == we:
            sl_this_week = False

            if position is not None:
                # weekly_va 才會每週更新 first_level；其他模式(first_level 固定)不更新
                if position.get('sl_mode', 'weekly_va') == 'weekly_va':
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


            # If we are PAUSED by MA exit, still update first_level and check SL to terminate the campaign
            if ma_pause is not None:
                # weekly_va 才會每週更新 first_level；其他模式(first_level 固定)不更新
                if ma_pause.get('sl_mode', 'weekly_va') == 'weekly_va':
                    lvl, lvl_date, src = compute_first_level(ma_pause["side"], ma_pause["breakout_week"], we, ma_pause.get("prev_box_id"))
                    if lvl is not None:
                        ma_pause["first_level"] = lvl
                        ma_pause["first_level_date"] = lvl_date
                        ma_pause["first_level_source"] = src
                wclose = float(wk_close_map.get(we, c))
                if ma_pause["side"] == "long" and ma_pause.get("first_level") is not None and wclose < float(ma_pause["first_level"]):
                    ma_pause = None
                    pending = None
                    sl_this_week = True
                elif ma_pause["side"] == "short" and ma_pause.get("first_level") is not None and wclose > float(ma_pause["first_level"]):
                    ma_pause = None
                    pending = None
                    sl_this_week = True

            if sl_this_week and (not allow_stop_and_reverse_sameweek):
                continue

            # expire / cancel reentry_watch (same idea as pending)
            if reentry_watch is not None and max_pending_weeks is not None:
                i_now = wk_date_to_idx.get(pd.Timestamp(we), None)
                i_bo = wk_date_to_idx.get(pd.Timestamp(reentry_watch.get("breakout_week")), None)
                if (i_now is not None) and (i_bo is not None):
                    if (i_now - i_bo) > int(max_pending_weeks):
                        reentry_watch = None
                else:
                    if (pd.Timestamp(we) - pd.Timestamp(reentry_watch.get("breakout_week"))).days > int(max_pending_weeks) * 7:
                        reentry_watch = None

            # cancel reentry_watch if breakout failed before re-entry
            if reentry_watch is not None:
                wclose = float(wk_close_map.get(we, c))
                if reentry_watch.get("side") == "long" and wclose < float(reentry_watch.get("break_level")):
                    reentry_watch = None
                elif reentry_watch.get("side") == "short" and wclose > float(reentry_watch.get("break_level")):
                    reentry_watch = None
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

            if position is None and pending is None and ma_pause is None and reentry_watch is None:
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
                    # ✅ 如果要求「只進場有回測」：reverse / normal 一律需要回測
                    #    但若「突破前一週」已經完成 2K 回測，則突破當週可直接進場（避免再等突破後回測）
                    if entry_requires_retest:
                        ok_prev, prev_rt_date = prev_weeks_has_retest(sig["side"], we, float(sig["break_level"]))
                        if ok_prev:
                            setup2 = dict(setup)
                            setup2["retest_date"] = prev_rt_date
                            setup2["retest_source"] = "PREV_WEEKS"
                            open_pos(we, float(sig["wk_close"]), sig["side"], "WEEK_BREAK_PREV_RETEST", setup2)
                        else:
                            pending = {"side": sig["side"], **setup}
                    else:
                        # 原本行為：reverse 直接進；normal 視 use_retest_entry_for_normal_boxes 決定
                        if (sig["side"]=="long" and sig["box_trend"]=="reverse_up") or (sig["side"]=="short" and sig["box_trend"]=="reverse_down"):
                            open_pos(we, float(sig["wk_close"]), sig["side"], "WEEK_BREAK_REVERSE", setup)
                        else:
                            if use_retest_entry_for_normal_boxes:
                                ok_prev, prev_rt_date = prev_weeks_has_retest(sig["side"], we, float(sig["break_level"]))
                                if ok_prev:
                                    setup2 = dict(setup)
                                    setup2["retest_date"] = prev_rt_date
                                    setup2["retest_source"] = "PREV_WEEKS"
                                    open_pos(we, float(sig["wk_close"]), sig["side"], "WEEK_BREAK_PREV_RETEST", setup2)
                                else:
                                    pending = {"side": sig["side"], **setup}
                            else:
                                open_pos(we, float(sig["wk_close"]), sig["side"], "WEEK_BREAK", setup)



        # MA5 exit/re-entry (optional)
        if use_ma5_exit_reentry:
            sma = float(r.get("MA", np.nan))
            prev_sma = float(r.get("prev_MA", np.nan))
            prev_c = float(r.get("prev_Close", np.nan))

            # 1) Exit by MA cross (only if NOT already SL this week)
            if position is not None and d > position["entry_date"] and np.isfinite(sma) and np.isfinite(prev_sma) and np.isfinite(prev_c):
                if position["side"] == "long" and (prev_c >= prev_sma) and (c < sma):
                    # store campaign snapshot for re-entry
                    ma_pause = {k: position.get(k) for k in [
                        "side","box_id","box_trend","breakout_week","break_level","tp_level",
                        "prev_box_id","first_level","first_level_date","first_level_source","sl_mode"
                    ]}
                    ma_pause["pause_start"] = d
                    close_pos(d, c, "MA5_EXIT")
                    pending = None
                    continue
                if position["side"] == "short" and (prev_c <= prev_sma) and (c > sma):
                    ma_pause = {k: position.get(k) for k in [
                        "side","box_id","box_trend","breakout_week","break_level","tp_level",
                        "prev_box_id","first_level","first_level_date","first_level_source","sl_mode"
                    ]}
                    ma_pause["pause_start"] = d
                    close_pos(d, c, "MA5_EXIT")
                    pending = None
                    continue

            # 2) Re-enter when price crosses back over MA (while campaign alive)
            if position is None and pending is None and ma_pause is not None and np.isfinite(sma) and np.isfinite(prev_sma) and np.isfinite(prev_c):
                if ma_pause["side"] == "long" and (prev_c <= prev_sma) and (c > sma):
                    setup = {k: ma_pause[k] for k in ma_pause.keys() if k not in ("side","pause_start")}
                    open_pos(d, c, "long", "MA5_REENTRY", setup)
                    ma_pause = None
                elif ma_pause["side"] == "short" and (prev_c >= prev_sma) and (c < sma):
                    setup = {k: ma_pause[k] for k in ma_pause.keys() if k not in ("side","pause_start")}
                    open_pos(d, c, "short", "MA5_REENTRY", setup)
                    ma_pause = None

        # daily retest entry
        if position is None and pending is not None and ma_pause is None:
            if d > pd.Timestamp(pending["breakout_week"]) and i >= 1:
                d1 = dk.iloc[i-1]
                d2 = dk.iloc[i]
                if pending["side"]=="long" and retest_ok_long(d1, d2, float(pending["break_level"])):
                    setup = {k: pending[k] for k in pending.keys() if k != "side"}
                    setup["retest_date"] = pd.Timestamp(d)
                    setup["retest_source"] = "POST_BREAK"
                    open_pos(d, c, "long", "DAILY_RETEST", setup)
                    pending = None
                elif pending["side"]=="short" and retest_ok_short(d1, d2, float(pending["break_level"])):
                    setup = {k: pending[k] for k in pending.keys() if k != "side"}
                    setup["retest_date"] = pd.Timestamp(d)
                    setup["retest_source"] = "POST_BREAK"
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
