import pandas as pd
import numpy as np
from dataclasses import dataclass
from typing import Optional

@dataclass
class WeeklyVABreakoutRecorder:
    max_gap_weeks: Optional[int] = None
    date_col_weekly: str = "Date"
    open_col: str = "Open"
    high_col: str = "High"
    low_col: str = "Low"
    close_col: str = "Close"

    va_type_col: str = "type"
    va_date_col: str = "turn_date"
    va_value_col: str = "value"

    def _load_weekly(self, weekly_csv: str) -> pd.DataFrame:
        wk = pd.read_csv(weekly_csv).copy()
        required = [self.date_col_weekly, self.open_col, self.high_col, self.low_col, self.close_col]
        missing = [c for c in required if c not in wk.columns]
        if missing:
            raise ValueError(f"WK.csv 缺少欄位: {missing}")

        wk[self.date_col_weekly] = pd.to_datetime(wk[self.date_col_weekly])
        wk = wk.sort_values(self.date_col_weekly).reset_index(drop=True)
        wk = wk.rename(columns={
            self.date_col_weekly: "Date",
            self.open_col: "Open",
            self.high_col: "High",
            self.low_col: "Low",
            self.close_col: "Close",
        })
        return wk

    def _load_va(self, va_csv: str) -> pd.DataFrame:
        va = pd.read_csv(va_csv).copy()
        required = [self.va_type_col, self.va_date_col, self.va_value_col]
        missing = [c for c in required if c not in va.columns]
        if missing:
            raise ValueError(f"W_VA.csv 缺少欄位: {missing}")

        va[self.va_date_col] = pd.to_datetime(va[self.va_date_col])
        va = va.sort_values(self.va_date_col).reset_index(drop=True)
        va = va.rename(columns={
            self.va_type_col: "level_type",
            self.va_date_col: "turn_date",
            self.va_value_col: "level_price",
        })
        va["level_type"] = va["level_type"].astype(str).str.strip().str.lower()

        allowed = {"support", "resistance"}
        bad = va.loc[~va["level_type"].isin(allowed), "level_type"].unique().tolist()
        if bad:
            raise ValueError(f"W_VA.csv 的 type 只接受 support/resistance，目前有: {bad}")
        return va

    def build_breakouts(
        self,
        va_csv: str,
        weekly_csv: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        only_broken: bool = False,
    ) -> pd.DataFrame:
        va = self._load_va(va_csv)
        wk = self._load_weekly(weekly_csv)

        if start_date is None:
            start_ts = pd.Timestamp(wk["Date"].min())
        else:
            start_ts = pd.to_datetime(start_date)
        end_ts = pd.to_datetime(end_date) if end_date is not None else None

        rows = []

        for _, r in va.iterrows():
            turn_date = pd.Timestamp(r["turn_date"])
            level_type = str(r["level_type"]).lower()
            level_price = float(r["level_price"])

            future = wk[wk["Date"] > turn_date].copy()

            breakout_week = pd.NaT
            breakout_close = np.nan
            breakout_type = None
            breakout_direction = None
            breakout_idx = None
            turn_idx = None

            if not future.empty:
                if level_type == "resistance":
                    hit = future[future["Close"] > level_price]
                    if not hit.empty:
                        first = hit.iloc[0]
                        breakout_week = first["Date"]
                        breakout_close = float(first["Close"])
                        breakout_type = "close_above_resistance"
                        breakout_direction = "long"
                elif level_type == "support":
                    hit = future[future["Close"] < level_price]
                    if not hit.empty:
                        first = hit.iloc[0]
                        breakout_week = first["Date"]
                        breakout_close = float(first["Close"])
                        breakout_type = "close_below_support"
                        breakout_direction = "short"

                if pd.notna(breakout_week):
                    turn_pos = wk.index[wk["Date"] == turn_date]
                    break_pos = wk.index[wk["Date"] == breakout_week]
                    if len(turn_pos) > 0:
                        turn_idx = int(turn_pos[0])
                    if len(break_pos) > 0:
                        breakout_idx = int(break_pos[0])

            if turn_idx is not None and breakout_idx is not None:
                bars_from_turn_to_breakout = int(breakout_idx - turn_idx)
                gap_weeks = int(breakout_idx - turn_idx)
            elif pd.notna(breakout_week):
                bars_from_turn_to_breakout = int((breakout_week - turn_date).days // 7)
                gap_weeks = bars_from_turn_to_breakout
            else:
                bars_from_turn_to_breakout = np.nan
                gap_weeks = np.nan

            still_valid = pd.isna(breakout_week)
            passes_gap_filter = True
            if self.max_gap_weeks is not None and pd.notna(gap_weeks):
                passes_gap_filter = int(gap_weeks) <= int(self.max_gap_weeks)

            rows.append({
                "turn_date": turn_date,
                "level_type": level_type,
                "level_price": level_price,
                "breakout_week": breakout_week,
                "breakout_close": breakout_close,
                "breakout_type": breakout_type,
                "breakout_direction": breakout_direction,
                "bars_from_turn_to_breakout": bars_from_turn_to_breakout,
                "gap_weeks_from_turn_to_breakout": gap_weeks,
                "still_valid": still_valid,
                "passes_gap_filter": passes_gap_filter,
            })

        out = pd.DataFrame(rows)

        out = out[out["breakout_week"].isna() | (out["breakout_week"] >= start_ts)].copy()

        if end_ts is not None:
            out = out[out["breakout_week"].isna() | (out["breakout_week"] <= end_ts)].copy()

        if only_broken:
            out = out[out["breakout_week"].notna()].copy()

        out = out.sort_values(["breakout_week", "turn_date", "level_type"], na_position="last").reset_index(drop=True)
        return out

    def export_excel(
        self,
        va_csv: str,
        weekly_csv: str,
        out_excel: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        only_broken: bool = False,
    ) -> pd.DataFrame:
        breakouts_df = self.build_breakouts(
            va_csv=va_csv,
            weekly_csv=weekly_csv,
            start_date=start_date,
            end_date=end_date,
            only_broken=only_broken,
        )
        with pd.ExcelWriter(out_excel, engine="openpyxl") as writer:
            breakouts_df.to_excel(writer, sheet_name="Breakouts", index=False)
        return breakouts_df

    def export_csv(
        self,
        va_csv: str,
        weekly_csv: str,
        out_csv: str,
        start_date: Optional[str] = None,
        end_date: Optional[str] = None,
        only_broken: bool = False,
    ) -> pd.DataFrame:
        breakouts_df = self.build_breakouts(
            va_csv=va_csv,
            weekly_csv=weekly_csv,
            start_date=start_date,
            end_date=end_date,
            only_broken=only_broken,
        )
        breakouts_df.to_csv(out_csv, index=False, encoding="utf-8-sig")
        return breakouts_df
