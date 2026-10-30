from __future__ import annotations

import pandas as pd
from dataclasses import dataclass, field
from typing import Literal, Optional, List, Dict, Tuple

TrendTag = Literal["up", "down", "reverse_up", "reverse_down"]
State = Literal["up", "wait_up", "down", "wait_down"]
WaitReason = Literal[
    "touch_top",
    "support_break",
    "touch_bottom",
    "prev_bottom_reclaim",
    "reversal_entry",
]


@dataclass
class Box:
    anchor_date: pd.Timestamp
    anchor_value: float
    box_h: float
    box_bottom: float
    box_top: float
    ref_low: float
    ref_high: float
    trend: TrendTag
    box_id: int
    start_date: pd.Timestamp
    ref_low_date: Optional[pd.Timestamp] = None
    ref_high_date: Optional[pd.Timestamp] = None
    end_date: Optional[pd.Timestamp] = None

    touch_confirm_date: Optional[pd.Timestamp] = None
    break_confirm_date: Optional[pd.Timestamp] = None

    prev_box_top: Optional[float] = None
    prev_box_bottom: Optional[float] = None

    # 新箱首次「達標」日期：up 箱首次 High >= box_top；down 箱首次 Low <= box_bottom
    progress_confirm_date: Optional[pd.Timestamp] = None

    events: List[Dict] = field(default_factory=list)

    def direction(self) -> Literal["up", "down"]:
        return "up" if self.trend in ("up", "reverse_up") else "down"


