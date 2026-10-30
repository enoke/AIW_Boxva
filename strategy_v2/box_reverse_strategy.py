from dataclasses import asdict, dataclass
import pandas as pd
import numpy as np
from typing import Any, Dict, List, Optional

from .contracts import BaseStrategy, StrategyContext, StrategyResult
from .context import context_artifacts


DEFAULT_BOX_REVERSE_CONFIG: Dict[str, Any] = {
    "retest_tolerance": 0.2,
    "tp_tolerance": 0.0,
    "tp_method": "level",
    "box_break_rule": "trend_direction_only",
    "allow_sameweek_va": True,
    "reverse_max_pending_weeks": 10,
    "reverse_invalidation_on_week_end_only": True,
    "reverse_retest_max_gap_days": 10,
    "reverse_stop_on": "weekly_close",
    "stop_loss_mode": "recent_va",
    "sl_tf": "week",
    "force_eod_exit": True,
    "out_trades_path": "trades_out_reverse.csv",
    "max_trades_per_box": 1,
    "breakout_strict": True,
    "max_breakout_box_end_gap_weeks": 2,
    "entry_mode": "reverse_daily_retest",
}


def backtest_box_reverse_strategy_runtime(
    *,
    daily_csv: str,
    boxes: List[Any],
    weekly_turns: pd.DataFrame,
    daily_turns: Optional[pd.DataFrame] = None,
    retest_tolerance: float = 0.2,
    tp_tolerance: float = 0.0,
    tp_method: str = "level",
    box_break_rule: str = "trend_direction_only",
    allow_sameweek_va: bool = True,
    reverse_max_pending_weeks: Optional[int] = 10,
    reverse_invalidation_on_week_end_only: bool = True,
    reverse_retest_max_gap_days: int = 10,
    reverse_stop_on: str = "weekly_close",
    stop_loss_mode: str = "recent_va",
    sl_tf: str = "week",
    force_eod_exit: bool = True,
    encoding: Optional[str] = None,
    out_trades_path: Optional[str] = None,
    max_trades_per_box: int = 1,
    breakout_strict: bool = True,
    max_breakout_box_end_gap_weeks: Optional[int] = 2,
    entry_mode: str = "reverse_daily_retest",
    include_pending_signals: bool = False,
    daily_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    entry_mode_l = (entry_mode or "reverse_daily_retest").lower().strip()
    if entry_mode_l in ("reverse_daily_retest", "daily_retest", "retest"):
        entry_mode_l = "reverse_daily_retest"
    elif entry_mode_l in ("reverse_breakout_no_retest", "breakout_no_retest", "breakout", "no_retest"):
        entry_mode_l = "reverse_breakout_no_retest"
    else:
        raise ValueError("entry_mode must be 'reverse_daily_retest' or 'reverse_breakout_no_retest'")

    tp_method_l = (tp_method or "level").lower().strip()
    if tp_method_l in ("touchclose", "touch_close", "close", "c"):
        tp_method_l = "touch_close"
    elif tp_method_l in ("level", "tp_level", "price_level"):
        tp_method_l = "level"
    else:
        raise ValueError("tp_method must be 'touch_close' or 'level'")

    box_break_rule_l = (box_break_rule or "trend_direction_only").lower().strip()
    if box_break_rule_l in ("trend_direction_only", "trend_only", "direction_only", "trend"):
        box_break_rule_l = "trend_direction_only"
    elif box_break_rule_l in ("any", "all", "any_edge", "no_limit"):
        box_break_rule_l = "any"
    else:
        raise ValueError("box_break_rule must be 'trend_direction_only' or 'any'")

    reverse_stop_on_l = (reverse_stop_on or "weekly_close").lower().strip()
    if reverse_stop_on_l in ("daily_close", "close", "daily"):
        reverse_stop_on_l = "daily_close"
    elif reverse_stop_on_l in ("weekly_close", "week_close", "weekly", "week", "w"):
        reverse_stop_on_l = "weekly_close"
    else:
        raise ValueError("reverse_stop_on must be 'daily_close' or 'weekly_close'")

    stop_loss_mode_l = (stop_loss_mode or "recent_va").lower().strip()
    sl_tf_l = (sl_tf or "week").lower().strip()
    if sl_tf_l in ("daily", "d"):
        sl_tf_l = "day"
    elif sl_tf_l in ("weekly", "w"):
        sl_tf_l = "week"
    if sl_tf_l not in ("day", "week"):
        raise ValueError("sl_tf must be 'day' or 'week'")

    if stop_loss_mode_l in ("recent_va", "recent", "va"):
        stop_loss_mode_l = "recent_va"
    elif stop_loss_mode_l in ("weekly_va", "weekly", "wva"):
        stop_loss_mode_l = "legacy_recent_va"
        sl_tf_l = "week"
    elif stop_loss_mode_l in ("legacy_recent_va", "legacy_va", "legacy_recent"):
        stop_loss_mode_l = "legacy_recent_va"
    elif stop_loss_mode_l in ("reverse_level", "reverse", "level", "old"):
        stop_loss_mode_l = "reverse_level"
    else:
        raise ValueError("stop_loss_mode must be 'recent_va', 'legacy_recent_va', 'weekly_va', or 'reverse_level'")

    dk = daily_df.copy() if daily_df is not None else pd.read_csv(
        daily_csv, encoding=encoding, parse_dates=["Date"]
    )
    dk.columns = [str(c).strip() for c in dk.columns]
    dk["Date"] = pd.to_datetime(dk["Date"], errors="coerce")
    for c in ["Open", "High", "Low", "Close"]:
        dk[c] = pd.to_numeric(dk[c], errors="coerce")
    dk = dk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).sort_values("Date").reset_index(drop=True)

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

    def _weeks_gap_bw_boxend(breakout_week: Any, box_end_date: Any) -> Optional[int]:
        bw = pd.Timestamp(breakout_week) if pd.notna(breakout_week) else pd.NaT
        ed = pd.Timestamp(box_end_date) if pd.notna(box_end_date) else pd.NaT
        if pd.isna(bw) or pd.isna(ed):
            return None
        i_bw = wk_date_to_idx.get(bw, None)
        i_ed = wk_date_to_idx.get(ed, None)
        if i_bw is None or i_ed is None:
            return None
        return abs(int(i_bw) - int(i_ed))

    def map_week_end(d: pd.Timestamp) -> pd.Timestamp:
        pos = wk_dates.searchsorted(np.datetime64(pd.Timestamp(d)), side="left")
        if pos >= len(wk_dates):
            pos = len(wk_dates) - 1
        return pd.Timestamp(wk_dates[pos])

    dk["week_end"] = dk["Date"].map(map_week_end)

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
    boxes_df = boxes_df.dropna(subset=["box_id", "event_start", "box_top", "box_bottom", "box_h"]).copy()
    boxes_df = boxes_df.sort_values(["event_start", "box_id"]).reset_index(drop=True)
    boxes_by_id = {int(r["box_id"]): r for _, r in boxes_df.iterrows()}
    boxes_iter_df = boxes_df.sort_values(["event_start", "box_id"], ascending=[False, False]).reset_index(drop=True)

    wva = weekly_turns.copy()
    wva.columns = [str(c).strip() for c in wva.columns]
    wva["type"] = wva["type"].astype(str).str.strip().str.lower()
    wva["turn_date"] = pd.to_datetime(wva["turn_date"], errors="coerce")
    wva["value"] = pd.to_numeric(wva["value"], errors="coerce")
    wva = wva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

    dva = None
    if daily_turns is not None:
        dva = daily_turns.copy()
        dva.columns = [str(c).strip() for c in dva.columns]
        dva["type"] = dva["type"].astype(str).str.strip().str.lower()
        dva["turn_date"] = pd.to_datetime(dva["turn_date"], errors="coerce")
        dva["value"] = pd.to_numeric(dva["value"], errors="coerce")
        dva = dva.dropna(subset=["turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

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
        level_type = "support" if side == "long" else "resistance"
        lv = wva_latest_since(level_type, breakout_week, current_week)
        if lv is not None:
            return lv[0], lv[1], "WVA_since_breakout"
        pv = wva_prev_box_nearest(level_type, prev_box_id, breakout_week)
        if pv is not None:
            return pv[0], pv[1], "WVA_prev_box"
        return None, pd.NaT, "NONE"

    def compute_first_level(side: str, breakout_week: pd.Timestamp, current_week: pd.Timestamp, prev_box_id: Optional[int]):
        level_type = "support" if side == "long" else "resistance"
        if stop_loss_mode_l == "legacy_recent_va":
            return compute_legacy_first_level(side, breakout_week, current_week, prev_box_id)
        lv = wva_recent_level(level_type, current_week)
        if lv is not None:
            return lv[0], lv[1], "WVA_recent"
        return None, pd.NaT, "NONE"

    def sync_stop_level(p: Dict[str, Any], level: float, level_date: Any, source: str) -> float:
        lv = float(level)
        ld = pd.Timestamp(level_date) if pd.notna(level_date) else pd.NaT
        p["first_level"] = lv
        p["first_level_date"] = ld
        p["first_level_source"] = source
        p["sl_level"] = lv
        p["sl_level_date"] = ld
        p["sl_level_source"] = source
        p["stop_loss_mode"] = stop_loss_mode_l
        p["sl_tf"] = sl_tf_l
        return lv

    def sync_reverse_level_stop(p: Dict[str, Any]) -> float:
        level_date = p.get("reverse_trigger_week", p.get("va_level_date", pd.NaT))
        return sync_stop_level(p, float(p["reverse_level"]), level_date, "reverse_level")

    def compute_recent_day_level(side: str, check_date: pd.Timestamp):
        if dva is None:
            return None, pd.NaT, "NONE"
        level_type = "support" if side == "long" else "resistance"
        cand = dva[(dva["type"] == level_type) & (dva["turn_date"] <= pd.Timestamp(check_date))]
        if cand.empty:
            return None, pd.NaT, "NONE"
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"]), "DVA_recent"

    def sync_recent_va_stop(p: Dict[str, Any], check_date: pd.Timestamp, current_week: pd.Timestamp) -> float:
        if sl_tf_l == "day":
            lv, ld, src = compute_recent_day_level(p["direction"], check_date)
        else:
            lv, ld, src = compute_first_level(
                p["direction"],
                pd.Timestamp(p["breakout_week"]),
                pd.Timestamp(current_week),
                p.get("prev_box_id"),
            )
        if lv is None:
            level_date = p.get("reverse_trigger_week", p.get("va_level_date", pd.NaT))
            return sync_stop_level(p, float(p["reverse_level"]), level_date, f"{stop_loss_mode_l}_fallback")
        return sync_stop_level(p, float(lv), ld, src)

    def retest_ok_long(d1: pd.Series, d2: pd.Series, level: float) -> bool:
        if not (float(d1["Close"]) < float(d1["Open"]) and float(d2["Close"]) > float(d2["Open"])):
            return False
        return (
            min(float(d1["Low"]), float(d2["Low"])) <= level + retest_tolerance
            and max(float(d1["High"]), float(d2["High"])) >= level - retest_tolerance
        )

    def retest_ok_short(d1: pd.Series, d2: pd.Series, level: float) -> bool:
        if not (float(d1["Close"]) > float(d1["Open"]) and float(d2["Close"]) < float(d2["Open"])):
            return False
        return (
            max(float(d1["High"]), float(d2["High"])) >= level - retest_tolerance
            and min(float(d1["Low"]), float(d2["Low"])) <= level + retest_tolerance
        )

    def pick_retest_pair(dsub: pd.DataFrame, j: int, max_gap_days: int):
        if j < 1:
            return None, None

        d2 = dsub.iloc[j]
        t2 = pd.Timestamp(d2["Date"])

        if int(max_gap_days) <= 0:
            return dsub.iloc[j - 1], d2

        for k in range(j - 1, -1, -1):
            d1 = dsub.iloc[k]
            t1 = pd.Timestamp(d1["Date"])
            gap_days = (t2 - t1).days
            if gap_days < 0:
                continue
            if gap_days <= int(max_gap_days):
                return d1, d2
            if gap_days > int(max_gap_days):
                break
        return None, None

    def find_first_opposite_box(reverse_side: str, trigger_week: pd.Timestamp, asof_date: pd.Timestamp):
        want_trends = ("up", "reverse_up") if reverse_side == "long" else ("down", "reverse_down")
        cand = boxes_df[
            boxes_df["trend"].isin(want_trends)
            & boxes_df["break_confirm_date"].notna()
            & (boxes_df["break_confirm_date"] >= pd.Timestamp(trigger_week))
            & (boxes_df["break_confirm_date"] <= pd.Timestamp(asof_date))
        ].sort_values(["break_confirm_date", "box_id"])
        if cand.empty:
            return None
        r = cand.iloc[0]
        return {
            "tp_box_id": int(r["box_id"]),
            "tp_box_trend": str(r["trend"]),
            "tp_box_break_confirm_date": pd.Timestamp(r["break_confirm_date"]),
            "tp_level": float(r["box_top"] if reverse_side == "long" else r["box_bottom"]),
        }

    def latest_wva_level(level_type: str, asof_week: pd.Timestamp):
        cutoff = pd.Timestamp(asof_week)
        if allow_sameweek_va:
            cand = wva[(wva["type"] == level_type) & (wva["turn_date"] <= cutoff)]
        else:
            cand = wva[(wva["type"] == level_type) & (wva["turn_date"] < cutoff)]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    trades: List[Dict[str, Any]] = []
    pending_signals: List[Dict[str, Any]] = []
    box_trade_count: Dict[int, int] = {}

    def append_pending_signal(p: Dict[str, Any]) -> None:
        if not include_pending_signals or p is None:
            return
        side = str(p.get("direction", p.get("side", ""))).strip().lower()
        pending_signals.append({
            "record_type": "pending_breakout",
            "signal_status": "pending_reverse_daily_retest",
            "direction": side,
            "side": side,
            "entry_date": pd.NaT,
            "entry_price": np.nan,
            "entry_reason": "PENDING_REVERSE_DAILY_RETEST",
            "exit_date": pd.NaT,
            "exit_price": np.nan,
            "exit_reason": "",
            "pnl": np.nan,
            "pnl_pct": np.nan,
            "holding_days": np.nan,
            "win": pd.NA,
            "box_id": p.get("box_id", np.nan),
            "box_trend": p.get("box_trend", ""),
            "breakout_week": p.get("breakout_week", pd.NaT),
            "break_level": p.get("break_level", np.nan),
            "origin_side": p.get("origin_side", ""),
            "stop_loss_mode": p.get("stop_loss_mode", stop_loss_mode_l),
            "sl_tf": p.get("sl_tf", sl_tf_l),
            "sl_level": p.get("sl_level", p.get("first_level", np.nan)),
            "sl_level_date": p.get("sl_level_date", p.get("first_level_date", pd.NaT)),
            "sl_level_source": p.get("sl_level_source", p.get("first_level_source", "")),
            "first_level": p.get("first_level", np.nan),
            "first_level_date": p.get("first_level_date", pd.NaT),
            "first_level_source": p.get("first_level_source", ""),
            "reverse_trigger_week": p.get("reverse_trigger_week", pd.NaT),
            "reverse_level": p.get("reverse_level", np.nan),
            "va_level_type": p.get("va_level_type", ""),
            "va_level_date": p.get("va_level_date", pd.NaT),
            "reverse_box_start": p.get("reverse_box_start", pd.NaT),
            "reverse_box_end": p.get("reverse_box_end", pd.NaT),
            "tp_level": p.get("tp_level", np.nan),
            "tp_box_id": p.get("tp_box_id", np.nan),
            "tp_box_trend": p.get("tp_box_trend", ""),
            "tp_box_break_confirm_date": p.get("tp_box_break_confirm_date", pd.NaT),
        })

    def close_pos(p: Dict[str, Any], exit_date: pd.Timestamp, exit_price: float, reason: str):
        side = p["direction"]
        ep = float(p["entry_price"])
        xp = float(exit_price)
        pnl = (xp - ep) if side == "long" else (ep - xp)
        pnl_pct = (xp / ep - 1.0) * 100.0 if side == "long" else (ep / xp - 1.0) * 100.0

        trades.append({
            "direction": side,
            "side": side,
            "entry_mode": entry_mode_l,
            "entry_date": pd.Timestamp(p["entry_date"]),
            "entry_price": ep,
            "entry_reason": p["entry_reason"],
            "exit_date": pd.Timestamp(exit_date),
            "exit_price": xp,
            "exit_reason": reason,
            "pnl": pnl,
            "pnl_pct": pnl_pct,
            "holding_days": int((pd.Timestamp(exit_date) - pd.Timestamp(p["entry_date"])).days),
            "win": pnl_pct > 0,
            "box_id": p["box_id"],
            "box_trend": p["box_trend"],
            "breakout_week": p["breakout_week"],
            "break_level": p["break_level"],
            "origin_side": p["origin_side"],
            "stop_loss_mode": p.get("stop_loss_mode", stop_loss_mode_l),
            "sl_tf": p.get("sl_tf", sl_tf_l),
            "sl_level": p.get("sl_level", p.get("first_level")),
            "sl_level_date": p.get("sl_level_date", p.get("first_level_date")),
            "sl_level_source": p.get("sl_level_source", p.get("first_level_source")),
            "first_level": p["first_level"],
            "first_level_date": p["first_level_date"],
            "first_level_source": p["first_level_source"],
            "reverse_trigger_week": p["reverse_trigger_week"],
            "reverse_level": p["reverse_level"],
            "va_level_type": p.get("va_level_type", ""),
            "va_level_date": p.get("va_level_date", pd.NaT),
            "reverse_box_start": p.get("reverse_box_start", pd.NaT),
            "reverse_box_end": p.get("reverse_box_end", pd.NaT),
            "tp_level": p.get("tp_level", np.nan),
            "tp_box_id": p.get("tp_box_id", np.nan),
            "tp_box_trend": p.get("tp_box_trend", ""),
            "tp_box_break_confirm_date": p.get("tp_box_break_confirm_date", pd.NaT),
        })

    for _, b in boxes_iter_df.iterrows():
        box_id = int(b["box_id"])
        if box_trade_count.get(box_id, 0) >= int(max_trades_per_box):
            continue

        trend = str(b["trend"]).lower().strip()
        if trend not in ("up", "down", "reverse_up", "reverse_down"):
            continue

        box_start = pd.Timestamp(b["event_start"])
        box_end = pd.Timestamp(b.get("event_end", b.get("end_date", b.get("box_end_date", pd.NaT))))
        if pd.isna(box_end):
            box_end = pd.Timestamp(dk["Date"].iloc[-1])

        start_we = map_week_end(box_start)
        end_we = map_week_end(box_end)
        i_start = wk_date_to_idx.get(pd.Timestamp(start_we), None)
        i_end = wk_date_to_idx.get(pd.Timestamp(end_we), None)
        if i_start is None or i_end is None or i_end < i_start:
            continue

        reverse_setup = None
        direction = "short" if trend in ("up", "reverse_up") else "long"
        origin_side = "long" if direction == "short" else "short"
        level_type = "support" if direction == "short" else "resistance"
        active_level = None
        active_level_date = pd.NaT

        for i in range(max(i_start, 1), i_end + 1):
            we = pd.Timestamp(wk.loc[i, "Date"])
            level_info = latest_wva_level(level_type, we)
            if level_info is not None:
                active_level, active_level_date = level_info

            if active_level is None:
                continue

            prev_c = float(wk.loc[i - 1, "Close"])
            c = float(wk.loc[i, "Close"])

            short_break = direction == "short" and prev_c >= float(active_level) and c < float(active_level)
            long_break = direction == "long" and prev_c <= float(active_level) and c > float(active_level)

            if short_break or long_break:
                reverse_setup = {
                    "direction": direction,
                    "origin_side": origin_side,
                    "box_id": box_id,
                    "box_trend": trend,
                    "breakout_week": start_we,
                    "break_level": float(active_level),
                    "first_level": float(active_level),
                    "first_level_date": active_level_date,
                    "first_level_source": "WVA_dynamic_recent",
                    "reverse_trigger_week": we,
                    "reverse_level": float(active_level),
                    "stop_loss_mode": stop_loss_mode_l,
                    "sl_level": float(active_level),
                    "sl_level_date": active_level_date,
                    "sl_level_source": "WVA_dynamic_recent",
                    "va_level_type": level_type,
                    "va_level_date": active_level_date,
                    "reverse_box_start": box_start,
                    "reverse_box_end": box_end,
                }
                break

        if reverse_setup is None:
            continue

        dsub = dk[dk["Date"] > pd.Timestamp(reverse_setup["reverse_trigger_week"])].reset_index(drop=True)
        if dsub.empty:
            append_pending_signal(reverse_setup)
            continue

        pending = dict(reverse_setup)
        pos = None
        aborted = False
        if entry_mode_l == "reverse_breakout_no_retest":
            first = dsub.iloc[0]
            entry_date = pd.Timestamp(first["Date"])
            entry_price = pd.to_numeric(first.get("Open", np.nan), errors="coerce")
            if pd.isna(entry_price):
                entry_price = pd.to_numeric(first.get("Close", np.nan), errors="coerce")
            if pd.notna(entry_price):
                we = pd.Timestamp(first["week_end"])
                pos = {
                    **pending,
                    "entry_date": entry_date,
                    "entry_price": float(entry_price),
                    "entry_reason": "REVERSE_BREAKOUT_NO_RETEST",
                }
                if stop_loss_mode_l in ("recent_va", "legacy_recent_va"):
                    sync_recent_va_stop(pos, entry_date, we)
                else:
                    sync_reverse_level_stop(pos)
                tp_info = find_first_opposite_box(pos["direction"], pos["reverse_trigger_week"], entry_date)
                if tp_info is not None:
                    pos.update(tp_info)
                pending = None

        for j in range(len(dsub)):
            r = dsub.iloc[j]
            d = pd.Timestamp(r["Date"])
            h = float(r["High"])
            l = float(r["Low"])
            c = float(r["Close"])
            we = pd.Timestamp(r["week_end"])
            is_week_last_day = (j == len(dsub) - 1) or (pd.Timestamp(dsub.iloc[j + 1]["week_end"]) != we)

            if pending is not None and pos is None:
                if reverse_max_pending_weeks is not None:
                    i_now = wk_date_to_idx.get(we, None)
                    i_start = wk_date_to_idx.get(pd.Timestamp(pending["reverse_trigger_week"]), None)
                    if (i_now is not None) and (i_start is not None) and ((i_now - i_start) > int(reverse_max_pending_weeks)):
                        pending = None
                        aborted = True
                        break

                check_invalidation = True
                if reverse_invalidation_on_week_end_only:
                    check_invalidation = is_week_last_day

                if pending is not None and check_invalidation:
                    wclose = float(wk_close_map.get(we, c))
                    if pending["direction"] == "short" and wclose > float(pending["reverse_level"]):
                        pending = None
                        aborted = True
                        break
                    if pending["direction"] == "long" and wclose < float(pending["reverse_level"]):
                        pending = None
                        aborted = True
                        break

                if pending is not None and j >= 1:
                    d1, d2 = pick_retest_pair(dsub, j, reverse_retest_max_gap_days)
                    if d1 is not None and d2 is not None:
                        if pending["direction"] == "long" and retest_ok_long(d1, d2, float(pending["reverse_level"])):
                            pos = {
                                **pending,
                                "entry_date": d,
                                "entry_price": c,
                                "entry_reason": "REVERSE_DAILY_RETEST",
                            }
                            if stop_loss_mode_l in ("recent_va", "legacy_recent_va"):
                                sync_recent_va_stop(pos, d, we)
                            else:
                                sync_reverse_level_stop(pos)
                            tp_info = find_first_opposite_box(pos["direction"], pos["reverse_trigger_week"], d)
                            if tp_info is not None:
                                pos.update(tp_info)
                            pending = None
                        elif pending["direction"] == "short" and retest_ok_short(d1, d2, float(pending["reverse_level"])):
                            pos = {
                                **pending,
                                "entry_date": d,
                                "entry_price": c,
                                "entry_reason": "REVERSE_DAILY_RETEST",
                            }
                            if stop_loss_mode_l in ("recent_va", "legacy_recent_va"):
                                sync_recent_va_stop(pos, d, we)
                            else:
                                sync_reverse_level_stop(pos)
                            tp_info = find_first_opposite_box(pos["direction"], pos["reverse_trigger_week"], d)
                            if tp_info is not None:
                                pos.update(tp_info)
                            pending = None

            if pos is None:
                continue

            if pos.get("tp_level") is None:
                tp_info = find_first_opposite_box(pos["direction"], pos["reverse_trigger_week"], d)
                if tp_info is not None:
                    pos.update(tp_info)

            if d > pos["entry_date"]:
                if stop_loss_mode_l in ("recent_va", "legacy_recent_va"):
                    stop_check = sl_tf_l == "day" or (sl_tf_l == "week" and is_week_last_day)
                    if stop_check:
                        stop_level = sync_recent_va_stop(pos, d, we)
                        stop_close = float(wk_close_map.get(we, c)) if sl_tf_l == "week" else c
                        if pos["direction"] == "long" and stop_close < stop_level:
                            close_pos(pos, d, stop_close, "SL")
                            box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                            pos = None
                            break
                        if pos["direction"] == "short" and stop_close > stop_level:
                            close_pos(pos, d, stop_close, "SL")
                            box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                            pos = None
                            break
                else:
                    stop_check = reverse_stop_on_l == "daily_close" or (
                        reverse_stop_on_l == "weekly_close" and is_week_last_day
                    )
                    stop_close = float(wk_close_map.get(we, c)) if reverse_stop_on_l == "weekly_close" else c
                    stop_level = sync_reverse_level_stop(pos)
                    if stop_check and pos["direction"] == "long" and stop_close < stop_level:
                        close_pos(pos, d, stop_close, "SL")
                        box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                        pos = None
                        break
                    if stop_check and pos["direction"] == "short" and stop_close > stop_level:
                        close_pos(pos, d, stop_close, "SL")
                        box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                        pos = None
                        break

            if d > pos["entry_date"] and pos.get("tp_level") is not None:
                if pos["direction"] == "long" and h >= float(pos["tp_level"]) - tp_tolerance:
                    xp = c if tp_method_l == "touch_close" else float(pos["tp_level"])
                    close_pos(pos, d, xp, "TP")
                    box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                    pos = None
                    break
                if pos["direction"] == "short" and l <= float(pos["tp_level"]) + tp_tolerance:
                    xp = c if tp_method_l == "touch_close" else float(pos["tp_level"])
                    close_pos(pos, d, xp, "TP")
                    box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                    pos = None
                    break

        if pos is None and pending is not None and not aborted:
            append_pending_signal(pending)

        if pos is not None and force_eod_exit:
            if stop_loss_mode_l in ("recent_va", "legacy_recent_va"):
                last_date = pd.Timestamp(dk.iloc[-1]["Date"])
                sync_recent_va_stop(pos, last_date, map_week_end(last_date))
            else:
                sync_reverse_level_stop(pos)
            close_pos(pos, pd.Timestamp(dk.iloc[-1]["Date"]), float(dk.iloc[-1]["Close"]), "EOD_EXIT")
            box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1

        if aborted:
            continue

    trades_df = pd.DataFrame(trades + pending_signals)
    if not trades_df.empty:
        trades_df = trades_df.sort_values("entry_date").reset_index(drop=True)

    if out_trades_path:
        trades_df.to_csv(out_trades_path, index=False, encoding="utf-8-sig")
    return trades_df


@dataclass
class BoxReverseConfig:
    retest_tolerance: float = 0.2
    tp_tolerance: float = 0.0
    tp_method: str = "level"
    box_break_rule: str = "trend_direction_only"
    allow_sameweek_va: bool = True
    reverse_max_pending_weeks: Optional[int] = 10
    reverse_invalidation_on_week_end_only: bool = True
    reverse_retest_max_gap_days: int = 10
    reverse_stop_on: str = "weekly_close"
    stop_loss_mode: str = "recent_va"
    sl_tf: str = "week"
    force_eod_exit: bool = True
    encoding: Optional[str] = None
    out_trades_path: Optional[str] = None
    max_trades_per_box: int = 1
    breakout_strict: bool = True
    max_breakout_box_end_gap_weeks: Optional[int] = 2
    entry_mode: str = "reverse_daily_retest"
    include_pending_signals: bool = False


class BoxReverseStrategy(BaseStrategy):
    def __init__(self, config: BoxReverseConfig) -> None:
        self.config = config

    def run(self, context: StrategyContext) -> StrategyResult:
        kwargs = asdict(self.config)
        kwargs["out_trades_path"] = None
        trades = backtest_box_reverse_strategy_runtime(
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
            diagnostics={"strategy": "BOX_reverse", "product": context.product},
        )
