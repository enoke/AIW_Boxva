# TurnDetector.py
from __future__ import annotations

import pandas as pd
from dataclasses import dataclass
from typing import Optional, Tuple


@dataclass
class TurnDetectorConfig:
    date_col: str = "Date"
    open_col: str = "Open"
    high_col: str = "High"
    low_col: str = "Low"
    close_col: str = "Close"


class TurnDetector:
    """
    兩根K棒轉折偵測（支撐/壓力）

    壓力 resistance：
      - 第1根上漲 (Close1 > Open1)
      - 第2根下跌 (Close2 < Open2)
      - 壓力值 = min(Close1, Open2)

    支撐 support：
      - 第1根下跌 (Close1 < Open1)
      - 第2根上漲 (Close2 > Open2)
      - 支撐值 = max(Close1, Open2)

    轉折日期 turn_date：用第2根K棒日期（你可自行改）
    """

    def __init__(self, config: Optional[TurnDetectorConfig] = None) -> None:
        self.cfg = config or TurnDetectorConfig()

    # -----------------------------
    # Public APIs
    # -----------------------------
    def detect_from_df(self, df: pd.DataFrame, *, tf_name: str = "day") -> pd.DataFrame:
        """
        傳入 OHLC DataFrame，回傳轉折表 turns_df
        """
        x = self._standardize_df(df, tf_name=tf_name)
        return self._detect_two_candle_turns(x, tf_name=tf_name)

    def detect_from_csv(
        self,
        csv_path: str,
        *,
        tf_name: str = "day",
        encoding: Optional[str] = None,
    ) -> pd.DataFrame:
        """
        傳入 CSV 路徑，回傳轉折表 turns_df
        """
        df = pd.read_csv(csv_path, encoding=encoding, parse_dates=[self.cfg.date_col])
        return self.detect_from_df(df, tf_name=tf_name)

    def detect_daily_weekly_from_csvs(
        self,
        daily_csv: str,
        weekly_csv: str,
        *,
        encoding: Optional[str] = None,
    ) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """
        回傳 (daily_turns, weekly_turns, all_turns)
        """
        daily_turns = self.detect_from_csv(daily_csv, tf_name="day", encoding=encoding)
        weekly_turns = self.detect_from_csv(weekly_csv, tf_name="week", encoding=encoding)

        if daily_turns.empty and weekly_turns.empty:
            all_turns = pd.DataFrame()
        else:
            all_turns = pd.concat([daily_turns, weekly_turns], ignore_index=True)
            all_turns = all_turns.sort_values(["turn_date", "tf", "type"]).reset_index(drop=True)

        return daily_turns, weekly_turns, all_turns

    def export_csv(
        self,
        daily_csv: str,
        weekly_csv: str,
        *,
        out_daily: str,
        out_weekly: str,
        out_all: str,
        encoding_in: Optional[str] = None,
        encoding_out: str = "utf-8-sig",
    ) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """
        偵測後直接輸出三份 CSV，並回傳 (daily_turns, weekly_turns, all_turns)
        """
        d_turns, w_turns, all_turns = self.detect_daily_weekly_from_csvs(
            daily_csv, weekly_csv, encoding=encoding_in
        )

        d_turns.to_csv(out_daily, index=False, encoding=encoding_out)
        w_turns.to_csv(out_weekly, index=False, encoding=encoding_out)
        all_turns.to_csv(out_all, index=False, encoding=encoding_out)

        return d_turns, w_turns, all_turns

    # -----------------------------
    # Internal helpers
    # -----------------------------
    def _standardize_df(self, df: pd.DataFrame, *, tf_name: str) -> pd.DataFrame:
        """
        欄位檢查 + 轉 dtype + sort by Date
        """
        cfg = self.cfg
        need = {cfg.date_col, cfg.open_col, cfg.high_col, cfg.low_col, cfg.close_col}
        miss = need - set(df.columns)
        if miss:
            raise ValueError(f"[{tf_name}] missing columns: {miss}. Got: {list(df.columns)}")

        x = df.copy()
        x[cfg.date_col] = pd.to_datetime(x[cfg.date_col], errors="coerce")
        x = x.dropna(subset=[cfg.date_col]).sort_values(cfg.date_col).reset_index(drop=True)

        # cast numeric
        for col in [cfg.open_col, cfg.high_col, cfg.low_col, cfg.close_col]:
            x[col] = pd.to_numeric(x[col], errors="coerce")
        x = x.dropna(subset=[cfg.open_col, cfg.high_col, cfg.low_col, cfg.close_col]).reset_index(drop=True)

        # rename to standard internal names
        x = x.rename(
            columns={
                cfg.date_col: "Date",
                cfg.open_col: "Open",
                cfg.high_col: "High",
                cfg.low_col: "Low",
                cfg.close_col: "Close",
            }
        )
        return x

    def _detect_two_candle_turns(self, x: pd.DataFrame, *, tf_name: str) -> pd.DataFrame:
        rows = []

        def is_up(o, c): return c > o
        def is_down(o, c): return c < o

        for i in range(1, len(x)):
            r1 = x.iloc[i - 1]
            r2 = x.iloc[i]

            o1, c1 = float(r1["Open"]), float(r1["Close"])
            o2, c2 = float(r2["Open"]), float(r2["Close"])

            # Resistance: up then down
            if is_up(o1, c1) and is_down(o2, c2):
                val = min(c1, o2)
                rows.append({
                    "tf": tf_name,
                    "type": "resistance",
                    "turn_date": pd.to_datetime(r2["Date"]),
                    "value": float(val),

                    # traceability
                    "c1_date": pd.to_datetime(r1["Date"]),
                    "c2_date": pd.to_datetime(r2["Date"]),
                    "c1_open": o1, "c1_close": c1,
                    "c2_open": o2, "c2_close": c2,
                })
                continue

            # Support: down then up
            if is_down(o1, c1) and is_up(o2, c2):
                val = max(c1, o2)
                rows.append({
                    "tf": tf_name,
                    "type": "support",
                    "turn_date": pd.to_datetime(r2["Date"]),
                    "value": float(val),

                    "c1_date": pd.to_datetime(r1["Date"]),
                    "c2_date": pd.to_datetime(r2["Date"]),
                    "c1_open": o1, "c1_close": c1,
                    "c2_open": o2, "c2_close": c2,
                })

        out = pd.DataFrame(rows)
        if not out.empty:
            out = out.sort_values(["turn_date", "tf", "type"]).reset_index(drop=True)
        return out


# -----------------------------
# Optional quick test
# -----------------------------
if __name__ == "__main__":
    td = TurnDetector()
    daily_csv = r"DX-Y.NYB - DK.csv"
    weekly_csv = r"DX-Y.NYB_WK.csv"

    d, w, a = td.detect_daily_weekly_from_csvs(daily_csv, weekly_csv)
    print("daily turns:", len(d))
    print("weekly turns:", len(w))
    print("all turns:", len(a))
