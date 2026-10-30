# VA_detector_variant.py
from __future__ import annotations

import pandas as pd
from dataclasses import dataclass
from typing import Optional, Tuple, Literal

ValueScheme = Literal["classic", "conservative_swap"]


@dataclass
class TurnDetectorConfig:
    date_col: str = "Date"
    open_col: str = "Open"
    high_col: str = "High"
    low_col: str = "Low"
    close_col: str = "Close"

    # NEW:
    # - classic:   resistance=min(Close1, Open2), support=max(Close1, Open2)   (original)
    # - conservative_swap: resistance=max(Close1, Open2), support=min(Close1, Open2)
    #   用更高的壓力線 + 更低的支撐線 → 更不容易被 Close 突破/跌破（更保守觸發）
    value_scheme: ValueScheme = "classic"


class TurnDetector:
    """
    兩根K棒轉折偵測（支撐/壓力）

    classic（原版）:
      - 壓力 resistance：up then down，值 = min(Close1, Open2)
      - 支撐 support：down then up，值 = max(Close1, Open2)

    conservative_swap（你要的新選項）:
      - 壓力 resistance：值 = max(Close1, Open2)
      - 支撐 support：值 = min(Close1, Open2)
    """

    def __init__(self, config: Optional[TurnDetectorConfig] = None) -> None:
        self.cfg = config or TurnDetectorConfig()

    # -----------------------------
    # Public APIs
    # -----------------------------
    def detect_from_df(self, df: pd.DataFrame, *, tf_name: str = "day") -> pd.DataFrame:
        x = self._standardize_df(df, tf_name=tf_name)
        return self._detect_two_candle_turns(x, tf_name=tf_name)

    def detect_from_csv(
        self,
        csv_path: str,
        *,
        tf_name: str = "day",
        encoding: Optional[str] = None,
    ) -> pd.DataFrame:
        df = pd.read_csv(csv_path, encoding=encoding)
        return self.detect_from_df(df, tf_name=tf_name)

    def detect_daily_weekly_from_csvs(
        self,
        daily_csv: str,
        weekly_csv: str,
        *,
        encoding: Optional[str] = None,
    ) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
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
        return pd.to_datetime(values.map(TurnDetector._to_tz_naive_timestamp), errors="coerce")

    def _standardize_df(self, df: pd.DataFrame, *, tf_name: str) -> pd.DataFrame:
        cfg = self.cfg
        need = {cfg.date_col, cfg.open_col, cfg.high_col, cfg.low_col, cfg.close_col}
        miss = need - set(df.columns)
        if miss:
            raise ValueError(f"[{tf_name}] missing columns: {miss}. Got: {list(df.columns)}")

        x = df.copy()
        x[cfg.date_col] = self._normalize_datetime_series(x[cfg.date_col])
        x = x.dropna(subset=[cfg.date_col]).sort_values(cfg.date_col).reset_index(drop=True)

        for col in [cfg.open_col, cfg.high_col, cfg.low_col, cfg.close_col]:
            x[col] = pd.to_numeric(x[col], errors="coerce")
        x = x.dropna(subset=[cfg.open_col, cfg.high_col, cfg.low_col, cfg.close_col]).reset_index(drop=True)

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

        scheme = (self.cfg.value_scheme or "classic").strip().lower()
        if scheme not in ("classic", "conservative_swap"):
            raise ValueError(
                f"Unknown value_scheme={self.cfg.value_scheme!r}. Use 'classic' or 'conservative_swap'."
            )

        for i in range(1, len(x)):
            r1 = x.iloc[i - 1]
            r2 = x.iloc[i]

            o1, c1 = float(r1["Open"]), float(r1["Close"])
            o2, c2 = float(r2["Open"]), float(r2["Close"])

            # Resistance: up then down
            if is_up(o1, c1) and is_down(o2, c2):
                val = (min(c1, o2) if scheme == "classic" else max(c1, o2))
                rows.append({
                    "tf": tf_name,
                    "type": "resistance",
                    "turn_date": self._to_tz_naive_timestamp(r2["Date"]),
                    "value": float(val),

                    # traceability
                    "c1_date": self._to_tz_naive_timestamp(r1["Date"]),
                    "c2_date": self._to_tz_naive_timestamp(r2["Date"]),
                    "c1_open": o1, "c1_close": c1,
                    "c2_open": o2, "c2_close": c2,
                    "value_scheme": scheme,
                })
                continue

            # Support: down then up
            if is_down(o1, c1) and is_up(o2, c2):
                val = (max(c1, o2) if scheme == "classic" else min(c1, o2))
                rows.append({
                    "tf": tf_name,
                    "type": "support",
                    "turn_date": self._to_tz_naive_timestamp(r2["Date"]),
                    "value": float(val),

                    "c1_date": self._to_tz_naive_timestamp(r1["Date"]),
                    "c2_date": self._to_tz_naive_timestamp(r2["Date"]),
                    "c1_open": o1, "c1_close": c1,
                    "c2_open": o2, "c2_close": c2,
                    "value_scheme": scheme,
                })

        out = pd.DataFrame(rows)
        if not out.empty:
            out = out.sort_values(["turn_date", "tf", "type"]).reset_index(drop=True)
        return out


if __name__ == "__main__":
    # Example:
    # td = TurnDetector(TurnDetectorConfig(value_scheme="conservative_swap"))
    td = TurnDetector()
    print("Default scheme:", td.cfg.value_scheme)
