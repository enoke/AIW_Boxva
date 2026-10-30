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
    box_size_mode: str = "fixed"
    box_h_pct: Optional[float] = None

    touch_confirm_date: Optional[pd.Timestamp] = None
    break_confirm_date: Optional[pd.Timestamp] = None

    prev_box_top: Optional[float] = None
    prev_box_bottom: Optional[float] = None

    # ?啁拳擐活??璅??up 蝞梢?甈?High >= box_top嚗own 蝞梢?甈?Low <= box_bottom
    progress_confirm_date: Optional[pd.Timestamp] = None

    events: List[Dict] = field(default_factory=list)

    def direction(self) -> Literal["up", "down"]:
        return "up" if self.trend in ("up", "reverse_up") else "down"


class BoxEngine:
    """
    蝛扔??+ ?日????????+ persist refs 銝??雿?/?擃?

    ??靽格迤嚗?閬???嚗?
    - ???遏璉孛???嗥蝒??嚗?
        憭嚗?銝?拳摮? bottom 敹??具◤蝒??box_top???箸?嚗??舐?嗅予 High
        蝛粹嚗?銝?拳摮? top 敹??具◤蝒??box_bottom???箸?嚗??舐?嗅予 Low
    - ?舀???遏璉??蝒憭蝞梧?cascade嚗?
    """

    def __init__(
        self,
        *,
        anchor_date: str,
        box_h: float | str,
        initial_state: Literal["up", "down"] = "up",
        box_size_mode: Literal["fixed", "percent"] = "fixed",
    ) -> None:
        self.anchor_date = pd.Timestamp(anchor_date)
        self.box_size_mode, self.box_h = self._normalize_box_h_config(box_h, box_size_mode)
        self.box_h_pct = self.box_h if self.box_size_mode == "percent" else None
        self.initial_state = initial_state
        self._percent_floor_enabled = False
        self._percent_floor_basis_by_date: Optional[pd.Series] = None

    @staticmethod
    def _normalize_box_h_config(
        box_h: float | str,
        box_size_mode: str = "fixed",
    ) -> tuple[str, float]:
        raw = str(box_h).strip()
        mode = str(box_size_mode or "fixed").strip().lower()
        has_percent_sign = False

        if raw.endswith("%"):
            mode = "percent"
            has_percent_sign = True
            raw = raw[:-1].strip()
        elif raw.lower().startswith(("pct:", "percent:", "percentage:")):
            mode = "percent"
            raw = raw.split(":", 1)[1].strip()

        if mode in ("pct", "%", "percentage"):
            mode = "percent"
        elif mode in ("abs", "absolute", "point", "points"):
            mode = "fixed"

        if mode not in ("fixed", "percent"):
            raise ValueError("box_size_mode must be 'fixed' or 'percent'.")

        value = float(raw)
        if value <= 0:
            raise ValueError("box_h must be greater than 0.")

        if mode == "percent" and has_percent_sign:
            value = value / 100.0
        elif mode == "percent" and value > 1:
            value = value / 100.0

        return mode, value

    def _prepare_percent_floor_context(
        self,
        df: pd.DataFrame,
        *,
        open_col: str,
        high_col: str,
        low_col: str,
        close_col: str,
    ) -> None:
        self._percent_floor_enabled = False
        self._percent_floor_basis_by_date = None
        if self.box_size_mode != "percent":
            return

        ohlc = df[[open_col, high_col, low_col, close_col]].apply(pd.to_numeric, errors="coerce")
        if not bool((ohlc <= 0).any().any()):
            return

        abs_close = pd.to_numeric(df[close_col], errors="coerce").abs()
        nonzero_abs_close = abs_close.where(abs_close > 0)
        rolling = nonzero_abs_close.rolling(60, min_periods=5).median()
        expanding = nonzero_abs_close.expanding(min_periods=1).median()
        global_basis = nonzero_abs_close.dropna().median()
        if pd.isna(global_basis) or float(global_basis) <= 0:
            global_basis = 1.0

        basis = rolling.combine_first(expanding).fillna(float(global_basis))
        basis = basis.where(basis > 0, 1.0).clip(lower=1.0)
        basis.index = df.index
        self._percent_floor_enabled = True
        self._percent_floor_basis_by_date = basis.astype(float)

    def _percent_floor_basis_for_date(self, asof_date: Optional[pd.Timestamp]) -> float:
        basis = self._percent_floor_basis_by_date
        if basis is None or basis.empty:
            return 1.0
        if asof_date is None or pd.isna(asof_date):
            val = basis.iloc[-1]
        else:
            ts = pd.Timestamp(asof_date)
            pos = basis.index.searchsorted(ts, side="right") - 1
            if pos < 0:
                pos = 0
            val = basis.iloc[int(pos)]
        if pd.isna(val) or float(val) <= 0:
            return 1.0
        return float(val)

    def _box_h_for_anchor(self, anchor_value: float, asof_date: Optional[pd.Timestamp] = None) -> float:
        if self.box_size_mode == "fixed":
            return float(self.box_h)
        basis = abs(float(anchor_value))
        if self._percent_floor_enabled:
            basis = max(basis, self._percent_floor_basis_for_date(asof_date))
        h = basis * float(self.box_h_pct)
        if h <= 0:
            raise ValueError("percent box height produced a non-positive value.")
        return h

    @staticmethod
    def _normalize_ohlc(df: pd.DataFrame) -> Tuple[pd.DataFrame, str, str, str, str]:
        df = df.copy()
        df.index = BoxEngine._normalize_datetime_index(df.index)
        df = df.sort_index()
        cols = {c.lower(): c for c in df.columns}
        for need in ["open", "high", "low", "close"]:
            if need not in cols:
                raise ValueError(f"df must contain {need} column (case-insensitive).")
        return df, cols["open"], cols["high"], cols["low"], cols["close"]

    @staticmethod
    def _to_tz_naive_timestamp(value) -> pd.Timestamp:
        ts = pd.to_datetime(value, errors="coerce")
        if pd.isna(ts):
            return pd.NaT
        if getattr(ts, "tzinfo", None) is not None:
            return ts.tz_localize(None)
        return ts

    @staticmethod
    def _normalize_datetime_series(values: pd.Series) -> pd.Series:
        return pd.to_datetime(values.map(BoxEngine._to_tz_naive_timestamp), errors="coerce")

    @staticmethod
    def _normalize_datetime_index(index) -> pd.DatetimeIndex:
        values = pd.Series(index, dtype="object").map(BoxEngine._to_tz_naive_timestamp)
        return pd.DatetimeIndex(values)

    @staticmethod
    def _find_anchor_index(df: pd.DataFrame, anchor_date: pd.Timestamp) -> int:
        idx = df.index
        if anchor_date in idx:
            return idx.get_loc(anchor_date)
        pos = idx.searchsorted(anchor_date)
        if pos >= len(idx):
            raise ValueError("anchor_date after last date in data.")
        return int(pos)

    @staticmethod
    def _collapse_duplicate_dates(df: pd.DataFrame) -> pd.DataFrame:
        x = df.copy()
        x["Date"] = BoxEngine._normalize_datetime_series(x["Date"])
        x = x.dropna(subset=["Date"]).reset_index(drop=True)
        x["Date"] = x["Date"].dt.normalize()

        for col in ["Open", "High", "Low", "Close"]:
            x[col] = pd.to_numeric(x[col], errors="coerce")
        x = x.dropna(subset=["Open", "High", "Low", "Close"])

        if not x["Date"].duplicated(keep=False).any():
            return x.sort_values("Date").reset_index(drop=True)

        x["_row_order"] = range(len(x))
        # Same-day duplicates can appear when a weekly file accidentally keeps
        # both the aggregated week bar and the last daily bar. Collapse them
        # back into one OHLC row before the engine builds box states.
        return (
            x.sort_values(["Date", "_row_order"])
            .groupby("Date", as_index=False)
            .agg(
                Open=("Open", "first"),
                High=("High", "max"),
                Low=("Low", "min"),
                Close=("Close", "last"),
            )
            .reset_index(drop=True)
        )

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

        df = self._collapse_duplicate_dates(df[["Date", "Open", "High", "Low", "Close"]])
        df = df.sort_values("Date").set_index("Date")
        return self.build(df)

    def build(self, df: pd.DataFrame):
        df, O, H, L, C = self._normalize_ohlc(df)
        self._prepare_percent_floor_context(df, open_col=O, high_col=H, low_col=L, close_col=C)
        start_i = self._find_anchor_index(df, self.anchor_date)

        t0 = df.index[start_i]
        r0 = df.iloc[start_i]

        state: State = "up" if self.initial_state == "up" else "down"
        if state == "up":
            anchor_value = float(r0[L])
            box_h = self._box_h_for_anchor(anchor_value, t0)
            box_bottom = anchor_value
            box_top = anchor_value + box_h
            trend: TrendTag = "reverse_up"
        else:
            anchor_value = float(r0[H])
            box_h = self._box_h_for_anchor(anchor_value, t0)
            box_top = anchor_value
            box_bottom = box_top - box_h
            trend = "reverse_down"

        boxes: List[Box] = []
        current = Box(
            box_id=0,
            trend=trend,
            anchor_date=t0,
            anchor_value=anchor_value,
            box_h=box_h,
            box_bottom=box_bottom,
            box_top=box_top,
            ref_low=float(r0[L]),
            ref_high=float(r0[H]),
            start_date=t0,
            end_date=None,
            box_size_mode=self.box_size_mode,
            box_h_pct=self.box_h_pct,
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

        # =========================
        # persist refs context
        # =========================
        PersistMode = Literal["support_break", "prev_bottom_reclaim"]
        persist_mode: Optional[PersistMode] = None
        p_ref_low: Optional[float] = None
        p_ref_high: Optional[float] = None
        p_ref_low_date: Optional[pd.Timestamp] = None
        p_ref_high_date: Optional[pd.Timestamp] = None

        def persist_reset_with_values(
            mode: PersistMode,
            low: float,
            low_date: pd.Timestamp,
            high: float,
            high_date: pd.Timestamp,
        ) -> None:
            nonlocal persist_mode, p_ref_low, p_ref_high, p_ref_low_date, p_ref_high_date
            persist_mode = mode
            p_ref_low = float(low)
            p_ref_high = float(high)
            p_ref_low_date = low_date
            p_ref_high_date = high_date

        def persist_reset(mode: PersistMode, date: pd.Timestamp, row) -> None:
            persist_reset_with_values(
                mode,
                float(row[L]),
                date,
                float(row[H]),
                date,
            )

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
            box_h = self._box_h_for_anchor(anchor_value, anchor_date)
            if trend in ("up", "reverse_up"):
                box_bottom = float(anchor_value)
                box_top = box_bottom + box_h
            else:
                box_top = float(anchor_value)
                box_bottom = box_top - box_h

            return Box(
                box_id=len(boxes),
                trend=trend,
                anchor_date=anchor_date,
                anchor_value=float(anchor_value),
                box_h=box_h,
                box_bottom=box_bottom,
                box_top=box_top,
                ref_low=float(init_ref_low),
                ref_high=float(init_ref_high),
                start_date=break_date,
                end_date=None,
                box_size_mode=self.box_size_mode,
                box_h_pct=self.box_h_pct,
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

        def reverse_down_ready() -> bool:
            return (ref_low_date > ref_high_date) and (
                (ref_high - ref_low) >= self._box_h_for_anchor(ref_high, ref_high_date)
            )

        def reverse_up_ready() -> bool:
            return (ref_high_date > ref_low_date) and (
                (ref_high - ref_low) >= self._box_h_for_anchor(ref_low, ref_low_date)
            )

        # --- rollback helpers (?日?啁拳雿?敹?persist refs) ---
        def restore_previous_up_context_after_failed_up(date: pd.Timestamp, row) -> bool:
            nonlocal current, state, wait_reason, wait_level, touch_confirm_date, touch_high, touch_low
            if len(boxes) < 2:
                return False

            failed = boxes[-1]
            prev = boxes[-2]
            if failed is not current or prev.direction() != "up":
                return False

            failed_high = float(ref_high)
            failed_high_date = ref_high_date
            reclaim_low = float(row[L])

            close_current_box(date)
            restored = Box(
                box_id=len(boxes),
                trend=prev.trend,
                anchor_date=prev.anchor_date,
                anchor_value=prev.anchor_value,
                box_h=prev.box_h,
                box_bottom=prev.box_bottom,
                box_top=prev.box_top,
                ref_low=ref_low,
                ref_high=ref_high,
                start_date=date,
                end_date=None,
                box_size_mode=prev.box_size_mode,
                box_h_pct=prev.box_h_pct,
                touch_confirm_date=date,
                break_confirm_date=date,
                prev_box_top=prev.prev_box_top,
                prev_box_bottom=prev.prev_box_bottom,
                progress_confirm_date=None,
            )
            boxes.append(restored)
            current = restored

            state = "wait_up"
            wait_reason = "support_break"
            wait_level = float(failed.prev_box_top if failed.prev_box_top is not None else prev.box_top)

            touch_confirm_date = date
            touch_high = float(row[H])
            touch_low = float(row[L])

            persist_reset_with_values(
                "support_break",
                reclaim_low,
                date,
                failed_high,
                failed_high_date,
            )
            persist_restore_into_refs()
            if daily_rows and daily_rows[-1].get("date") == date:
                daily_rows[-1].update(
                    {
                        "state": state,
                        "wait_reason": wait_reason,
                        "wait_level": wait_level,
                        "box_id": current.box_id,
                        "trend": current.trend,
                        "anchor_date": current.anchor_date,
                        "anchor_value": current.anchor_value,
                        "box_h": current.box_h,
                        "box_size_mode": current.box_size_mode,
                        "box_h_pct": current.box_h_pct,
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
                    }
                )
            return True

        def restore_previous_down_context_after_failed_down(date: pd.Timestamp, row) -> bool:
            nonlocal current, state, wait_reason, wait_level, touch_confirm_date, touch_high, touch_low
            if len(boxes) < 2:
                return False

            failed = boxes[-1]
            prev = boxes[-2]
            if failed is not current or prev.direction() != "down":
                return False

            failed_low = float(ref_low)
            failed_low_date = ref_low_date
            reclaim_high = float(row[H])

            close_current_box(date)
            restored = Box(
                box_id=len(boxes),
                trend=prev.trend,
                anchor_date=prev.anchor_date,
                anchor_value=prev.anchor_value,
                box_h=prev.box_h,
                box_bottom=prev.box_bottom,
                box_top=prev.box_top,
                ref_low=ref_low,
                ref_high=ref_high,
                start_date=date,
                end_date=None,
                box_size_mode=prev.box_size_mode,
                box_h_pct=prev.box_h_pct,
                touch_confirm_date=date,
                break_confirm_date=date,
                prev_box_top=prev.prev_box_top,
                prev_box_bottom=prev.prev_box_bottom,
                progress_confirm_date=None,
            )
            boxes.append(restored)
            current = restored

            state = "wait_down"
            wait_reason = "prev_bottom_reclaim"
            wait_level = float(failed.prev_box_bottom if failed.prev_box_bottom is not None else prev.box_bottom)

            touch_confirm_date = date
            touch_high = float(row[H])
            touch_low = float(row[L])

            persist_reset_with_values(
                "prev_bottom_reclaim",
                failed_low,
                failed_low_date,
                reclaim_high,
                date,
            )
            persist_restore_into_refs()
            if daily_rows and daily_rows[-1].get("date") == date:
                daily_rows[-1].update(
                    {
                        "state": state,
                        "wait_reason": wait_reason,
                        "wait_level": wait_level,
                        "box_id": current.box_id,
                        "trend": current.trend,
                        "anchor_date": current.anchor_date,
                        "anchor_value": current.anchor_value,
                        "box_h": current.box_h,
                        "box_size_mode": current.box_size_mode,
                        "box_h_pct": current.box_h_pct,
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
                    }
                )
            return True

        def start_reverse_down(date: pd.Timestamp, row) -> None:
            nonlocal current, state, wait_reason, wait_level, touch_confirm_date, touch_high, touch_low

            if persist_mode == "support_break":
                persist_clear()

            prev_bottom = float(current.box_bottom)
            touch_date = touch_confirm_date if touch_confirm_date is not None else ref_high_date
            close_current_box(date)
            nb = make_box(
                trend="reverse_down",
                anchor_date=ref_high_date,
                anchor_value=float(ref_high),
                touch_date=touch_date,
                break_date=date,
                init_ref_low=ref_low,
                init_ref_high=ref_high,
                prev_box_top=None,
                prev_box_bottom=prev_bottom,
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

        def start_reverse_up(date: pd.Timestamp, row) -> None:
            nonlocal current, state, wait_reason, wait_level, touch_confirm_date, touch_high, touch_low

            if persist_mode == "prev_bottom_reclaim":
                persist_clear()

            prev_top = float(current.box_top)
            touch_date = touch_confirm_date if touch_confirm_date is not None else ref_low_date
            close_current_box(date)
            nb = make_box(
                trend="reverse_up",
                anchor_date=ref_low_date,
                anchor_value=float(ref_low),
                touch_date=touch_date,
                break_date=date,
                init_ref_low=ref_low,
                init_ref_high=ref_high,
                prev_box_top=prev_top,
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

        # --- main loop ---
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
                    "box_h": current.box_h,
                    "box_size_mode": current.box_size_mode,
                    "box_h_pct": current.box_h_pct,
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

                # ?啁拳銝?血?閫賊? => 閬蝒??嚗???support_break persist
                if current.progress_confirm_date is None and float(row[H]) >= current.box_top:
                    current.progress_confirm_date = date
                    if persist_mode == "support_break":
                        persist_clear()

                if reverse_down_ready():
                    start_reverse_down(date, row)
                    continue

                # support break: Close < prev_box_top
                if (current.prev_box_top is not None) and (float(row[C]) < float(current.prev_box_top)):
                    # ?芾??啁拳撠?孛??=> ?舀??
                    if (len(boxes) >= 2) and (current.progress_confirm_date is None):
                        if restore_previous_up_context_after_failed_up(date, row):
                            continue
                    # 銝?瘀?甇?虜??wait_up/support_break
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

                # touch_top -> wait_up
                if float(row[H]) >= current.box_top:
                    state = "wait_up"
                    wait_reason = "touch_top"
                    wait_level = float(current.box_top)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])
                    reset_refs(date, row)

                    # same-candle breakout (cascade):
                    # If Close is above the touched box_top, keep creating new UP boxes.
                    # IMPORTANT: each next box uses the BROKEN box_top as its new bottom (not today's High).
                    if float(row[C]) > current.box_top:
                        while float(row[C]) > current.box_top:
                            prev_top = float(current.box_top)
                            close_current_box(date)
                            nb = make_box(
                                trend="up",
                                anchor_date=date,
                                anchor_value=prev_top,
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
                    continue

            # -----------------
            # WAIT_UP
            # -----------------
            if state == "wait_up":
                update_refs(date, row)

                if persist_mode == "support_break" and wait_reason == "support_break":
                    persist_update(date, row)
                    persist_restore_into_refs()

                if reverse_down_ready():
                    start_reverse_down(date, row)
                    continue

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

                # breakout confirm -> new up box (銝?祈楝敺?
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

            # -----------------
            # DOWN
            # -----------------
            if state == "down":
                update_refs(date, row)

                # ?啁拳銝?血?閫詨? => 閬頝??嚗???prev_bottom_reclaim persist
                if current.progress_confirm_date is None and float(row[L]) <= current.box_bottom:
                    current.progress_confirm_date = date
                    if persist_mode == "prev_bottom_reclaim":
                        persist_clear()

                if reverse_up_ready():
                    start_reverse_up(date, row)
                    continue

                # prev_bottom_reclaim: Close > prev_box_bottom
                if (current.prev_box_bottom is not None) and (float(row[C]) > float(current.prev_box_bottom)):
                    if (len(boxes) >= 2) and (current.progress_confirm_date is None):
                        if restore_previous_down_context_after_failed_down(date, row):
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

                # touch_bottom -> wait_down
                if float(row[L]) <= current.box_bottom:
                    state = "wait_down"
                    wait_reason = "touch_bottom"
                    wait_level = float(current.box_bottom)
                    touch_confirm_date = date
                    touch_high = float(row[H])
                    touch_low = float(row[L])
                    reset_refs(date, row)

                    # same-candle breakdown (cascade):
                    # If Close is below the touched box_bottom, keep creating new DOWN boxes.
                    # IMPORTANT: each next box uses the BROKEN box_bottom as its new top (not today's Low).
                    if float(row[C]) < current.box_bottom:
                        while float(row[C]) < current.box_bottom:
                            prev_bottom = float(current.box_bottom)
                            close_current_box(date)
                            nb = make_box(
                                trend="down",
                                anchor_date=date,
                                anchor_value=prev_bottom,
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
                    continue

            # -----------------
            # WAIT_DOWN
            # -----------------
            if state == "wait_down":
                update_refs(date, row)

                if persist_mode == "prev_bottom_reclaim" and wait_reason == "prev_bottom_reclaim":
                    persist_update(date, row)
                    persist_restore_into_refs()

                if reverse_up_ready():
                    start_reverse_up(date, row)
                    continue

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

                # breakdown confirm -> new down box (銝?祈楝敺?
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

        if boxes and boxes[-1].end_date is None:
            boxes[-1].end_date = df.index[-1]

        daily_map = pd.DataFrame(daily_rows).set_index("date")
        return boxes, daily_map