class BoxEngine:
    """
    積極版 + 撤銷假突破/假跌破 + persist refs 不忘最低點/最高點

    重點修正（你要求的）：
    - 同一根K棒「觸頂且收盤突破」時：
        多頭：下一個箱子的 bottom 必須用「被突破的 box_top」做基準，而不是用當天 High
        空頭：下一個箱子的 top 必須用「被突破的 box_bottom」做基準，而不是用當天 Low
    - 支援同一根K棒連續突破多格箱（cascade）
    """

    def __init__(
        self,
        *,
        anchor_date: str,
        box_h: float,
        initial_state: Literal["up", "down"] = "up",
    ) -> None:
        self.anchor_date = pd.Timestamp(anchor_date)
        self.box_h = float(box_h)
        self.initial_state = initial_state

    @staticmethod
    def _normalize_ohlc(df: pd.DataFrame) -> Tuple[pd.DataFrame, str, str, str, str]:
        df = df.copy()
        if not isinstance(df.index, pd.DatetimeIndex):
            df.index = pd.to_datetime(df.index)
        df = df.sort_index()
        cols = {c.lower(): c for c in df.columns}
        for need in ["open", "high", "low", "close"]:
            if need not in cols:
                raise ValueError(f"df must contain {need} column (case-insensitive).")
        return df, cols["open"], cols["high"], cols["low"], cols["close"]

    @staticmethod
    def _find_anchor_index(df: pd.DataFrame, anchor_date: pd.Timestamp) -> int:
        idx = df.index
        if anchor_date in idx:
            return idx.get_loc(anchor_date)
        pos = idx.searchsorted(anchor_date)
        if pos >= len(idx):
            raise ValueError("anchor_date after last date in data.")
        return int(pos)

    def build_from_csv(
        self,
        csv_path: str,
        *,
        date_col: str = "Date",
        open_col: str = "Open",
        high_col: str = "High",
        low_col: str = "Low",
        close_col: str = "Close",
        encoding: str | None = None,
    ):
        df = pd.read_csv(csv_path, encoding=encoding, parse_dates=[date_col])

        rename_map = {
            date_col: "Date",
            open_col: "Open",
            high_col: "High",
            low_col: "Low",
            close_col: "Close",
        }
        df = df.rename(columns=rename_map)

        need = {"Date", "Open", "High", "Low", "Close"}
        miss = need - set(df.columns)
        if miss:
            raise ValueError(f"CSV missing required columns: {miss}. Got columns: {list(df.columns)}")

        df = df.sort_values("Date").set_index("Date")
        return self.build(df)

    def build(self, df: pd.DataFrame):
            df, O, H, L, C = self._normalize_ohlc(df)
            start_i = self._find_anchor_index(df, self.anchor_date)

            t0 = df.index[start_i]
            r0 = df.iloc[start_i]

            state: State = "up" if self.initial_state == "up" else "down"
            if state == "up":
                anchor_value = float(r0[L])
                box_bottom = anchor_value
                box_top = anchor_value + self.box_h
                trend: TrendTag = "reverse_up"
            else:
                anchor_value = float(r0[H])
                box_top = anchor_value
                box_bottom = box_top - self.box_h
                trend = "reverse_down"

            first = Box(
                box_id=1, trend=trend, anchor_date=t0, anchor_value=anchor_value,
                box_h=self.box_h, box_bottom=box_bottom, box_top=box_top,
                ref_low=float(r0[L]), ref_high=float(r0[H]),
                start_date=t0, ref_low_date=t0, ref_high_date=t0, end_date=None, touch_confirm_date=None,
                break_confirm_date=t0, prev_box_top=None, prev_box_bottom=None,
                progress_confirm_date=None,
            )
            boxes: List[Box] = [first]
            current = first

            ref_low = current.ref_low
            ref_high = current.ref_high
            ref_low_date = t0
            ref_high_date = t0

            wait_reason: Optional[WaitReason] = None
            wait_level: Optional[float] = None

            persist_mode = False
            p_ref_high: Optional[float] = None
            p_ref_low: Optional[float] = None
            p_ref_high_date: Optional[pd.Timestamp] = None
            p_ref_low_date: Optional[pd.Timestamp] = None

            daily_rows: List[Dict] = []
            break_counts: Dict[int, int] = {}

            def inc_break_count(box_id: int) -> int:
                break_counts[box_id] = break_counts.get(box_id, 0) + 1
                return break_counts[box_id]

            def get_break_count(box_id: int) -> int:
                return break_counts.get(box_id, 0)

            def is_ref_frozen(box_id: int) -> bool:
                return get_break_count(box_id) >= 2

            def reset_refs(date: pd.Timestamp, row) -> None:
                nonlocal ref_low, ref_high, ref_low_date, ref_high_date
                ref_low = float(row[L]); ref_high = float(row[H])
                ref_low_date = date; ref_high_date = date

            def update_refs(date: pd.Timestamp, row, *, freeze_ref: bool = False) -> None:
                nonlocal ref_low, ref_high, ref_low_date, ref_high_date
                if freeze_ref:
                    return
                lo = float(row[L]); hi = float(row[H])
                if lo < ref_low:
                    ref_low = lo; ref_low_date = date
                if hi > ref_high:
                    ref_high = hi; ref_high_date = date

            def close_current_box(end_date: pd.Timestamp) -> None:
                current.end_date = end_date
                current.ref_high = ref_high
                current.ref_low = ref_low
                if hasattr(current, "ref_high_date"):
                    current.ref_high_date = ref_high_date
                if hasattr(current, "ref_low_date"):
                    current.ref_low_date = ref_low_date

            def make_box(*, start_date: pd.Timestamp, anchor_value: float, trend: TrendTag,
                        prev_top: Optional[float], prev_bottom: Optional[float]) -> Box:
                if trend in ("up", "reverse_up"):
                    btm = anchor_value; top = btm + self.box_h
                else:
                    top = anchor_value; btm = top - self.box_h
                return Box(
                    box_id=(boxes[-1].box_id + 1), trend=trend,
                    anchor_date=start_date, anchor_value=float(anchor_value),
                    box_h=self.box_h, box_bottom=float(btm), box_top=float(top),
                    ref_low=ref_low, ref_high=ref_high,
                    start_date=start_date, ref_low_date=ref_low_date, ref_high_date=ref_high_date, end_date=None,
                    touch_confirm_date=None, break_confirm_date=None,
                    prev_box_top=prev_top, prev_box_bottom=prev_bottom,
                    progress_confirm_date=None,
                )

            def rollback_last_box_into_wait_up(date: pd.Timestamp, row) -> None:
                nonlocal current, state, wait_reason, wait_level
                nonlocal ref_high, ref_low, ref_high_date, ref_low_date
                nonlocal persist_mode, p_ref_high, p_ref_low, p_ref_high_date, p_ref_low_date
                if len(boxes) < 2:
                    return
                bad = boxes.pop()
                prev = boxes[-1]
                prev.end_date = None
                prev.break_confirm_date = None
                prev.progress_confirm_date = None
                current = prev
                state = "wait_up"
                wait_reason = "support_break"
                wait_level = float(prev.box_top)

                persist_mode = True
                p_ref_high = bad.ref_high if getattr(bad, "ref_high", None) is not None else ref_high
                p_ref_low = bad.ref_low if getattr(bad, "ref_low", None) is not None else ref_low
                p_ref_high_date = getattr(bad, "ref_high_date", None) if hasattr(bad, "ref_high_date") else ref_high_date
                p_ref_low_date = getattr(bad, "ref_low_date", None) if hasattr(bad, "ref_low_date") else ref_low_date
                reset_refs(date, row)

            def rollback_last_box_into_wait_down(date: pd.Timestamp, row) -> None:
                nonlocal current, state, wait_reason, wait_level
                nonlocal ref_high, ref_low, ref_high_date, ref_low_date
                nonlocal persist_mode, p_ref_high, p_ref_low, p_ref_high_date, p_ref_low_date
                if len(boxes) < 2:
                    return
                bad = boxes.pop()
                prev = boxes[-1]
                prev.end_date = None
                prev.break_confirm_date = None
                prev.progress_confirm_date = None
                current = prev
                state = "wait_down"
                wait_reason = "prev_bottom_reclaim"
                wait_level = float(prev.box_bottom)

                persist_mode = True
                p_ref_high = bad.ref_high if getattr(bad, "ref_high", None) is not None else ref_high
                p_ref_low = bad.ref_low if getattr(bad, "ref_low", None) is not None else ref_low
                p_ref_high_date = getattr(bad, "ref_high_date", None) if hasattr(bad, "ref_high_date") else ref_high_date
                p_ref_low_date = getattr(bad, "ref_low_date", None) if hasattr(bad, "ref_low_date") else ref_low_date
                reset_refs(date, row)

            for i in range(start_i, len(df)):
                date = df.index[i]; row = df.iloc[i]
                daily_rows.append({
                    "date": date, "state": state, "wait_reason": wait_reason,
                    "box_id": current.box_id, "break_count": get_break_count(current.box_id),
                    "ref_frozen": is_ref_frozen(current.box_id), "trend": current.trend,
                    "box_top": current.box_top, "box_bottom": current.box_bottom,
                    "open": float(row[O]), "high": float(row[H]), "low": float(row[L]), "close": float(row[C]),
                    "ref_high": ref_high, "ref_low": ref_low,
                    "ref_high_date": ref_high_date, "ref_low_date": ref_low_date
                })

                if persist_mode:
                    if p_ref_low is not None and p_ref_low < ref_low:
                        ref_low = p_ref_low; ref_low_date = p_ref_low_date or ref_low_date
                    if p_ref_high is not None and p_ref_high > ref_high:
                        ref_high = p_ref_high; ref_high_date = p_ref_high_date or ref_high_date

                if state == "up":
                    update_refs(date, row, freeze_ref=is_ref_frozen(current.box_id))
                    if (current.prev_box_top is not None and current.progress_confirm_date is None
                            and float(row[C]) < float(current.prev_box_top)):
                        rollback_last_box_into_wait_up(date, row)
                        continue
                    if current.progress_confirm_date is None and float(row[H]) >= current.box_top:
                        current.progress_confirm_date = date
                    if current.prev_box_top is not None and float(row[C]) < float(current.prev_box_top):
                        state = "wait_up"; wait_reason = "support_break"; wait_level = float(current.prev_box_top); continue
                    if float(row[H]) >= current.box_top and float(row[C]) <= current.box_top:
                        state = "wait_up"; wait_reason = "touch_top"; wait_level = float(current.box_top); continue
                    if float(row[C]) > current.box_top:
                        while float(row[C]) > current.box_top:
                            inc_break_count(current.box_id)
                            prev_top = float(current.box_top)
                            close_current_box(date)
                            nb = make_box(start_date=date, anchor_value=prev_top, trend="up",
                                          prev_top=prev_top, prev_bottom=None)
                            nb.break_confirm_date = date
                            boxes.append(nb); current = nb
                            reset_refs(date, row)
                        state = "wait_up"; wait_reason = "touch_top"; wait_level = float(current.box_top); continue

                if state == "wait_up":
                    update_refs(date, row, freeze_ref=is_ref_frozen(current.box_id))
                    if wait_reason == "support_break" and wait_level is not None and float(row[C]) > float(wait_level):
                        inc_break_count(current.box_id)
                        close_current_box(date)
                        nb = make_box(start_date=date, anchor_value=float(wait_level), trend="up",
                                      prev_top=float(wait_level), prev_bottom=None)
                        nb.break_confirm_date = date
                        boxes.append(nb); current = nb
                        state = "wait_up"; wait_reason = "touch_top"; wait_level = float(current.box_top)
                        reset_refs(date, row); persist_mode = False; continue
                    if float(row[C]) > current.box_top:
                        inc_break_count(current.box_id)
                        close_current_box(date)
                        prev_top = float(current.box_top)
                        nb = make_box(start_date=date, anchor_value=prev_top, trend="up",
                                      prev_top=prev_top, prev_bottom=None)
                        nb.break_confirm_date = date
                        boxes.append(nb); current = nb
                        state = "wait_up"; wait_reason = "touch_top"; wait_level = float(current.box_top)
                        reset_refs(date, row); persist_mode = False; continue
                    if (ref_high - ref_low) >= self.box_h:
                        close_current_box(date)
                        nb = make_box(start_date=date, anchor_value=ref_high, trend="reverse_down",
                                      prev_top=None, prev_bottom=float(current.box_bottom))
                        boxes.append(nb); current = nb
                        state = "wait_down"; wait_reason = "reversal_entry"; wait_level = float(current.box_bottom)
                        reset_refs(date, row); persist_mode = False; continue

                if state == "down":
                    update_refs(date, row, freeze_ref=is_ref_frozen(current.box_id))
                    if (current.prev_box_bottom is not None and current.progress_confirm_date is None
                            and float(row[C]) > float(current.prev_box_bottom)):
                        rollback_last_box_into_wait_down(date, row)
                        continue
                    if current.progress_confirm_date is None and float(row[L]) <= current.box_bottom:
                        current.progress_confirm_date = date
                    if current.prev_box_bottom is not None and float(row[C]) > float(current.prev_box_bottom):
                        state = "wait_down"; wait_reason = "prev_bottom_reclaim"; wait_level = float(current.prev_box_bottom); continue
                    if float(row[L]) <= current.box_bottom and float(row[C]) >= current.box_bottom:
                        state = "wait_down"; wait_reason = "touch_bottom"; wait_level = float(current.box_bottom); continue
                    if float(row[C]) < current.box_bottom:
                        while float(row[C]) < current.box_bottom:
                            inc_break_count(current.box_id)
                            prev_bottom = float(current.box_bottom)
                            close_current_box(date)
                            nb = make_box(start_date=date, anchor_value=prev_bottom, trend="down",
                                          prev_top=None, prev_bottom=prev_bottom)
                            nb.break_confirm_date = date
                            boxes.append(nb); current = nb
                            reset_refs(date, row)
                        state = "wait_down"; wait_reason = "touch_bottom"; wait_level = float(current.box_bottom); continue

                if state == "wait_down":
                    update_refs(date, row, freeze_ref=is_ref_frozen(current.box_id))
                    if wait_reason == "prev_bottom_reclaim" and wait_level is not None and float(row[C]) < float(wait_level):
                        inc_break_count(current.box_id)
                        close_current_box(date)
                        nb = make_box(start_date=date, anchor_value=float(wait_level), trend="down",
                                      prev_top=None, prev_bottom=float(wait_level))
                        nb.break_confirm_date = date
                        boxes.append(nb); current = nb
                        state = "wait_down"; wait_reason = "touch_bottom"; wait_level = float(current.box_bottom)
                        reset_refs(date, row); persist_mode = False; continue
                    if float(row[C]) < current.box_bottom:
                        inc_break_count(current.box_id)
                        close_current_box(date)
                        prev_bottom = float(current.box_bottom)
                        nb = make_box(start_date=date, anchor_value=prev_bottom, trend="down",
                                      prev_top=None, prev_bottom=prev_bottom)
                        nb.break_confirm_date = date
                        boxes.append(nb); current = nb
                        state = "wait_down"; wait_reason = "touch_bottom"; wait_level = float(current.box_bottom)
                        reset_refs(date, row); persist_mode = False; continue
                    if (ref_high - ref_low) >= self.box_h:
                        close_current_box(date)
                        nb = make_box(start_date=date, anchor_value=ref_low, trend="reverse_up",
                                      prev_top=float(current.box_top), prev_bottom=None)
                        boxes.append(nb); current = nb
                        state = "wait_up"; wait_reason = "reversal_entry"; wait_level = float(current.box_top)
                        reset_refs(date, row); persist_mode = False; continue

            if boxes and boxes[-1].end_date is None:
                boxes[-1].end_date = df.index[-1]

            for b in boxes:
                bc = break_counts.get(b.box_id, 0)
                setattr(b, "break_count", bc)
                setattr(b, "ref_frozen", bc >= 2)

            daily_map = pd.DataFrame(daily_rows).set_index("date")
            break_stats = (
                pd.DataFrame([{"box_id": bid, "break_count": cnt} for bid, cnt in break_counts.items()])
                .sort_values("box_id").reset_index(drop=True)
            )
            return boxes, daily_map, break_stats