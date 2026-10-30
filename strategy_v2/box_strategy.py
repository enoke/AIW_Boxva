
from dataclasses import asdict, dataclass
import pandas as pd
import numpy as np
from typing import Any, Dict, List, Optional

from .contracts import BaseStrategy, StrategyContext, StrategyResult
from .context import context_artifacts


def backtest_box_va_retest_strategy_runtime(
    *,
    daily_csv: str,
    boxes: List[Any],
    weekly_turns: pd.DataFrame,
    daily_turns: Optional[pd.DataFrame] = None,
    tp_tolerance: float = 0.0,
    retest_tolerance: float = 0.0,
    TP_method: str = "level",
    tp_next_box_requires_same_trend: bool = False,
    box_break_rule: str = "trend_direction_only",
    allow_sameweek_va: bool = True,
    allow_stop_and_reverse_sameweek: bool = True,
    box_entry_rules: Optional[Dict[str, Dict[str, bool]]] = None,
    max_pending_weeks: Optional[int] = 5,
    pending_invalidation_on_week_end_only: bool = True,
    use_ma5_exit_reentry: bool = False,
    ma_days: int = 5,
    allow_prev_retest_entry: bool = False,
    prev_retest_lookback_weeks: int = 1,
    stop_loss_mode: str = 'recent_va',
    sl_tf: str = "week",
    force_eod_exit: bool = True,
    encoding: Optional[str] = None,
    out_trades_path: Optional[str] = None,
    max_trades_per_box: int = 1,
    breakout_strict: bool = True,
    one_trade_per_day_per_side: bool = False,
    one_level_per_breakout_week_side: bool = False,
    max_breakout_box_end_gap_weeks: Optional[int] = 2, #JP5 USI2
    retest_max_gap_days: int = 10,
    include_pending_signals: bool = False,
    daily_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """
    Clean box-sequential engine:
    - Iterate boxes in order (event_start = break_confirm_date or start_date)
    - From each box's event_start week, scan weekly breakout attempts inside the daily loop
    - A failed breakout setup can re-arm after price closes back inside the box
    - Scan daily bars for entry/TP/SL/reentry
    - Finish one box event before moving to next box
    """

    # ---------- normalize params ----------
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
    elif box_break_rule_l in ("any", "all", "any_edge", "no_limit"):
        box_break_rule_l = "any"
    else:
        raise ValueError("box_break_rule must be 'trend_direction_only' or 'any'")

    sl_mode_l = (stop_loss_mode or "recent_va").lower().strip()
    sl_tf_l = (sl_tf or "week").lower().strip()
    if sl_tf_l in ("daily", "d"):
        sl_tf_l = "day"
    elif sl_tf_l in ("weekly", "w"):
        sl_tf_l = "week"
    if sl_tf_l not in ("day", "week"):
        raise ValueError("sl_tf must be 'day' or 'week'")

    if sl_mode_l in ("recent_va", "recent", "va"):
        sl_mode_l = "recent_va"
    elif sl_mode_l in ("weekly_va", "weekly", "wva"):
        sl_mode_l = "legacy_recent_va"
        sl_tf_l = "week"
    elif sl_mode_l in ("legacy_recent_va", "legacy_va", "legacy_recent"):
        sl_mode_l = "legacy_recent_va"
    elif sl_mode_l in ("daily_retest_va", "daily_va", "dva", "daily"):
        sl_mode_l = "recent_va"
        sl_tf_l = "day"
    elif sl_mode_l in ("retest_va", "retest", "retest_level", "retest_point"):
        sl_mode_l = "retest_va"
    else:
        raise ValueError("stop_loss_mode must be 'recent_va', 'legacy_recent_va', 'weekly_va', 'daily_retest_va', or 'retest_va'")

    if box_entry_rules is None:
        box_entry_rules = {
            "up": {"enable_entry": True, "require_retest": False},
            "down": {"enable_entry": True, "require_retest": False},
            "reverse_up": {"enable_entry": True, "require_retest": True},
            "reverse_down": {"enable_entry": True, "require_retest": True},
        }

    # ---------- load daily ----------
    dk = daily_df.copy() if daily_df is not None else pd.read_csv(
        daily_csv, encoding=encoding, parse_dates=["Date"]
    )
    dk.columns = [str(c).strip() for c in dk.columns]
    dk["Date"] = pd.to_datetime(dk["Date"], errors="coerce")
    for c in ["Open", "High", "Low", "Close"]:
        dk[c] = pd.to_numeric(dk[c], errors="coerce")
    if "Volume" in dk.columns:
        dk["Volume"] = pd.to_numeric(dk["Volume"], errors="coerce")
    else:
        dk["Volume"] = np.nan
    dk = dk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).sort_values("Date").reset_index(drop=True)

    ma_days = int(ma_days)
    dk["MA"] = dk["Close"].rolling(ma_days, min_periods=ma_days).mean()
    close_ser = dk.set_index("Date")["Close"].astype(float)

    # ---------- weekly ----------
    wk = (
        dk.set_index("Date")[["Open", "High", "Low", "Close"]]
        .resample("W-FRI")
        .agg(Open=("Open", "first"), High=("High", "max"), Low=("Low", "min"), Close=("Close", "last"))
        .dropna()
        .reset_index()
    )
    wk["Date"] = pd.to_datetime(wk["Date"])
    wk = wk.sort_values("Date").reset_index(drop=True)

    wk_dates = np.array(wk["Date"].values, dtype="datetime64[ns]")
    wk_date_to_idx = {pd.Timestamp(d): i for i, d in enumerate(wk["Date"].tolist())}
    wk_close_map = dict(zip(wk["Date"].map(pd.Timestamp), wk["Close"].astype(float)))

    def _weeks_gap_bw_boxend(breakout_week, box_end_date):
        bw = pd.Timestamp(breakout_week) if pd.notna(breakout_week) else pd.NaT
        ed = pd.Timestamp(box_end_date) if pd.notna(box_end_date) else pd.NaT
        if pd.isna(bw) or pd.isna(ed):
            return None
        i_bw = wk_date_to_idx.get(bw, None)
        i_ed = wk_date_to_idx.get(ed, None)
        if i_bw is None or i_ed is None:
            return None
        return abs(int(i_bw)-int(i_ed))


    def map_week_end(d: pd.Timestamp) -> pd.Timestamp:
        pos = wk_dates.searchsorted(np.datetime64(pd.Timestamp(d)), side="left")
        if pos >= len(wk_dates):
            pos = len(wk_dates) - 1
        return pd.Timestamp(wk_dates[pos])

    dk["week_end"] = dk["Date"].map(map_week_end)

    # ---------- boxes ----------
    boxes_df = pd.DataFrame([b.__dict__ if hasattr(b, "__dict__") else dict(b) for b in boxes])
    required = {"box_id", "trend", "start_date", "end_date", "box_top", "box_bottom", "box_h"}
    miss = required - set(boxes_df.columns)
    if miss:
        raise ValueError(f"boxes missing columns: {miss}")

    boxes_df["box_id"] = pd.to_numeric(boxes_df["box_id"], errors="coerce")
    boxes_df["trend"] = boxes_df["trend"].astype(str).str.strip().str.lower()
    boxes_df["start_date"] = pd.to_datetime(boxes_df["start_date"], errors="coerce")
    boxes_df["end_date"] = pd.to_datetime(boxes_df["end_date"], errors="coerce").fillna(dk["Date"].iloc[-1])
    for c in ["box_top", "box_bottom", "box_h"]:
        boxes_df[c] = pd.to_numeric(boxes_df[c], errors="coerce")

    if "break_confirm_date" in boxes_df.columns:
        boxes_df["break_confirm_date"] = pd.to_datetime(boxes_df["break_confirm_date"], errors="coerce")
    else:
        boxes_df["break_confirm_date"] = pd.NaT

    boxes_df["event_start"] = boxes_df["break_confirm_date"].fillna(boxes_df["start_date"])
    boxes_df = boxes_df.dropna(subset=["box_id", "event_start", "box_top", "box_bottom", "box_h"])
    boxes_df = boxes_df.sort_values(["event_start", "box_id"]).reset_index(drop=True)

    box_volume_sum = []
    box_volume_avg = []
    box_trade_days = []
    for _, bx in boxes_df.iterrows():
        mask = (dk["Date"] >= pd.Timestamp(bx["start_date"])) & (dk["Date"] <= pd.Timestamp(bx["end_date"]))
        seg_vol = dk.loc[mask, "Volume"]
        day_count = int(mask.sum())
        box_trade_days.append(day_count)
        if day_count == 0:
            box_volume_sum.append(np.nan)
            box_volume_avg.append(np.nan)
        else:
            box_volume_sum.append(float(seg_vol.sum(skipna=True)))
            box_volume_avg.append(float(seg_vol.mean(skipna=True)) if seg_vol.notna().any() else np.nan)
    boxes_df["box_volume_sum"] = box_volume_sum
    boxes_df["box_volume_avg"] = box_volume_avg
    boxes_df["box_trade_days"] = box_trade_days

    boxes_by_id = {int(r["box_id"]): r for _, r in boxes_df.iterrows()}

    # Processing order for de-dup "first wins": latest event_start then higher box_id.
    boxes_iter_df = boxes_df.sort_values(["event_start", "box_id"], ascending=[False, False]).reset_index(drop=True)

    def _box_side(trend_value: str) -> Optional[str]:
        tr = str(trend_value).lower().strip()
        if tr in ("up", "reverse_up"):
            return "long"
        if tr in ("down", "reverse_down"):
            return "short"
        return None

    def _box_supersedes_side(trend_value: str, side: str) -> bool:
        tr = str(trend_value).lower().strip()
        side_l = str(side).lower().strip()
        return (tr == "reverse_up" and side_l == "short") or (tr == "reverse_down" and side_l == "long")

    def _box_confirm_date(row) -> pd.Timestamp:
        confirm = row.get("break_confirm_date", pd.NaT)
        if pd.isna(confirm):
            confirm = row.get("event_start", pd.NaT)
        return pd.Timestamp(confirm) if pd.notna(confirm) else pd.NaT

    # ---------- weekly VA ----------
    wva = weekly_turns.copy()
    wva.columns = [str(c).strip() for c in wva.columns]
    wva["type"] = wva["type"].astype(str).str.strip().str.lower()
    wva["turn_date"] = pd.to_datetime(wva["turn_date"], errors="coerce")
    wva["value"] = pd.to_numeric(wva["value"], errors="coerce")
    wva = wva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

    def wva_latest_since(level_type: str, start_week: pd.Timestamp, current_week: pd.Timestamp):
        cand = wva[(wva["type"] == level_type) & (wva["turn_date"] >= start_week) & (wva["turn_date"] <= current_week)]
        if not allow_sameweek_va:
            cand = cand[cand["turn_date"] > start_week]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def wva_prev_box_nearest(level_type: str, prev_box_id: Optional[int], breakout_week: pd.Timestamp):
        if prev_box_id is None or prev_box_id not in boxes_by_id:
            return None
        pb = boxes_by_id[prev_box_id]
        cand = wva[
            (wva["type"] == level_type)
            & (wva["turn_date"] >= pd.Timestamp(pb["start_date"]))
            & (wva["turn_date"] <= pd.Timestamp(pb["end_date"]))
            & (wva["turn_date"] <= breakout_week)
        ]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def wva_recent_level(level_type: str, current_week: pd.Timestamp):
        cand = wva[(wva["type"] == level_type) & (wva["turn_date"] <= pd.Timestamp(current_week))]
        if not allow_sameweek_va:
            cand = cand[cand["turn_date"] < pd.Timestamp(current_week)]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def compute_legacy_first_level(side: str, breakout_week: pd.Timestamp, current_week: pd.Timestamp, prev_box_id: Optional[int]):
        lt = "support" if side == "long" else "resistance"
        lv = wva_latest_since(lt, breakout_week, current_week)
        if lv is not None:
            return lv[0], lv[1], "WVA_since_breakout"
        pv = wva_prev_box_nearest(lt, prev_box_id, breakout_week)
        if pv is not None:
            return pv[0], pv[1], "WVA_prev_box"
        return None, pd.NaT, "NONE"

    def compute_first_level(side: str, breakout_week: pd.Timestamp, current_week: pd.Timestamp, prev_box_id: Optional[int]):
        lt = "support" if side == "long" else "resistance"
        if sl_mode_l == "legacy_recent_va":
            return compute_legacy_first_level(side, breakout_week, current_week, prev_box_id)
        lv = wva_recent_level(lt, current_week)
        if lv is not None:
            return lv[0], lv[1], "WVA_recent"
        return None, pd.NaT, "NONE"

    # ---------- daily VA (optional) ----------
    dva = None
    if sl_mode_l in ("recent_va", "legacy_recent_va") and sl_tf_l == "day" and daily_turns is not None:
        dva = daily_turns.copy()
        dva.columns = [str(c).strip() for c in dva.columns]
        dva["type"] = dva["type"].astype(str).str.strip().str.lower()
        dva["turn_date"] = pd.to_datetime(dva["turn_date"], errors="coerce")
        dva["value"] = pd.to_numeric(dva["value"], errors="coerce")
        dva = dva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)
    elif sl_mode_l == "daily_retest_va":
        if daily_turns is None:
            raise ValueError("daily_turns is required when stop_loss_mode='daily_retest_va'")
        dva = daily_turns.copy()
        dva.columns = [str(c).strip() for c in dva.columns]
        dva["type"] = dva["type"].astype(str).str.strip().str.lower()
        dva["turn_date"] = pd.to_datetime(dva["turn_date"], errors="coerce")
        dva["value"] = pd.to_numeric(dva["value"], errors="coerce")
        dva = dva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

    def compute_retest_sl_level(side: str, breakout_week: pd.Timestamp, entry_date: pd.Timestamp):
        if dva is None:
            return None, pd.NaT, "NONE"
        lt = "support" if side == "long" else "resistance"
        cand = dva[(dva["type"] == lt) & (dva["turn_date"] >= breakout_week) & (dva["turn_date"] <= entry_date)]
        if cand.empty:
            return None, pd.NaT, "NONE"
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"]), "DVA_retest"

    def compute_recent_day_level(side: str, check_date: pd.Timestamp):
        if dva is None:
            return None, pd.NaT, "NONE"
        lt = "support" if side == "long" else "resistance"
        cand = dva[(dva["type"] == lt) & (dva["turn_date"] <= pd.Timestamp(check_date))]
        if cand.empty:
            return None, pd.NaT, "NONE"
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"]), "DVA_recent"

    def sync_stop_level(p: Dict[str, Any], level: float, level_date: Any, source: str) -> float:
        lv = float(level)
        ld = pd.Timestamp(level_date) if pd.notna(level_date) else pd.NaT
        p["first_level"] = lv
        p["first_level_date"] = ld
        p["first_level_source"] = source
        p["sl_level"] = lv
        p["sl_level_date"] = ld
        p["sl_level_source"] = source
        p["sl_mode"] = sl_mode_l
        p["stop_loss_mode"] = sl_mode_l
        p["sl_tf"] = sl_tf_l
        return lv

    def sync_recent_va_stop(p: Dict[str, Any], check_date: pd.Timestamp, check_week: pd.Timestamp) -> float:
        if sl_tf_l == "day":
            lv, ld, src = compute_recent_day_level(p["side"], check_date)
        else:
            lv, ld, src = compute_first_level(p["side"], p["breakout_week"], check_week, p.get("prev_box_id"))
        if lv is not None:
            return sync_stop_level(p, lv, ld, src)
        fallback = p.get("first_level", p.get("break_level", np.nan))
        if pd.isna(fallback):
            fallback = p.get("break_level", np.nan)
        return sync_stop_level(p, float(fallback), p.get("first_level_date", p.get("breakout_week", pd.NaT)), f"{sl_mode_l}_fallback")

    # ---------- retest helper ----------
    def retest_ok_long(d1: pd.Series, d2: pd.Series, level: float) -> bool:
        single_red_retest = (
            float(d2["Close"]) > float(d2["Open"])
            and float(d2["Low"]) <= level + retest_tolerance
            and float(d2["High"]) >= level - retest_tolerance
        )
        if single_red_retest:
            return True

        if not (float(d1["Close"]) < float(d1["Open"]) and float(d2["Close"]) > float(d2["Open"])):
            return False
        return (min(float(d1["Low"]), float(d2["Low"])) <= level + retest_tolerance) and                (max(float(d1["High"]), float(d2["High"])) >= level - retest_tolerance)

    def retest_ok_short(d1: pd.Series, d2: pd.Series, level: float) -> bool:
        single_green_retest = (
            float(d2["Close"]) < float(d2["Open"])
            and float(d2["High"]) >= level - retest_tolerance
            and float(d2["Low"]) <= level + retest_tolerance
        )
        if single_green_retest:
            return True

        if not (float(d1["Close"]) > float(d1["Open"]) and float(d2["Close"]) < float(d2["Open"])):
            return False
        return (max(float(d1["High"]), float(d2["High"])) >= level - retest_tolerance) and                (min(float(d1["Low"]), float(d2["Low"])) <= level + retest_tolerance)


    def pick_retest_pair(dsub: pd.DataFrame, j: int, retest_max_gap_days: int):
        """
        Return (d1, d2) for retest check.
        - retest_max_gap_days <= 0: require consecutive bars (j-1, j)
        - retest_max_gap_days  > 0: allow non-consecutive bars with date gap <= N days
        """
        if j < 1:
            return None, None

        d2 = dsub.iloc[j]
        t2 = pd.Timestamp(d2["Date"])

        if int(retest_max_gap_days) <= 0:
            return dsub.iloc[j - 1], d2

        for k in range(j - 1, -1, -1):
            d1 = dsub.iloc[k]
            t1 = pd.Timestamp(d1["Date"])
            gap_days = (t2 - t1).days
            if gap_days < 0:
                continue
            if gap_days <= int(retest_max_gap_days):
                return d1, d2
            if gap_days > int(retest_max_gap_days):
                break
        return None, None

    def prev_weeks_has_retest(side: str, breakout_week_end: pd.Timestamp, level: float):
        if not allow_prev_retest_entry:
            return False, None
        i_we = wk_date_to_idx.get(pd.Timestamp(breakout_week_end), None)
        if i_we is None or i_we <= 0:
            return False, None
        n = max(1, int(prev_retest_lookback_weeks))
        latest = None
        for k in range(1, min(n, i_we) + 1):
            we_k = pd.Timestamp(wk.loc[i_we - k, "Date"])
            dsub = dk[dk["week_end"] == we_k].reset_index(drop=True)
            for j in range(1, len(dsub)):
                d1, d2 = pick_retest_pair(dsub, j, retest_max_gap_days)
                if d1 is None or d2 is None:
                    continue
                ok = retest_ok_long(d1, d2, level) if side == "long" else retest_ok_short(d1, d2, level)
                if ok:
                    dd = pd.Timestamp(d2["Date"])
                    if latest is None or dd > latest:
                        latest = dd
        return (latest is not None), latest

    # ---------- trade helpers ----------
    trades: List[Dict[str, Any]] = []
    pending_signals: List[Dict[str, Any]] = []
    box_trade_count: Dict[int, int] = {}
    used_entry_day_side = set()  # (entry_date, side)
    used_breakout_week_side = set()  # (breakout_week, side)

    def append_pending_signal(p: Dict[str, Any]) -> None:
        if not include_pending_signals or p is None:
            return
        side = str(p.get("side", "")).strip().lower()
        pending_signals.append({
            "record_type": "pending_breakout",
            "signal_status": "pending_daily_retest",
            "side": side,
            "entry_date": pd.NaT,
            "entry_price": np.nan,
            "entry_reason": "PENDING_DAILY_RETEST",
            "box_id": p.get("box_id", np.nan),
            "box_trend": p.get("box_trend", ""),
            "breakout_week": p.get("breakout_week", pd.NaT),
            "break_level": p.get("break_level", np.nan),
            "tp_level": p.get("tp_level", np.nan),
            "box_volume_sum": p.get("box_volume_sum", np.nan),
            "box_volume_avg": p.get("box_volume_avg", np.nan),
            "box_trade_days": p.get("box_trade_days", np.nan),
            "first_level": p.get("first_level", np.nan),
            "first_level_date": p.get("first_level_date", pd.NaT),
            "first_level_source": p.get("first_level_source", ""),
            "stop_loss_mode": p.get("stop_loss_mode", p.get("sl_mode", sl_mode_l)),
            "sl_tf": p.get("sl_tf", sl_tf_l),
            "sl_mode": p.get("sl_mode", sl_mode_l),
            "sl_level": p.get("sl_level", p.get("first_level", np.nan)),
            "sl_level_date": p.get("sl_level_date", p.get("first_level_date", pd.NaT)),
            "sl_level_source": p.get("sl_level_source", p.get("first_level_source", "")),
            "exit_date": pd.NaT,
            "exit_price": np.nan,
            "exit_reason": "",
            "pnl_pct": np.nan,
            "max_drawdown_close": np.nan,
            "max_drawdown_vs_first_level": np.nan,
            "win": pd.NA,
        })

    def open_pos(setup: Dict[str, Any], entry_date: pd.Timestamp, entry_price: float, side: str, reason: str):
        ed = pd.Timestamp(entry_date).normalize()
        bw_raw = setup.get("breakout_week", pd.NaT)
        bw = pd.Timestamp(bw_raw).normalize() if pd.notna(bw_raw) else pd.NaT

        # hard de-dup guards (apply to ALL entry paths)
        if one_trade_per_day_per_side and (ed, side) in used_entry_day_side:
            return None
        if one_level_per_breakout_week_side and pd.notna(bw) and (bw, side) in used_breakout_week_side:
            return None

        # optional filter: breakout week and box end_date can differ by at most N weeks
        if max_breakout_box_end_gap_weeks is not None:
            gap_w = _weeks_gap_bw_boxend(bw, setup.get("box_end_date", pd.NaT))
            if (gap_w is None) or (gap_w > int(max_breakout_box_end_gap_weeks)):
                return None

        p = {"side": side, "entry_date": pd.Timestamp(entry_date), "entry_price": float(entry_price), "entry_reason": reason, **setup}
        if sl_mode_l == "retest_va" and reason in ("DAILY_RETEST", "WEEK_BREAK_PREV_RETEST"):
            p["first_level"] = float(p["break_level"])
            p["first_level_date"] = pd.Timestamp(entry_date)
            p["first_level_source"] = "RETEST_VA_POINT"
            p["sl_mode"] = "retest_va"
        else:
            sync_recent_va_stop(p, pd.Timestamp(entry_date), p["breakout_week"])
            p["sl_mode"] = sl_mode_l

        p["stop_loss_mode"] = p.get("sl_mode", sl_mode_l)
        p["sl_tf"] = sl_tf_l
        p["sl_level"] = p.get("first_level", np.nan)
        p["sl_level_date"] = p.get("first_level_date", pd.NaT)
        p["sl_level_source"] = p.get("first_level_source", "")

        # reserve de-dup keys only when entry is accepted
        if one_trade_per_day_per_side:
            used_entry_day_side.add((ed, side))
        if one_level_per_breakout_week_side and pd.notna(bw):
            used_breakout_week_side.add((bw, side))
        return p

    def close_pos(p: Dict[str, Any], exit_date: pd.Timestamp, exit_price: float, reason: str):
        side = p["side"]
        ep = float(p["entry_price"])
        xp = float(exit_price)
        pnl = (xp / ep - 1) * 100 if side == "long" else (ep / xp - 1) * 100

        cseg = close_ser.loc[pd.Timestamp(p["entry_date"]): pd.Timestamp(exit_date)]
        minc = float(cseg.min()) if len(cseg) > 0 else np.nan
        maxc = float(cseg.max()) if len(cseg) > 0 else np.nan
        mdd_close = (ep - minc) if side == "long" else (maxc - ep)

        fl = p.get("first_level", np.nan)
        if pd.isna(fl):
            mdd_fl = np.nan
        else:
            mdd_fl = max(0.0, float(fl) - minc) if side == "long" else max(0.0, maxc - float(fl))

        trades.append({
            "side": side,
            "entry_date": p["entry_date"],
            "entry_price": ep,
            "entry_reason": p.get("entry_reason", ""),
            "box_id": p.get("box_id", np.nan),
            "box_trend": p.get("box_trend", ""),
            "breakout_week": p.get("breakout_week", pd.NaT),
            "break_level": p.get("break_level", np.nan),
            "tp_level": p.get("tp_level", np.nan),
            "box_volume_sum": p.get("box_volume_sum", np.nan),
            "box_volume_avg": p.get("box_volume_avg", np.nan),
            "box_trade_days": p.get("box_trade_days", np.nan),
            "first_level": p.get("first_level", np.nan),
            "first_level_date": p.get("first_level_date", pd.NaT),
            "first_level_source": p.get("first_level_source", ""),
            "stop_loss_mode": p.get("stop_loss_mode", p.get("sl_mode", sl_mode_l)),
            "sl_tf": p.get("sl_tf", sl_tf_l),
            "sl_mode": p.get("sl_mode", sl_mode_l),
            "sl_level": p.get("sl_level", p.get("first_level", np.nan)),
            "sl_level_date": p.get("sl_level_date", p.get("first_level_date", pd.NaT)),
            "sl_level_source": p.get("sl_level_source", p.get("first_level_source", "")),
            "exit_date": pd.Timestamp(exit_date),
            "exit_price": xp,
            "exit_reason": reason,
            "pnl_pct": pnl,
            "max_drawdown_close": mdd_close,
            "max_drawdown_vs_first_level": mdd_fl,
            "win": pnl > 0,
        })

    # ---------- sequential over boxes ----------
    for _, b in boxes_iter_df.iterrows():
        box_id = int(b["box_id"])
        if box_trade_count.get(box_id, 0) >= int(max_trades_per_box):
            continue

        event_start = pd.Timestamp(b["event_start"])
        newer_boxes = boxes_df[
            (boxes_df["event_start"] > event_start)
            | ((boxes_df["event_start"] == event_start) & (boxes_df["box_id"] > box_id))
        ]

        def supersede_date_for_side(side: str) -> Optional[pd.Timestamp]:
            cand_dates = []
            for _, nb in newer_boxes.iterrows():
                if not _box_supersedes_side(nb.get("trend", ""), side):
                    continue
                dt = _box_confirm_date(nb)
                if pd.notna(dt):
                    cand_dates.append(pd.Timestamp(dt))
            return min(cand_dates) if cand_dates else None

        long_supersede_date = supersede_date_for_side("long")
        short_supersede_date = supersede_date_for_side("short")

        def side_superseded(side: str, date: pd.Timestamp) -> bool:
            cutoff = long_supersede_date if side == "long" else short_supersede_date
            return cutoff is not None and pd.Timestamp(date) >= cutoff

        trend = str(b["trend"]).lower().strip()
        allow_long = allow_short = True
        if box_break_rule_l == "trend_direction_only":
            if trend in ("up", "reverse_up"):
                allow_short = False
            elif trend in ("down", "reverse_down"):
                allow_long = False

        start_we = map_week_end(pd.Timestamp(b["event_start"]))
        i0 = wk_date_to_idx.get(pd.Timestamp(start_we), None)
        if i0 is None or i0 <= 0:
            continue

        top = float(b["box_top"])
        bot = float(b["box_bottom"])
        hh = float(b["box_h"])
        prev_box_id = (box_id - 1) if (box_id - 1 in boxes_by_id) else None

        pos = None
        pending = None
        ma_pause = None
        reentry_watch = None
        armed_long = True
        armed_short = True

        box_trend = str(trend).strip()
        is_reverse = box_trend.startswith("reverse")
        _rule = box_entry_rules.get(box_trend, {"enable_entry": True, "require_retest": False})
        if not bool(_rule.get("enable_entry", True)):
            continue
        need_retest = bool(_rule.get("require_retest", False))

        def tp_level_for(side: str) -> float:
            nb = boxes_by_id.get(box_id + 1, None)
            tp = None
            if nb is not None:
                nb_tr = str(nb.get("trend", "")).lower().strip()
                if side == "long":
                    if (not tp_next_box_requires_same_trend) or (trend in ("up", "reverse_up") and nb_tr == "up"):
                        tp = float(nb["box_top"])
                else:
                    if (not tp_next_box_requires_same_trend) or (trend in ("down", "reverse_down") and nb_tr == "down"):
                        tp = float(nb["box_bottom"])
            if tp is None:
                tp = top + hh if side == "long" else bot - hh
            return float(tp)

        def build_breakout_setup(side: str, breakout_week: pd.Timestamp) -> dict:
            break_level = top if side == "long" else bot
            lvl, lvl_date, src = compute_first_level(side, breakout_week, breakout_week, prev_box_id)
            return {
                "box_id": box_id,
                "box_trend": trend,
                "breakout_week": pd.Timestamp(breakout_week),
                "break_level": break_level,
                "tp_level": tp_level_for(side),
                "prev_box_id": prev_box_id,
                "first_level": lvl,
                "first_level_date": lvl_date,
                "first_level_source": src,
                "box_end_date": b.get("event_end", b.get("end_date", b.get("box_end_date", pd.NaT))),
                "box_volume_sum": b.get("box_volume_sum", np.nan),
                "box_volume_avg": b.get("box_volume_avg", np.nan),
                "box_trade_days": b.get("box_trade_days", np.nan),
            }

        # Scan from the first eligible box week. Breakout setup is detected during
        # the daily loop so a failed setup can re-arm and attempt again.
        start_date = pd.Timestamp(wk.loc[i0, "Date"]) - pd.Timedelta(days=6)
        dsub = dk[dk["Date"] >= start_date].reset_index(drop=True)

        for j in range(len(dsub)):
            r = dsub.iloc[j]
            d = pd.Timestamp(r["Date"])
            h, l, c = float(r["High"]), float(r["Low"]), float(r["Close"])
            we = pd.Timestamp(r["week_end"])
            is_week_last_day = (j == len(dsub) - 1) or (pd.Timestamp(dsub.iloc[j + 1]["week_end"]) != we)

            if pending is not None and side_superseded(pending["side"], d):
                pending = None
            if ma_pause is not None and side_superseded(ma_pause["side"], d):
                ma_pause = None
            if reentry_watch is not None and side_superseded(reentry_watch["side"], d):
                reentry_watch = None

            # pending timeout/invalidation
            if pending is not None:
                # (A) timeout: keep checking daily
                if max_pending_weeks is not None:
                    i_now = wk_date_to_idx.get(we, None)
                    i_start = wk_date_to_idx.get(pd.Timestamp(pending["breakout_week"]), None)
                    if (i_now is not None) and (i_start is not None) and ((i_now - i_start) > int(max_pending_weeks)):
                        pending = None

                # (B) weekly-close invalidation: optionally only on the last trading day of week
                if pending is not None:
                    check_weekly_invalidation = True
                    if pending_invalidation_on_week_end_only:
                        check_weekly_invalidation = is_week_last_day

                    if check_weekly_invalidation:
                        wclose = float(wk_close_map.get(we, c))
                        if pending["side"] == "long" and wclose < float(pending["break_level"]):
                            pending = None
                        elif pending["side"] == "short" and wclose > float(pending["break_level"]):
                            pending = None

            # weekly breakout attempt. A direction re-arms only after the weekly
            # close returns to the box interior, preventing repeated outside closes
            # from creating a new pending setup every week.
            if (
                pos is None
                and pending is None
                and is_week_last_day
                and box_trade_count.get(box_id, 0) < int(max_trades_per_box)
            ):
                i_now = wk_date_to_idx.get(we, None)
                if i_now is not None and i_now > 0:
                    wclose = float(wk_close_map.get(we, c))
                    prev_wclose = float(wk.loc[i_now - 1, "Close"])

                    if wclose <= top:
                        armed_long = True
                    if wclose >= bot:
                        armed_short = True

                    long_ok = (prev_wclose <= top and wclose > top) if breakout_strict else (prev_wclose <= top and wclose >= top)
                    short_ok = (prev_wclose >= bot and wclose < bot) if breakout_strict else (prev_wclose >= bot and wclose <= bot)
                    long_ok = bool(allow_long and armed_long and long_ok and not side_superseded("long", d))
                    short_ok = bool(allow_short and armed_short and short_ok and not side_superseded("short", d))

                    if long_ok or short_ok:
                        side = "long" if long_ok else "short"
                        setup = build_breakout_setup(side, we)

                        if side == "long":
                            armed_long = False
                        else:
                            armed_short = False

                        if need_retest:
                            ok_prev, rt_date = prev_weeks_has_retest(side, we, float(setup["break_level"]))
                            if ok_prev:
                                s2 = dict(setup)
                                s2["retest_date"] = rt_date
                                s2["retest_source"] = "PREV_WEEKS"
                                pos = open_pos(s2, we, wclose, side, "WEEK_BREAK_PREV_RETEST")
                            else:
                                pending = {"side": side, **setup}
                        else:
                            reason = "WEEK_BREAK_REVERSE" if is_reverse else "WEEK_BREAK"
                            pos = open_pos(setup, we, wclose, side, reason)

            # pending -> daily retest entry
            if (
                pos is None
                and pending is not None
                and not side_superseded(pending["side"], d)
                and d > pd.Timestamp(pending["breakout_week"])
                and j >= 1
            ):
                d1, d2 = pick_retest_pair(dsub, j, retest_max_gap_days)
                if d1 is not None and d2 is not None and pending["side"] == "long" and retest_ok_long(d1, d2, float(pending["break_level"])):
                    s = {k: pending[k] for k in pending if k != "side"}
                    s["retest_date"] = d
                    s["retest_source"] = "POST_BREAK"
                    pos = open_pos(s, d, c, "long", "DAILY_RETEST")
                    pending = None
                elif d1 is not None and d2 is not None and pending["side"] == "short" and retest_ok_short(d1, d2, float(pending["break_level"])):
                    s = {k: pending[k] for k in pending if k != "side"}
                    s["retest_date"] = d
                    s["retest_source"] = "POST_BREAK"
                    pos = open_pos(s, d, c, "short", "DAILY_RETEST")
                    pending = None

            # reentry after DVA SL
            if pos is None and pending is None and ma_pause is None and reentry_watch is not None and j >= 1:
                prev_c = float(dsub.iloc[j - 1]["Close"])
                lvl = float(reentry_watch.get("first_level"))
                if np.isfinite(prev_c) and np.isfinite(lvl):
                    if reentry_watch["side"] == "long" and not side_superseded("long", d) and (prev_c <= lvl) and (c > lvl):
                        s = {k: reentry_watch[k] for k in reentry_watch if k not in ("side", "watch_start")}
                        pos = open_pos(s, d, c, "long", "DVA_SL_REENTRY")
                        reentry_watch = None
                    elif reentry_watch["side"] == "short" and not side_superseded("short", d) and (prev_c >= lvl) and (c < lvl):
                        s = {k: reentry_watch[k] for k in reentry_watch if k not in ("side", "watch_start")}
                        pos = open_pos(s, d, c, "short", "DVA_SL_REENTRY")
                        reentry_watch = None

            if pos is None:
                continue

            # TP
            if d > pos["entry_date"]:
                if pos["side"] == "long" and h >= float(pos["tp_level"]) - tp_tolerance:
                    xp = c if TP_method_l == "touch_close" else float(pos["tp_level"])
                    close_pos(pos, d, xp, "TP")
                    box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                    pos = None
                    break
                if pos["side"] == "short" and l <= float(pos["tp_level"]) + tp_tolerance:
                    xp = c if TP_method_l == "touch_close" else float(pos["tp_level"])
                    close_pos(pos, d, xp, "TP")
                    box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                    pos = None
                    break

            # daily SL modes
            if (
                d > pos["entry_date"]
                and (
                    pos.get("sl_mode") == "retest_va"
                    or (pos.get("sl_mode") in ("recent_va", "legacy_recent_va") and pos.get("sl_tf", sl_tf_l) == "day")
                )
                and pos.get("first_level") is not None
            ):
                if pos.get("sl_mode") in ("recent_va", "legacy_recent_va") and pos.get("sl_tf", sl_tf_l) == "day":
                    sync_recent_va_stop(pos, d, we)
                fl = float(pos["first_level"])
                hit = (pos["side"] == "long" and c < fl) or (pos["side"] == "short" and c > fl)
                if hit:
                    if allow_stop_and_reverse_sameweek and not side_superseded(pos["side"], d):
                        reentry_watch = {
                            "side": pos["side"],
                            "box_id": pos["box_id"],
                            "box_trend": pos["box_trend"],
                            "breakout_week": pos["breakout_week"],
                            "break_level": pos["break_level"],
                            "tp_level": pos["tp_level"],
                            "prev_box_id": pos.get("prev_box_id"),
                            "first_level": pos.get("first_level"),
                            "first_level_date": pos.get("first_level_date"),
                            "first_level_source": pos.get("first_level_source"),
                            "stop_loss_mode": pos.get("stop_loss_mode", pos.get("sl_mode", sl_mode_l)),
                            "sl_tf": pos.get("sl_tf", sl_tf_l),
                            "sl_mode": pos.get("sl_mode", sl_mode_l),
                            "sl_level": pos.get("sl_level", pos.get("first_level")),
                            "sl_level_date": pos.get("sl_level_date", pos.get("first_level_date")),
                            "sl_level_source": pos.get("sl_level_source", pos.get("first_level_source")),
                            "box_volume_sum": pos.get("box_volume_sum", np.nan),
                            "box_volume_avg": pos.get("box_volume_avg", np.nan),
                            "box_trade_days": pos.get("box_trade_days", np.nan),
                            "watch_start": d,
                        }
                    close_pos(pos, d, c, "SL")
                    box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                    pos = None
                    if not allow_stop_and_reverse_sameweek:
                        break
                    continue

            # recent VA modes check weekly stops only at week close.
            if d == we and pos is not None and pos.get("sl_mode", "recent_va") in ("recent_va", "legacy_recent_va") and pos.get("sl_tf", sl_tf_l) == "week":
                sync_recent_va_stop(pos, d, we)
                wclose = float(wk_close_map.get(we, c))
                if pos.get("first_level") is not None:
                    hit = (pos["side"] == "long" and wclose < float(pos["first_level"])) or                           (pos["side"] == "short" and wclose > float(pos["first_level"]))
                    if hit:
                        close_pos(pos, we, wclose, "SL")
                        box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                        pos = None
                        break

            # MA5 exit/reentry
            if use_ma5_exit_reentry and pos is not None and j >= 1:
                sma = float(r.get("MA", np.nan))
                prev_sma = float(dsub.iloc[j - 1].get("MA", np.nan))
                prev_c = float(dsub.iloc[j - 1]["Close"])
                if np.isfinite(sma) and np.isfinite(prev_sma) and np.isfinite(prev_c):
                    if pos["side"] == "long" and (prev_c >= prev_sma) and (c < sma):
                        if not side_superseded("long", d):
                            ma_pause = {k: pos.get(k) for k in [
                                "side","box_id","box_trend","breakout_week","break_level","tp_level",
                                "prev_box_id","first_level","first_level_date","first_level_source",
                                "stop_loss_mode","sl_tf","sl_mode","sl_level","sl_level_date","sl_level_source",
                                "box_volume_sum","box_volume_avg","box_trade_days"
                            ]}
                            ma_pause["pause_start"] = d
                        close_pos(pos, d, c, "MA5_EXIT")
                        box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                        pos = None
                        continue
                    if pos["side"] == "short" and (prev_c <= prev_sma) and (c > sma):
                        if not side_superseded("short", d):
                            ma_pause = {k: pos.get(k) for k in [
                                "side","box_id","box_trend","breakout_week","break_level","tp_level",
                                "prev_box_id","first_level","first_level_date","first_level_source",
                                "stop_loss_mode","sl_tf","sl_mode","sl_level","sl_level_date","sl_level_source",
                                "box_volume_sum","box_volume_avg","box_trade_days"
                            ]}
                            ma_pause["pause_start"] = d
                        close_pos(pos, d, c, "MA5_EXIT")
                        box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                        pos = None
                        continue

            if use_ma5_exit_reentry and pos is None and pending is None and ma_pause is not None and j >= 1:
                sma = float(r.get("MA", np.nan))
                prev_sma = float(dsub.iloc[j - 1].get("MA", np.nan))
                prev_c = float(dsub.iloc[j - 1]["Close"])
                if np.isfinite(sma) and np.isfinite(prev_sma) and np.isfinite(prev_c):
                    if ma_pause["side"] == "long" and not side_superseded("long", d) and (prev_c <= prev_sma) and (c > sma):
                        s = {k: ma_pause[k] for k in ma_pause if k not in ("side", "pause_start")}
                        pos = open_pos(s, d, c, "long", "MA5_REENTRY")
                        ma_pause = None
                    elif ma_pause["side"] == "short" and not side_superseded("short", d) and (prev_c >= prev_sma) and (c < sma):
                        s = {k: ma_pause[k] for k in ma_pause if k not in ("side", "pause_start")}
                        pos = open_pos(s, d, c, "short", "MA5_REENTRY")
                        ma_pause = None

        if pos is None and pending is not None:
            append_pending_signal(pending)

        if pos is not None and force_eod_exit:
            close_pos(pos, pd.Timestamp(dk.iloc[-1]["Date"]), float(dk.iloc[-1]["Close"]), "EOD_EXIT")
            box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1

    trades_df = pd.DataFrame(trades + pending_signals)
    if not trades_df.empty:
        trades_df = trades_df.sort_values("entry_date").reset_index(drop=True)

    if out_trades_path:
        trades_df.to_csv(out_trades_path, index=False, encoding="utf-8-sig")
    return trades_df


