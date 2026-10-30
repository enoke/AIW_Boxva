from __future__ import annotations

from dataclasses import asdict, dataclass
from typing import Any, Dict, List, Optional

import numpy as np
import pandas as pd

from .contracts import BaseStrategy, StrategyContext, StrategyResult
from .context import context_artifacts


DEFAULT_BOX_DAY_CONFIG: Dict[str, Any] = {
    "retest_tolerance": 0.2,
    "TP_method": "level",
    "tp_tolerance": 0.0,
    "tp_next_box_requires_same_trend": False,
    "entry_mode": "dva_retest",
    "box_break_rule": "trend_direction_only",
    "max_pending_days": 50,
    "force_eod_exit": True,
    "out_trades_path": "trades_out_box_day.csv",
    "max_trades_per_box": 1,
}


def backtest_box_day_va_retest_strategy_runtime(
    *,
    daily_csv: str,
    boxes: List[Any],
    daily_turns: pd.DataFrame,
    retest_tolerance: float = 0.2,
    TP_method: str = "level",
    tp_tolerance: float = 0.0,
    tp_next_box_requires_same_trend: bool = False,
    entry_mode: str = "dva_retest",
    box_break_rule: str = "trend_direction_only",
    max_pending_days: Optional[int] = 50,
    force_eod_exit: bool = True,
    encoding: Optional[str] = None,
    out_trades_path: Optional[str] = "trades_out_box_day.csv",
    max_trades_per_box: int = 1,
    include_pending_signals: bool = False,
    daily_df: Optional[pd.DataFrame] = None,
) -> pd.DataFrame:
    """Daily BOX breakout -> dynamic DVA level -> daily retest strategy."""

    tp_method_l = (TP_method or "level").lower().strip()
    if tp_method_l in ("touchclose", "touch_close", "close", "c"):
        tp_method_l = "touch_close"
    elif tp_method_l in ("level", "tp_level", "price_level"):
        tp_method_l = "level"
    else:
        raise ValueError("TP_method must be 'touch_close' or 'level'")

    entry_mode_l = (entry_mode or "dva_retest").lower().strip()
    if entry_mode_l in ("dva_retest", "dva", "va"):
        entry_mode_l = "dva_retest"
    elif entry_mode_l in ("box_edge_retest", "box_edge", "edge", "box"):
        entry_mode_l = "box_edge_retest"
    elif entry_mode_l in ("breakout_no_retest", "no_retest", "breakout", "box_breakout"):
        entry_mode_l = "breakout_no_retest"
    else:
        raise ValueError("entry_mode must be 'dva_retest', 'box_edge_retest', or 'breakout_no_retest'")

    box_break_rule_l = (box_break_rule or "trend_direction_only").lower().strip()
    if box_break_rule_l in ("trend_direction_only", "trend_only", "direction_only", "trend"):
        box_break_rule_l = "trend_direction_only"
    elif box_break_rule_l in ("any", "all", "any_edge", "no_limit"):
        box_break_rule_l = "trend_direction_only"
    else:
        raise ValueError("box_break_rule must be 'trend_direction_only' or 'any'")

    dk = daily_df.copy() if daily_df is not None else pd.read_csv(
        daily_csv, encoding=encoding, parse_dates=["Date"]
    )
    dk.columns = [str(c).strip() for c in dk.columns]
    dk["Date"] = pd.to_datetime(dk["Date"], errors="coerce")
    for c in ["Open", "High", "Low", "Close"]:
        dk[c] = pd.to_numeric(dk[c], errors="coerce")
    dk = dk.dropna(subset=["Date", "Open", "High", "Low", "Close"]).sort_values("Date").reset_index(drop=True)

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

    dva = daily_turns.copy()
    dva.columns = [str(c).strip() for c in dva.columns]
    dva["type"] = dva["type"].astype(str).str.strip().str.lower()
    dva["turn_date"] = pd.to_datetime(dva["turn_date"], errors="coerce")
    for c in ["c1_date", "c2_date"]:
        if c in dva.columns:
            dva[c] = pd.to_datetime(dva[c], errors="coerce")
    dva["value"] = pd.to_numeric(dva["value"], errors="coerce")
    dva = dva.dropna(subset=["type", "turn_date", "value"]).sort_values("turn_date").reset_index(drop=True)

    def allow_side(trend_value: str, side: str) -> bool:
        if box_break_rule_l != "trend_direction_only":
            return False
        trend_l = str(trend_value).strip().lower()
        return (side == "long" and trend_l in ("up", "reverse_up")) or (
            side == "short" and trend_l in ("down", "reverse_down")
        )

    def latest_dva_level(level_type: str, breakout_date: pd.Timestamp, current_date: pd.Timestamp):
        cand = dva[
            (dva["type"] == level_type)
            & (dva["turn_date"] > pd.Timestamp(breakout_date))
            & (dva["turn_date"] <= pd.Timestamp(current_date))
        ]
        if cand.empty:
            return None
        r = cand.iloc[-1]
        return float(r["value"]), pd.Timestamp(r["turn_date"])

    def dva_turn_touches_edge(turn: pd.Series, edge: float) -> bool:
        dates: list[pd.Timestamp] = []
        for c in ("c1_date", "c2_date"):
            if c in turn.index and pd.notna(turn.get(c)):
                dates.append(pd.Timestamp(turn[c]))
        if not dates and pd.notna(turn.get("turn_date")):
            dates.append(pd.Timestamp(turn["turn_date"]))
        if not dates:
            return False

        k = dk[dk["Date"].isin(dates)]
        if k.empty:
            return False
        return float(k["Low"].min()) <= edge <= float(k["High"].max())

    def level_survived_since(side: str, level: float, level_date: pd.Timestamp, current_date: pd.Timestamp) -> bool:
        rows = dk[(dk["Date"] >= pd.Timestamp(level_date)) & (dk["Date"] <= pd.Timestamp(current_date))]
        if rows.empty:
            return False
        if side == "long":
            return not (rows["Close"] < level).any()
        return not (rows["Close"] > level).any()

    def prebreak_dva_level(side: str, box: pd.Series, current_date: pd.Timestamp):
        if side == "long":
            level_type = "support"
            edge = float(box["box_top"])
        elif side == "short":
            level_type = "resistance"
            edge = float(box["box_bottom"])
        else:
            return None

        box_start = pd.Timestamp(box.get("start_date", box["event_start"]))
        current_date = pd.Timestamp(current_date)
        cand = dva[
            (dva["type"] == level_type)
            & (dva["turn_date"] >= box_start)
            & (dva["turn_date"] <= current_date)
        ]
        if cand.empty:
            return None

        matches: list[tuple[float, pd.Timestamp]] = []
        for _, turn in cand.iterrows():
            level = float(turn["value"])
            turn_date = pd.Timestamp(turn["turn_date"])
            if not dva_turn_touches_edge(turn, edge):
                continue
            if not level_survived_since(side, level, turn_date, current_date):
                continue
            matches.append((level, turn_date))

        if not matches:
            return None
        if side == "long":
            best_level = max(level for level, _ in matches)
            best_dates = [turn_date for level, turn_date in matches if level == best_level]
            level, turn_date = best_level, max(best_dates)
        else:
            best_level = min(level for level, _ in matches)
            best_dates = [turn_date for level, turn_date in matches if level == best_level]
            level, turn_date = best_level, max(best_dates)
        return level, turn_date

    def tp_level_for_entry(side: str, entry_date: pd.Timestamp, entry_price: float):
        d = pd.Timestamp(entry_date)
        current = boxes_df[(boxes_df["start_date"] <= d) & (boxes_df["end_date"] >= d)].copy()
        future = boxes_df[boxes_df["start_date"] > d].copy()

        candidates: list[pd.Series] = []
        if not current.empty:
            candidates.append(current.sort_values(["start_date", "event_start", "box_id"]).iloc[-1])
        if not future.empty:
            candidates.extend(
                row
                for _, row in future.sort_values(["start_date", "event_start", "box_id"]).iterrows()
            )

        for candidate in candidates:
            level = float(candidate["box_top"] if side == "long" else candidate["box_bottom"])
            if side == "long" and level - tp_tolerance > float(entry_price):
                return level, candidate
            if side == "short" and level + tp_tolerance < float(entry_price):
                return level, candidate
        return None

    def retest_ok(side: str, d1: pd.Series, d2: pd.Series, level: float) -> Optional[str]:
        if side == "long":
            single_retest = (
                float(d2["Close"]) > float(d2["Open"])
                and float(d2["Low"]) <= level + retest_tolerance
                and float(d2["Close"]) >= level
            )
            if single_retest:
                return "single"

            two_bar_retest = (
                float(d1["Close"]) < float(d1["Open"])
                and float(d2["Close"]) > float(d2["Open"])
                and min(float(d1["Low"]), float(d2["Low"])) <= level + retest_tolerance
                and max(float(d1["High"]), float(d2["High"])) >= level - retest_tolerance
                and float(d2["Close"]) >= level
            )
            return "two_bar" if two_bar_retest else None

        single_retest = (
            float(d2["Close"]) < float(d2["Open"])
            and float(d2["High"]) >= level - retest_tolerance
            and float(d2["Close"]) <= level
        )
        if single_retest:
            return "single"

        two_bar_retest = (
            float(d1["Close"]) > float(d1["Open"])
            and float(d2["Close"]) < float(d2["Open"])
            and max(float(d1["High"]), float(d2["High"])) >= level - retest_tolerance
            and min(float(d1["Low"]), float(d2["Low"])) <= level + retest_tolerance
            and float(d2["Close"]) <= level
        )
        return "two_bar" if two_bar_retest else None

    prebreak_source = "DVA_prebreak_box_edge"

    def is_prebreak_pending(pending: dict[str, Any]) -> bool:
        return pending.get("first_level_source") == prebreak_source

    def pending_cancelled_by_prebreak_level(pending: dict[str, Any], close_price: float) -> bool:
        if not is_prebreak_pending(pending):
            return False
        level = pending.get("first_level", np.nan)
        if pd.isna(level):
            return False
        if pending["side"] == "long":
            return close_price < float(level)
        return close_price > float(level)

    def pending_cancelled_by_opposite_box(pending: dict[str, Any], current_date: pd.Timestamp, close_price: float) -> bool:
        side = str(pending.get("side", "")).strip().lower()
        if side == "long":
            opposite_trends = ("down", "reverse_down")
        elif side == "short":
            opposite_trends = ("up", "reverse_up")
        else:
            return False

        breakout_date = pd.Timestamp(pending["breakout_week"])
        pending_box_id = int(pending["box_id"])
        current_date = pd.Timestamp(current_date)
        cand = boxes_df[
            (boxes_df["box_id"] != pending_box_id)
            & (boxes_df["event_start"] > breakout_date)
            & (boxes_df["event_start"] <= current_date)
            & (boxes_df["end_date"] >= current_date)
            & (boxes_df["trend"].isin(opposite_trends))
        ]
        if cand.empty:
            return False

        current_box = cand.sort_values(["event_start", "box_id"]).iloc[-1]
        if str(current_box["trend"]).strip().lower() in opposite_trends:
            return True
        return float(current_box["box_bottom"]) <= close_price <= float(current_box["box_top"])

    def opposite_trends_for_side(side: str) -> tuple[str, str]:
        return ("down", "reverse_down") if side == "long" else ("up", "reverse_up")

    def first_prebreak_block_date(box: pd.Series, side: str) -> pd.Timestamp:
        cand = boxes_df[
            (boxes_df["box_id"] != int(box["box_id"]))
            & (boxes_df["event_start"] > pd.Timestamp(box["event_start"]))
            & (boxes_df["trend"].isin(opposite_trends_for_side(side)))
        ]
        if cand.empty:
            return pd.NaT
        return pd.Timestamp(cand.iloc[0]["event_start"])

    def is_blocked_by_prebreak_turn(block_date: pd.Timestamp, current_date: pd.Timestamp) -> bool:
        return pd.notna(block_date) and pd.Timestamp(current_date) >= pd.Timestamp(block_date)

    trades: list[dict[str, Any]] = []
    pending_signals: list[dict[str, Any]] = []
    box_trade_count: dict[int, int] = {}

    def close_pos(pos: dict[str, Any], exit_date: pd.Timestamp, exit_price: float, reason: str) -> None:
        side = str(pos["side"])
        ep = float(pos["entry_price"])
        xp = float(exit_price)
        pnl = (xp - ep) if side == "long" else (ep - xp)
        pnl_pct = (xp / ep - 1.0) * 100.0 if side == "long" else (ep / xp - 1.0) * 100.0
        trades.append(
            {
                **pos,
                "direction": side,
                "exit_date": pd.Timestamp(exit_date),
                "exit_price": xp,
                "exit_reason": reason,
                "pnl": pnl,
                "pnl_pct": pnl_pct,
                "holding_days": int((pd.Timestamp(exit_date) - pd.Timestamp(pos["entry_date"])).days),
                "win": pnl_pct > 0,
                "record_type": "trade",
                "signal_status": "entry",
            }
        )

    def append_pending_signal(pending: dict[str, Any], asof_date: pd.Timestamp) -> None:
        if not include_pending_signals:
            return
        pending_signals.append(
            {
                **pending,
                "direction": pending["side"],
                "record_type": "pending_breakout",
                "signal_status": "pending_box_edge_retest"
                if pending.get("entry_mode") == "box_edge_retest"
                else "pending_dva_retest",
                "signal_date": pending.get("first_level_date", pending["breakout_week"]),
                "entry_date": pd.NaT,
                "entry_price": np.nan,
                "entry_reason": "PENDING_BOX_EDGE_RETEST"
                if pending.get("entry_mode") == "box_edge_retest"
                else "PENDING_DVA_RETEST",
                "exit_date": pd.NaT,
                "exit_price": np.nan,
                "exit_reason": "",
                "pnl": np.nan,
                "pnl_pct": np.nan,
                "holding_days": np.nan,
                "win": pd.NA,
                "pending_asof_date": pd.Timestamp(asof_date),
            }
        )

    def build_pending(side: str, box: pd.Series, breakout_date: pd.Timestamp) -> dict[str, Any]:
        box_id = int(box["box_id"])
        top = float(box["box_top"])
        bot = float(box["box_bottom"])
        trend = str(box["trend"]).strip().lower()
        break_level = top if side == "long" else bot
        return {
            "side": side,
            "direction": side,
            "box_id": box_id,
            "box_trend": trend,
            "entry_mode": entry_mode_l,
            "breakout_week": pd.Timestamp(breakout_date),
            "break_level": float(break_level),
            "reverse_level": np.nan,
            "tp_level": np.nan,
            "first_level": np.nan,
            "first_level_date": pd.NaT,
            "first_level_source": "",
            "stop_loss_mode": "dva_close",
            "sl_level": np.nan,
            "sl_level_date": pd.NaT,
            "sl_level_source": "",
        }

    def apply_prebreak_level(pending: dict[str, Any], level_info: tuple[float, pd.Timestamp]) -> None:
        level, level_date = level_info
        pending["first_level"] = float(level)
        pending["first_level_date"] = pd.Timestamp(level_date)
        pending["first_level_source"] = prebreak_source
        pending["sl_level"] = float(level)
        pending["sl_level_date"] = pd.Timestamp(level_date)
        pending["sl_level_source"] = prebreak_source

    def apply_box_edge_level(pending: dict[str, Any]) -> None:
        level = float(pending["break_level"])
        level_date = pd.Timestamp(pending["breakout_week"])
        pending["first_level"] = level
        pending["first_level_date"] = level_date
        pending["first_level_source"] = "BOX_edge_retest"

    def build_breakout_position(side: str, box: pd.Series, breakout_date: pd.Timestamp, row: pd.Series):
        entry_price = float(row["Close"])
        tp_info = tp_level_for_entry(side, breakout_date, entry_price)
        if tp_info is None:
            return None

        base = build_pending(side, box, breakout_date)
        tp_level, tp_box = tp_info
        base["first_level"] = float(base["break_level"])
        base["first_level_date"] = pd.Timestamp(breakout_date)
        base["first_level_source"] = "BOX_breakout_no_retest"
        base["sl_level"] = float(row["Open"])
        base["sl_level_date"] = pd.Timestamp(breakout_date)
        base["sl_level_source"] = "BOX_breakout_open"
        base["stop_loss_mode"] = "breakout_open_close"
        return {
            **base,
            "tp_level": float(tp_level),
            "tp_box_id": int(tp_box["box_id"]),
            "tp_box_trend": str(tp_box["trend"]),
            "tp_box_start_date": pd.Timestamp(tp_box["start_date"]),
            "tp_box_end_date": pd.Timestamp(tp_box["end_date"]),
            "entry_date": pd.Timestamp(breakout_date),
            "entry_price": entry_price,
            "entry_reason": "BOX_BREAKOUT_NO_RETEST",
            "retest_type": "none",
            "retest_date": pd.NaT,
            "signal_date": pd.Timestamp(breakout_date),
        }

    for _, box in boxes_df.iterrows():
        box_id = int(box["box_id"])
        if box_trade_count.get(box_id, 0) >= int(max_trades_per_box):
            continue

        box_start = pd.Timestamp(box["event_start"])
        box_end = pd.Timestamp(box["end_date"])
        start_positions = dk.index[dk["Date"] >= box_start].tolist()
        if not start_positions:
            continue
        start_i = max(0, int(start_positions[0]) - 1)
        dsub = dk.iloc[start_i:].reset_index(drop=True)
        if len(dsub) < 2:
            continue

        top = float(box["box_top"])
        bot = float(box["box_bottom"])
        trend = str(box["trend"]).strip().lower()
        long_prebreak_block_date = first_prebreak_block_date(box, "long")
        short_prebreak_block_date = first_prebreak_block_date(box, "short")
        pending: dict[str, Any] | None = None
        pos: dict[str, Any] | None = None

        for j in range(1, len(dsub)):
            prev = dsub.iloc[j - 1]
            row = dsub.iloc[j]
            d = pd.Timestamp(row["Date"])
            c = float(row["Close"])

            if pending is not None and max_pending_days is not None and not is_prebreak_pending(pending):
                if (d - pd.Timestamp(pending["breakout_week"])).days > int(max_pending_days):
                    pending = None

            if pos is None and pending is None:
                long_blocked = is_blocked_by_prebreak_turn(long_prebreak_block_date, d)
                short_blocked = is_blocked_by_prebreak_turn(short_prebreak_block_date, d)
                if d > box_end and long_blocked and short_blocked:
                    break
                prev_close = float(prev["Close"])
                long_ok = prev_close <= top and c > top and allow_side(trend, "long")
                short_ok = prev_close >= bot and c < bot and allow_side(trend, "short")
                if long_ok or short_ok:
                    side = "long" if long_ok else "short"
                    block_date = long_prebreak_block_date if side == "long" else short_prebreak_block_date
                    side_blocked = is_blocked_by_prebreak_turn(block_date, d)
                    if not side_blocked:
                        if entry_mode_l == "breakout_no_retest":
                            pos = build_breakout_position(side, box, d, row)
                        else:
                            pending = build_pending(side, box, d)
                            if entry_mode_l == "box_edge_retest":
                                apply_box_edge_level(pending)
                            else:
                                prebreak_level = prebreak_dva_level(side, box, d)
                                if prebreak_level is not None:
                                    apply_prebreak_level(pending, prebreak_level)

            if pos is None and pending is not None:
                if pending_cancelled_by_prebreak_level(pending, c):
                    pending = None
                    continue
                if pending_cancelled_by_opposite_box(pending, d, c):
                    pending = None
                    continue

                if entry_mode_l == "dva_retest" and not is_prebreak_pending(pending):
                    level_type = "support" if pending["side"] == "long" else "resistance"
                    level_info = latest_dva_level(level_type, pd.Timestamp(pending["breakout_week"]), d)
                    if level_info is not None:
                        level, level_date = level_info
                        pending["first_level"] = level
                        pending["first_level_date"] = level_date
                        pending["first_level_source"] = "DVA_dynamic_recent"
                        pending["sl_level"] = level
                        pending["sl_level_date"] = level_date
                        pending["sl_level_source"] = "DVA_dynamic_recent"

                level_date = pending.get("first_level_date")
                level_date_ok = False
                if pd.notna(level_date):
                    if is_prebreak_pending(pending):
                        level_date_ok = d >= pd.Timestamp(level_date)
                    else:
                        level_date_ok = d > pd.Timestamp(level_date)
                retest_kind = None
                if d > pd.Timestamp(pending["breakout_week"]) and level_date_ok:
                    retest_kind = retest_ok(pending["side"], prev, row, float(pending["first_level"]))
                if retest_kind is not None:
                    tp_info = tp_level_for_entry(pending["side"], d, c)
                    if tp_info is None:
                        pending = None
                        continue
                    tp_level, tp_box = tp_info
                    entry_reason = (
                        "BOX_EDGE_RETEST" if entry_mode_l == "box_edge_retest" else "DVA_DAILY_RETEST"
                    )
                    pos = {
                        **pending,
                        "tp_level": float(tp_level),
                        "tp_box_id": int(tp_box["box_id"]),
                        "tp_box_trend": str(tp_box["trend"]),
                        "tp_box_start_date": pd.Timestamp(tp_box["start_date"]),
                        "tp_box_end_date": pd.Timestamp(tp_box["end_date"]),
                        "entry_date": d,
                        "entry_price": c,
                        "entry_reason": entry_reason,
                        "retest_type": retest_kind,
                        "retest_date": d,
                        "signal_date": pd.Timestamp(pending["breakout_week"]),
                    }
                    if entry_mode_l == "box_edge_retest":
                        if retest_kind == "single":
                            pos["sl_level"] = float(row["Open"])
                            pos["sl_level_date"] = d
                            pos["sl_level_source"] = "BOX_edge_single_open"
                        else:
                            pos["sl_level"] = float(pending["first_level"])
                            pos["sl_level_date"] = pd.Timestamp(pending["first_level_date"])
                            pos["sl_level_source"] = "BOX_edge_two_bar_level"
                        pos["stop_loss_mode"] = "box_edge_close"
                    pending = None

            if pos is None:
                continue

            if d <= pd.Timestamp(pos["entry_date"]):
                continue

            if pos["side"] == "long" and float(row["High"]) >= float(pos["tp_level"]) - tp_tolerance:
                exit_price = c if tp_method_l == "touch_close" else float(pos["tp_level"])
                close_pos(pos, d, exit_price, "TP")
                box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                pos = None
                break
            if pos["side"] == "short" and float(row["Low"]) <= float(pos["tp_level"]) + tp_tolerance:
                exit_price = c if tp_method_l == "touch_close" else float(pos["tp_level"])
                close_pos(pos, d, exit_price, "TP")
                box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                pos = None
                break

            sl_level = pos.get("sl_level", pos.get("first_level", np.nan))
            if pd.notna(sl_level):
                hit_sl = (pos["side"] == "long" and c < float(sl_level)) or (
                    pos["side"] == "short" and c > float(sl_level)
                )
                if hit_sl:
                    close_pos(pos, d, c, "SL")
                    box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1
                    pos = None
                    break

        if pos is None and pending is not None:
            append_pending_signal(pending, pd.Timestamp(dsub.iloc[-1]["Date"]))

        if pos is not None and force_eod_exit:
            last = dk.iloc[-1]
            close_pos(pos, pd.Timestamp(last["Date"]), float(last["Close"]), "EOD_EXIT")
            box_trade_count[box_id] = box_trade_count.get(box_id, 0) + 1

    trades_df = pd.DataFrame(trades + pending_signals)
    if not trades_df.empty:
        original_order_col = "__box_day_original_order"
        trades_df[original_order_col] = range(len(trades_df))
        record_type = trades_df["record_type"].fillna("").astype(str).str.strip().str.lower()
        valid_trade = (
            record_type.eq("trade")
            & pd.to_datetime(trades_df["entry_date"], errors="coerce").notna()
            & pd.to_numeric(trades_df["entry_price"], errors="coerce").notna()
        )
        if valid_trade.any():
            trade_candidates = trades_df.loc[valid_trade].copy()
            trade_candidates["__entry_date_key"] = pd.to_datetime(trade_candidates["entry_date"], errors="coerce")
            trade_candidates["__side_key"] = trade_candidates["side"].fillna("").astype(str).str.strip().str.lower()
            trade_candidates["__breakout_sort"] = pd.to_datetime(trade_candidates["breakout_week"], errors="coerce")
            trade_candidates["__box_id_sort"] = pd.to_numeric(trade_candidates["box_id"], errors="coerce")
            winner_index = (
                trade_candidates.sort_values(
                    [
                        "__entry_date_key",
                        "__side_key",
                        "__breakout_sort",
                        "__box_id_sort",
                        original_order_col,
                    ],
                    na_position="first",
                )
                .groupby(["__entry_date_key", "__side_key"], sort=False, dropna=False)
                .tail(1)
                .index
            )
            trades_df = trades_df.loc[~valid_trade | trades_df.index.isin(winner_index)].copy()
        trades_df = trades_df.drop(columns=[original_order_col], errors="ignore")
        trades_df = trades_df.sort_values(["entry_date", "signal_date"], na_position="last").reset_index(drop=True)

    if out_trades_path:
        trades_df.to_csv(out_trades_path, index=False, encoding="utf-8-sig")
    return trades_df


@dataclass
class BoxDayConfig:
    retest_tolerance: float = 0.2
    TP_method: str = "level"
    tp_tolerance: float = 0.0
    tp_next_box_requires_same_trend: bool = False
    entry_mode: str = "dva_retest"
    box_break_rule: str = "trend_direction_only"
    max_pending_days: Optional[int] = 50
    force_eod_exit: bool = True
    encoding: Optional[str] = None
    out_trades_path: Optional[str] = None
    max_trades_per_box: int = 1
    include_pending_signals: bool = False


class BoxDayStrategy(BaseStrategy):
    def __init__(self, config: BoxDayConfig) -> None:
        self.config = config

    def run(self, context: StrategyContext) -> StrategyResult:
        kwargs = asdict(self.config)
        kwargs["out_trades_path"] = None
        trades = backtest_box_day_va_retest_strategy_runtime(
            daily_csv=str(context.paths.daily_csv),
            daily_df=context.daily,
            boxes=context.daily_boxes,
            daily_turns=context.daily_turns,
            **kwargs,
        )
        return StrategyResult(
            trades=trades,
            artifacts=context_artifacts(context),
            diagnostics={"strategy": "BOX_day", "product": context.product},
        )
