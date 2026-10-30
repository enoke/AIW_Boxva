# box_engine.py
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

    重點修正（你要的）：
    - reverse_down 反轉箱：anchor 用 ref_high/ref_high_date（最高點）
    - reverse_up   反轉箱：anchor 用 ref_low/ref_low_date（最低點）

    persist refs 用在：
    - support_break (wait_up): 保留整段最低點，避免 rollback 忘掉早期低點
    - prev_bottom_reclaim (wait_down): 保留整段最高點，避免 rollback 忘掉早期高點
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
            trend: TrendTag = "up"
        else:
            anchor_value = float(r0[H])
            box_top = anchor_value
            box_bottom = box_top - self.box_h
            trend = "down"

        boxes: List[Box] = []
        current = Box(
            box_id=0,
            trend=trend,
            anchor_date=t0,
            anchor_value=anchor_value,
            box_h=self.box_h,
            box_bottom=box_bottom,
            box_top=box_top,
            ref_low=float(r0[L]),
            ref_high=float(r0[H]),
            start_date=t0,
            end_date=None,
            touch_confirm_date=None,
            break_confirm_date=t0,
            prev_box_top=None,
            prev_box_bottom=None,
            progress_confirm_date=None,
        )
        boxes.append(current)

        ref_low = current.ref_low
        ref_high = current.ref_high
        ref_low_date = t0
        ref_high_date = t0

        touch_confirm_date: Optional[pd.Timestamp] = None
        touch_high: Optional[float] = None
        touch_low: Optional[float] = None
        wait_reason: Optional[WaitReason] = None
        wait_level: Optional[float] = None

        daily_rows: List[Dict] = []

        PersistMode = Literal["support_break", "prev_bottom_reclaim"]
        persist_mode: Optional[PersistMode] = None
        p_ref_low: Optional[float] = None
        p_ref_high: Optional[float] = None
        p_ref_low_date: Optional[pd.Timestamp] = None
        p_ref_high_date: Optional[pd.Timestamp] = None

        def persist_reset(mode: PersistMode, date: pd.Timestamp, row) -> None:
            nonlocal persist_mode, p_ref_low, p_ref_high, p_ref_low_date, p_ref_high_date
            persist_mode = mode
            p_ref_low = float(row[L])
            p_ref_high = float(row[H])
            p_ref_low_date = date
            p_ref_high_date = date

        def persist_update(date: pd.Timestamp, row) -> None:
            nonlocal p_ref_low, p_ref_high, p_ref_low_date, p_ref_high_date
            lo = float(row[L])
            hi = float(row[H])
            if p_ref_low is None or lo < p_ref_low:
                p_ref_low = lo
                p_ref_low_date = date
            if p_ref_high is None or hi > p_ref_high:
                p_ref_high = hi
                p_ref_high_date = date

        def persist_clear() -> None:
            nonlocal persist_mode, p_ref_low, p_ref_high, p_ref_low_date, p_ref_high_date
            persist_mode = None
            p_ref_low = p_ref_high = None
            p_ref_low_date = p_ref_high_date = None

        def persist_restore_into_refs() -> None:
            nonlocal ref_low, ref_high, ref_low_date, ref_high_date
            if p_ref_low is not None and p_ref_low_date is not None:
                ref_low = p_ref_low
                ref_low_date = p_ref_low_date
            if p_ref_high is not None and p_ref_high_date is not None:
                ref_high = p_ref_high
                ref_high_date = p_ref_high_date

        def reset_refs(date: pd.Timestamp, row) -> None:
            nonlocal ref_low, ref_high, ref_low_date, ref_high_date
            ref_low = float(row[L])
            ref_high = float(row[H])
            ref_low_date = date
            ref_high_date = date

        def update_refs(date: pd.Timestamp, row) -> None:
            nonlocal ref_low, ref_high, ref_low_date, ref_high_date
            lo = float(row[L])
            hi = float(row[H])
            if lo < ref_low:
                ref_low = lo
                ref_low_date = date
            if hi > ref_high:
                ref_high = hi
                ref_high_date = date

        def close_current_box(confirm_date: pd.Timestamp) -> None:
            idx = df.index.get_loc(confirm_date)
            end = df.index[idx - 1] if idx > 0 else confirm_date
            if end < boxes[-1].start_date:
                end = boxes[-1].start_date
            boxes[-1].end_date = end

        def make_box(
            *,
            trend: TrendTag,
            anchor_date: pd.Timestamp,
            anchor_value: float,
            touch_date: Optional[pd.Timestamp],
            break_date: pd.Timestamp,
            init_ref_low: float,
            init_ref_high: float,
            prev_box_top: Optional[float],
            prev_box_bottom: Optional[float],
        ) -> Box:
            if trend in ("up", "reverse_up"):
                box_bottom = float(anchor_value)
                box_top = box_bottom + self.box_h
            else:
                box_top = float(anchor_value)
                box_bottom = box_top - self.box_h

            return Box(
                box_id=len(boxes),
                trend=trend,
                anchor_date=anchor_date,
                anchor_value=float(anchor_value),
                box_h=self.box_h,
                box_bottom=box_bottom,
                box_top=box_top,
                ref_low=float(init_ref_low),
                ref_high=float(init_ref_high),
                start_date=break_date,
                end_date=None,
                touch_confirm_date=touch_date,
                break_confirm_date=break_date,
                prev_box_top=prev_box_top,
                prev_box_bottom=prev_box_bottom,
                progress_confirm_date=None,
            )

        def clear_wait():
            nonlocal touch_confirm_date, touch_high, touch_low, wait_reason, wait_level
            touch_confirm_date = None
            touch_high = None
            touch_low = None
            wait_reason = None
            wait_level = None

        def rollback_last_box_into_wait_up(date: pd.Timestamp, row) -> None:
            nonlocal current, state, wait_reason, wait_level, touch_confirm_date, touch_high, touch_low
            if len(boxes) < 2:
                return
            canceled = boxes.pop()
            prev = boxes[-1]
            prev.end_date = None
            current = prev

            state = "wait_up"
            wait_reason = "support_break"
            wait_level = float(canceled.prev_box_top if canceled.prev_box_top is not None else prev.box_top)

            touch_confirm_date = date
            touch_high = float(row[H])
            touch_low = float(row[L])

            if persist_mode != "support_break":
                persist_reset("support_break", date, row)
            persist_restore_into_refs()

        def rollback_last_box_into_wait_down(date: pd.Timestamp, row) -> None:
            nonlocal current, state, wait_reason, wait_level, touch_confirm_date, touch_high, touch_low
            if len(boxes) < 2:
                return
            canceled = boxes.pop()
            prev = boxes[-1]
            prev.end_date = None
            current = prev

            state = "wait_down"
            wait_reason = "prev_bottom_reclaim"
            wait_level = float(canceled.prev_box_bottom if canceled.prev_box_bottom is not None else prev.box_bottom)

            touch_confirm_date = date
            touch_high = float(row[H])
            touch_low = float(row[L])

            if persist_mode != "prev_bottom_reclaim":
                persist_reset("prev_bottom_reclaim", date, row)
            persist_restore_into_refs()

        for i in range(start_i, len(df)):
            date = df.index[i]
            row = df.iloc[i]

            daily_rows.append(
                {
                    "date": date,
                    "state": state,
                    "wait_reason": wait_reason,
                    "wait_level": wait_level,
                    "box_id": current.box_id,
                    "trend": current.trend,
                    "anchor_date": current.anchor_date,
                    "anchor_value": current.anchor_value,
                    "box_bottom": current.box_bottom,
                    "box_top": current.box_top,
                    "progress_confirm_date": current.progress_confirm_date,
                    "ref_low": ref_low,
                    "ref_high": ref_high,
                    "persist_mode": persist_mode,
                    "p_ref_low": p_ref_low,
                    "p_ref_low_date": p_ref_low_date,
                    "p_ref_high": p_ref_high,
                    "p_ref_high_date": p_ref_high_date,
                    "open": float(row[O]),
                    "high": float(row[H]),
                    "low": float(row[L]),
                    "close": float(row[C]),
                }
            )

            # -----------------
            # UP
            # -----------------
            if state == "up":
                update_refs(date, row)

                if current.progress_confirm_date is None and float(row[H]) >= current.box_top:
                    current.progress_confirm_date = date
                    if persist_mode == "support_break":
                        persist_clear()

                if (current.prev_box_top is not None) and (float(row[C]) < float(current.prev_box_top)):
                    if (len(boxes) >= 2) and (current.progress_confirm_date is None):
                        rollback_last_box_into_wait_up(date, row)
                        continue

                    state = "wait_up"
                    wait_reason = "support_break"
                    wait_level = float(current.prev_box_top)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])

                    if persist_mode != "support_break":
                        persist_reset("support_break", date, row)
                    else:
                        persist_update(date, row)
                    persist_restore_into_refs()
                    continue

                if float(row[H]) >= current.box_top:
                    state = "wait_up"
                    wait_reason = "touch_top"
                    wait_level = float(current.box_top)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])
                    reset_refs(date, row)
                    '''
                    if float(row[C]) > current.box_top:
                    # -------------------------------------------------------
                    # NEW: cascade boxes within the SAME candle (same logic)
                    #      keep generating new UP boxes while Close still > box_top
                    # -------------------------------------------------------
                        while float(row[C]) > current.box_top:
                            prev_top = float(current.box_top)

                            close_current_box(date)
                            nb = make_box(
                                trend="up",
                                anchor_date=date,
                                anchor_value=prev_top,          # 用「被突破的箱頂」當新箱底
                                touch_date=touch_confirm_date,
                                break_date=date,
                                init_ref_low=float(row[L]),
                                init_ref_high=float(row[H]),
                                prev_box_top=prev_top,
                                prev_box_bottom=None,
                            )
                            boxes.append(nb)
                            current = nb
                            state = "up"
                            clear_wait()
                            reset_refs(date, row)
                    continue
                    '''
                    if float(row[C]) > current.box_top:
                        close_current_box(date)
                        nb = make_box(
                            trend="up",
                            anchor_date=date,
                            anchor_value=float(current.box_top),
                            touch_date=touch_confirm_date,
                            break_date=date,
                            init_ref_low=float(row[L]),
                            init_ref_high=float(row[H]),
                            prev_box_top=float(current.box_top),
                            prev_box_bottom=None,
                        )
                        boxes.append(nb)
                        current = nb
                        state = "up"
                        clear_wait()
                        reset_refs(date, row)
                    continue
                    
            # -----------------
            # WAIT_UP
            # -----------------
            if state == "wait_up":
                update_refs(date, row)

                if persist_mode == "support_break" and wait_reason == "support_break":
                    persist_update(date, row)
                    persist_restore_into_refs()

                if (
                    (wait_reason == "support_break")
                    and (wait_level is not None)
                    and (float(row[C]) > float(wait_level))
                ):
                    close_current_box(date)

                    a_val = p_ref_low if (persist_mode == "support_break" and p_ref_low is not None) else ref_low
                    a_date = (
                        p_ref_low_date
                        if (persist_mode == "support_break" and p_ref_low_date is not None)
                        else ref_low_date
                    )

                    nb = make_box(
                        trend="up",
                        anchor_date=a_date,
                        anchor_value=a_val,
                        touch_date=touch_confirm_date,
                        break_date=date,
                        init_ref_low=ref_low,
                        init_ref_high=ref_high,
                        prev_box_top=float(current.box_top),
                        prev_box_bottom=None,
                    )
                    boxes.append(nb)
                    current = nb
                    state = "up"
                    clear_wait()
                    reset_refs(date, row)
                    continue

                if float(row[C]) > current.box_top:
                    close_current_box(date)
                    nb = make_box(
                        trend="up",
                        anchor_date=ref_low_date,
                        anchor_value=ref_low,
                        touch_date=touch_confirm_date,
                        break_date=date,
                        init_ref_low=ref_low,
                        init_ref_high=ref_high,
                        prev_box_top=float(current.box_top),
                        prev_box_bottom=None,
                    )
                    boxes.append(nb)
                    current = nb
                    state = "up"
                    clear_wait()
                    reset_refs(date, row)
                    continue

                # ========= FIXED =========
                # reversal to wait_down -> reverse_down uses ref_high/ref_high_date
                if (ref_high - ref_low) >= self.box_h:
                    if persist_mode == "support_break":
                        persist_clear()

                    close_current_box(date)
                    nb = make_box(
                        trend="reverse_down",
                        anchor_date=ref_high_date,
                        anchor_value=float(ref_high),
                        touch_date=touch_confirm_date,
                        break_date=date,
                        init_ref_low=ref_low,
                        init_ref_high=ref_high,
                        prev_box_top=None,
                        prev_box_bottom=float(current.box_bottom),
                    )
                    boxes.append(nb)
                    current = nb
                    state = "wait_down"

                    wait_reason = "reversal_entry"
                    wait_level = float(current.box_bottom)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])
                    reset_refs(date, row)
                    continue

            # -----------------
            # DOWN
            # -----------------
            if state == "down":
                update_refs(date, row)

                if current.progress_confirm_date is None and float(row[L]) <= current.box_bottom:
                    current.progress_confirm_date = date
                    if persist_mode == "prev_bottom_reclaim":
                        persist_clear()

                if (current.prev_box_bottom is not None) and (float(row[C]) > float(current.prev_box_bottom)):
                    if (len(boxes) >= 2) and (current.progress_confirm_date is None):
                        rollback_last_box_into_wait_down(date, row)
                        continue

                    state = "wait_down"
                    wait_reason = "prev_bottom_reclaim"
                    wait_level = float(current.prev_box_bottom)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])

                    if persist_mode != "prev_bottom_reclaim":
                        persist_reset("prev_bottom_reclaim", date, row)
                    else:
                        persist_update(date, row)
                    persist_restore_into_refs()
                    continue

                if float(row[L]) <= current.box_bottom:
                    state = "wait_down"
                    wait_reason = "touch_bottom"
                    wait_level = float(current.box_bottom)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])
                    reset_refs(date, row)

                    if float(row[C]) < current.box_bottom:
                        close_current_box(date)
                        nb = make_box(
                            trend="down",
                            anchor_date=date,
                            anchor_value=float(current.box_bottom),
                            touch_date=touch_confirm_date,
                            break_date=date,
                            init_ref_low=float(row[L]),
                            init_ref_high=float(row[H]),
                            prev_box_top=None,
                            prev_box_bottom=float(current.box_bottom),
                        )
                        boxes.append(nb)
                        current = nb
                        state = "down"
                        clear_wait()
                        reset_refs(date, row)
                    continue

            # -----------------
            # WAIT_DOWN
            # -----------------
            if state == "wait_down":
                update_refs(date, row)

                if persist_mode == "prev_bottom_reclaim" and wait_reason == "prev_bottom_reclaim":
                    persist_update(date, row)
                    persist_restore_into_refs()

                if (
                    (wait_reason == "prev_bottom_reclaim")
                    and (wait_level is not None)
                    and (float(row[C]) < float(wait_level))
                ):
                    close_current_box(date)

                    a_val = p_ref_high if (persist_mode == "prev_bottom_reclaim" and p_ref_high is not None) else ref_high
                    a_date = (
                        p_ref_high_date
                        if (persist_mode == "prev_bottom_reclaim" and p_ref_high_date is not None)
                        else ref_high_date
                    )

                    nb = make_box(
                        trend="down",
                        anchor_date=a_date,
                        anchor_value=a_val,
                        touch_date=touch_confirm_date,
                        break_date=date,
                        init_ref_low=ref_low,
                        init_ref_high=ref_high,
                        prev_box_top=None,
                        prev_box_bottom=float(current.box_bottom),
                    )
                    boxes.append(nb)
                    current = nb
                    state = "down"
                    clear_wait()
                    reset_refs(date, row)
                    continue
                '''
                if float(row[C]) < current.box_bottom:
                # -------------------------------------------------------
                # NEW: cascade boxes within the SAME candle (same logic)
                #      keep generating new DOWN boxes while Close still < box_bottom
                # -------------------------------------------------------
                    while float(row[C]) < current.box_bottom:
                        prev_bottom = float(current.box_bottom)

                        close_current_box(date)
                        nb = make_box(
                            trend="down",
                            anchor_date=date,
                            anchor_value=prev_bottom,       # 用「被跌破的箱底」當新箱頂
                            touch_date=touch_confirm_date,
                            break_date=date,
                            init_ref_low=float(row[L]),
                            init_ref_high=float(row[H]),
                            prev_box_top=None,
                            prev_box_bottom=prev_bottom,
                        )
                        boxes.append(nb)
                        current = nb
                        state = "down"
                        clear_wait()
                        reset_refs(date, row)
                continue
                '''
                if float(row[C]) < current.box_bottom:
                    close_current_box(date)
                    nb = make_box(
                        trend="down",
                        anchor_date=ref_high_date,
                        anchor_value=ref_high,
                        touch_date=touch_confirm_date,
                        break_date=date,
                        init_ref_low=ref_low,
                        init_ref_high=ref_high,
                        prev_box_top=None,
                        prev_box_bottom=float(current.box_bottom),
                    )
                    boxes.append(nb)
                    current = nb
                    state = "down"
                    clear_wait()
                    reset_refs(date, row)
                    continue
                
                # ========= FIXED =========
                # reversal to wait_up -> reverse_up uses ref_low/ref_low_date
                if (ref_high - ref_low) >= self.box_h:
                    if persist_mode == "prev_bottom_reclaim":
                        persist_clear()

                    close_current_box(date)
                    nb = make_box(
                        trend="reverse_up",
                        anchor_date=ref_low_date,
                        anchor_value=float(ref_low),
                        touch_date=touch_confirm_date,
                        break_date=date,
                        init_ref_low=ref_low,
                        init_ref_high=ref_high,
                        prev_box_top=float(current.box_top),
                        prev_box_bottom=None,
                    )
                    boxes.append(nb)
                    current = nb
                    state = "wait_up"

                    wait_reason = "reversal_entry"
                    wait_level = float(current.box_top)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])
                    reset_refs(date, row)
                    continue

        if boxes and boxes[-1].end_date is None:
            boxes[-1].end_date = df.index[-1]

        daily_map = pd.DataFrame(daily_rows).set_index("date")
        return boxes, daily_map