@dataclass
class BoxConfig:
    retest_tolerance: float = 0.0
    TP_method: str = "level"
    tp_tolerance: float = 0.0
    tp_next_box_requires_same_trend: bool = False
    box_break_rule: str = "trend_direction_only"
    allow_sameweek_va: bool = True
    allow_stop_and_reverse_sameweek: bool = True
    box_entry_rules: Optional[Dict[str, Dict[str, bool]]] = None
    max_pending_weeks: Optional[int] = 5
    pending_invalidation_on_week_end_only: bool = True
    use_ma5_exit_reentry: bool = False
    ma_days: int = 5
    allow_prev_retest_entry: bool = False
    prev_retest_lookback_weeks: int = 1
    stop_loss_mode: str = "recent_va"
    sl_tf: str = "week"
    force_eod_exit: bool = True
    encoding: Optional[str] = None
    out_trades_path: Optional[str] = None
    max_trades_per_box: int = 1
    breakout_strict: bool = True
    one_trade_per_day_per_side: bool = False
    one_level_per_breakout_week_side: bool = False
    max_breakout_box_end_gap_weeks: Optional[int] = 2
    retest_max_gap_days: int = 10
    include_pending_signals: bool = False


class BoxStrategy(BaseStrategy):
    def __init__(self, config: BoxConfig) -> None:
        self.config = config

    def run(self, context: StrategyContext) -> StrategyResult:
        kwargs = asdict(self.config)
        kwargs["out_trades_path"] = None
        trades = backtest_box_va_retest_strategy_runtime(
            daily_csv=str(context.paths.daily_csv),
            daily_df=context.daily,
            boxes=context.weekly_boxes,
            weekly_turns=context.weekly_turns,
            daily_turns=context.daily_turns,
            **kwargs,
        )
        return StrategyResult(
            trades=trades,
            artifacts=context_artifacts(context),
            diagnostics={"strategy": "BOX", "product": context.product},
        )
