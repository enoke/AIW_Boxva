# va_campaign_strategy_v3.py
from __future__ import annotations

import pandas as pd
import numpy as np
from dataclasses import dataclass
from typing import Literal, Optional, Tuple, Dict, List

Direction = Literal["long", "short"]
Mode = Literal["both", "long_only", "short_only"]
TPMode = Literal["none", "pct", "box"]

@dataclass
class TradeRecord:
    trade_id: int
    campaign_id: int
    direction: Direction
    entry_date: pd.Timestamp
    entry_price: float
    exit_date: pd.Timestamp
    exit_price: float
    exit_reason: str
    pnl: float
    pnl_pct: float
    max_drawdown: float
    max_drawdown_pct: float
    hold_days: int


class VACampaignStrategy:
    """
    週線 VA 支撐/壓力啟動「大方向」(campaign)，在 campaign 期間用日線 MA 停損/再進場。
    另外新增 take-profit 模式可選：
      - tp_mode="pct": 固定百分比停利
      - tp_mode="box": 以 Box 箱頂(多)/箱底(空)停利（需提供 boxes_csv）

    Long campaign:
      - Start: 週K (週五收盤) Close > 最新 resistance -> 下一交易日 Open 進多
      - Stopout: 日K Close < MA -> 當日 Close 出場，但 campaign 不結束
      - Re-entry: Stopout 後日K Close 由下往上穿越 MA -> 下一交易日 Open 再進多
      - End: 週K Close < 最新 support -> 若持倉則當日 Close 出場，並結束 campaign

    Short campaign (對稱):
      - Start: 週K Close < 最新 support -> 下一交易日 Open 進空
      - Stopout: 日K Close > MA -> 當日 Close 出場，但 campaign 不結束
      - Re-entry: Stopout 後日K Close 由上往下穿越 MA -> 下一交易日 Open 再進空
      - End: 週K Close > 最新 resistance -> 若持倉則當日 Close 出場，並結束 campaign

    進場: 突破VA壓力 跌破VA支撐
    停利: BOX PCT
    停損: 最近的壓力支撐趨勢停止 短線進出看月線
    """

    def __init__(
        self,
        *,
        ma_days: int = 20,
        mode: Mode = "both",
        tp_mode: TPMode = "none",
        tp_pct: float = 0.03,
        end_campaign_on_tp: bool = True,
    ):
        self.ma_days = int(ma_days)
        self.mode = mode
        self.tp_mode = tp_mode
        self.tp_pct = float(tp_pct)
        self.end_campaign_on_tp = bool(end_campaign_on_tp)

        if self.tp_mode not in ("none", "pct", "box"):
            raise ValueError("tp_mode must be one of: none, pct, box")
        if self.tp_mode == "pct" and not (0 < self.tp_pct < 1):
            raise ValueError("tp_pct 必須在 (0,1) 之間，例如 0.03 表示 3%")

    # ---------------- IO helpers ----------------
    @staticmethod
    def _read_ohlc(csv_path: str) -> pd.DataFrame:
        df = pd.read_csv(csv_path, parse_dates=["Date"]).sort_values("Date").reset_index(drop=True)
        need = ["Open", "High", "Low", "Close"]
        for c in need:
            if c not in df.columns:
                raise ValueError(f"daily_csv 缺少欄位: {c}")
        return df

    @staticmethod
    def _read_va(va_csv: str) -> pd.DataFrame:
        va = pd.read_csv(va_csv, parse_dates=["turn_date"]).sort_values("turn_date").reset_index(drop=True)
        need = {"tf", "type", "turn_date", "value"}
        if not need.issubset(set(va.columns)):
            raise ValueError(f"W_VA.csv 缺少欄位，需包含: {sorted(need)}")
        va = va.loc[va["tf"].astype(str).str.lower() == "week"].copy()
        va["type"] = va["type"].astype(str).str.lower()
        return va

    @staticmethod
    def _read_boxes(boxes_csv: str) -> pd.DataFrame:
        b = pd.read_csv(boxes_csv)
        # common expected fields
        for c in ["start_date", "end_date", "box_top", "box_bottom"]:
            if c not in b.columns:
                raise ValueError(f"boxes_csv 缺少欄位: {c}")
        b["start_date"] = pd.to_datetime(b["start_date"])
        b["end_date"] = pd.to_datetime(b["end_date"], errors="coerce")
        b = b.sort_values("start_date").reset_index(drop=True)
        return b

    # ---------------- feature builders ----------------
    def _add_ma(self, dk: pd.DataFrame) -> pd.DataFrame:
        dk = dk.copy()
        dk["MA"] = dk["Close"].rolling(self.ma_days, min_periods=self.ma_days).mean()

        # previous day values (for cross & VA turn detection)
        dk["prev_Close"] = dk["Close"].shift(1)
        dk["prev_MA"] = dk["MA"].shift(1)
        dk["prev_Open"] = dk["Open"].shift(1)

        # VA_detector-style 2-candle turns (c1 -> previous day, c2 -> today)
        # support turn: c1 red, c2 green
        dk["va_support_turn"] = (dk["prev_Close"] < dk["prev_Open"]) & (dk["Close"] > dk["Open"])
        # resistance turn: c1 green, c2 red
        dk["va_resistance_turn"] = (dk["prev_Close"] > dk["prev_Open"]) & (dk["Close"] < dk["Open"])

        return dk

    @staticmethod
    def _build_support_resistance_daily(dates: pd.Series, va_week: pd.DataFrame) -> pd.DataFrame:
        """
        Produce daily forward-filled support & resistance series based on VA turn points.
        """
        idx = pd.DatetimeIndex(pd.to_datetime(dates))
        out = pd.DataFrame(index=idx)

        sup = va_week.loc[va_week["type"] == "support", ["turn_date", "value"]].copy()
        res = va_week.loc[va_week["type"] == "resistance", ["turn_date", "value"]].copy()

        sup = sup.set_index("turn_date").sort_index()
        res = res.set_index("turn_date").sort_index()

        out["week_support"] = sup["value"].reindex(idx).ffill()
        out["week_resistance"] = res["value"].reindex(idx).ffill()
        return out.reset_index(names="Date")

    @staticmethod
    def _build_weekly_close(dk: pd.DataFrame) -> pd.DataFrame:
        """
        weekly bars aligned to Friday; close is last trading day in that week.
        """
        tmp = dk.set_index("Date")[["Close"]].copy()
        wk = tmp.resample("W-FRI").last().dropna().reset_index()
        wk.rename(columns={"Close": "W_Close"}, inplace=True)
        return wk

    @staticmethod
    def _next_trading_day_index(dates: pd.Series, target_date: pd.Timestamp) -> Optional[int]:
        # dates is sorted
        arr = pd.to_datetime(dates).values
        t = np.datetime64(target_date)
        pos = np.searchsorted(arr, t, side="right")
        if pos >= len(arr):
            return None
        return int(pos)

    @staticmethod
    def _assign_boxes_to_daily(dk: pd.DataFrame, boxes: pd.DataFrame) -> pd.DataFrame:
        """
        Assign each daily row the box_top/box_bottom of the box interval that covers that date.
        If multiple boxes overlap, later start_date wins.
        """
        dk = dk.copy()
        dk["box_top"] = np.nan
        dk["box_bottom"] = np.nan

        if boxes is None or len(boxes) == 0:
            return dk

        max_date = dk["Date"].max()
        # fill NaT end_date as max_date
        boxes = boxes.copy()
        boxes["end_date"] = boxes["end_date"].fillna(max_date)

        # assign interval
        for _, r in boxes.iterrows():
            s = r["start_date"]
            e = r["end_date"]
            if pd.isna(s) or pd.isna(e):
                continue
            m = (dk["Date"] >= s) & (dk["Date"] <= e)
            dk.loc[m, "box_top"] = float(r["box_top"])
            dk.loc[m, "box_bottom"] = float(r["box_bottom"])
        dk["box_top"] = dk["box_top"].ffill()
        dk["box_bottom"] = dk["box_bottom"].ffill()
        return dk

    # ---------------- core backtest ----------------
    def backtest(
        self,
        daily_csv: str,
        va_csv: str,
        *,
        boxes_csv: Optional[str] = None,
    ) -> Tuple[pd.DataFrame, Dict[str, float]]:
        dk = self._read_ohlc(daily_csv)
        dk = self._add_ma(dk)

        va_week = self._read_va(va_csv)
        sr = self._build_support_resistance_daily(dk["Date"], va_week)
        dk = dk.merge(sr, on="Date", how="left")

        # weekly close for start/end rules
        wk = self._build_weekly_close(dk)
        # map weekly close onto daily calendar (Friday rows)
        wk_map = wk.set_index("Date")["W_Close"].to_dict()

        # optional boxes
        boxes = None
        if self.tp_mode == "box":
            if not boxes_csv:
                raise ValueError("tp_mode='box' 時，必須提供 boxes_csv")
            boxes = self._read_boxes(boxes_csv)
            dk = self._assign_boxes_to_daily(dk, boxes)

        # mode flags
        allow_long = self.mode in ("both", "long_only")
        allow_short = self.mode in ("both", "short_only")

        # state
        position: Optional[Direction] = None
        campaign: Optional[Direction] = None
        campaign_id = 0
        trade_id = 0

        entry_idx: Optional[int] = None
        entry_date: Optional[pd.Timestamp] = None
        entry_price: Optional[float] = None
        tp_price: Optional[float] = None  # used by tp_mode="pct"
        tp_level: Optional[float] = None  # box top/bottom target level
        tp_armed: bool = False            # becomes True after touching box level
        tp_arm_idx: Optional[int] = None
        tp_arm_date: Optional[pd.Timestamp] = None

        last_exit_reason: Optional[str] = None  # used to gate re-entry (only after SL_MA)
        pending_entry: Optional[Tuple[Direction, int, int]] = None  # (dir, scheduled_idx, campaign_id)

        records: List[TradeRecord] = []

        dates = dk["Date"].tolist()

        def can_start_long(i: int) -> bool:
            if not allow_long:
                return False
            d = dk.at[i, "Date"]
            if d not in wk_map:
                return False
            wc = wk_map[d]
            r = dk.at[i, "week_resistance"]
            return pd.notna(r) and pd.notna(wc) and float(wc) > float(r)

        def can_end_long(i: int) -> bool:
            d = dk.at[i, "Date"]
            if d not in wk_map:
                return False
            wc = wk_map[d]
            s = dk.at[i, "week_support"]
            return pd.notna(s) and pd.notna(wc) and float(wc) < float(s)

        def can_start_short(i: int) -> bool:
            if not allow_short:
                return False
            d = dk.at[i, "Date"]
            if d not in wk_map:
                return False
            wc = wk_map[d]
            s = dk.at[i, "week_support"]
            return pd.notna(s) and pd.notna(wc) and float(wc) < float(s)

        def can_end_short(i: int) -> bool:
            d = dk.at[i, "Date"]
            if d not in wk_map:
                return False
            wc = wk_map[d]
            r = dk.at[i, "week_resistance"]
            return pd.notna(r) and pd.notna(wc) and float(wc) > float(r)

        def compute_max_drawdown(dir_: Direction, e_idx: int, x_idx: int, e_price: float) -> float:
            closes = dk.loc[e_idx:x_idx, "Close"].astype(float).values
            if len(closes) == 0:
                return 0.0
            if dir_ == "long":
                return float(max(0.0, e_price - float(np.min(closes))))
            else:
                return float(max(0.0, float(np.max(closes)) - e_price))

        n = len(dk)
        for i in range(n):
            d = dk.at[i, "Date"]

            # execute pending entry at scheduled open
            if pending_entry is not None and i == pending_entry[1] and position is None:
                dir_, _, cid = pending_entry
                position = dir_
                campaign = dir_
                campaign_id = cid
                entry_idx = i
                entry_date = d
                entry_price = float(dk.at[i, "Open"])
                # reset TP state on every new entry
                tp_price = None
                tp_level = None
                tp_armed = False
                tp_arm_idx = None
                tp_arm_date = None

                if self.tp_mode == "pct":
                    if dir_ == "long":
                        tp_price = entry_price * (1.0 + self.tp_pct)
                    else:
                        tp_price = entry_price * (1.0 - self.tp_pct)
                elif self.tp_mode == "box":
                    # Box TP：先「碰到箱頂/箱底」才開始等待 VA_turn 出場
                    # 只在「有利方向」才啟用：多單箱頂需高於進場價；空單箱底需低於進場價
                    tp_level = None
                    tp_armed = False
                    tp_arm_idx = None
                    tp_arm_date = None

                    if dir_ == "long":
                        bt = dk.at[i, "box_top"]
                        if pd.notna(bt) and float(bt) > entry_price:
                            tp_level = float(bt)
                    else:
                        bb = dk.at[i, "box_bottom"]
                        if pd.notna(bb) and float(bb) < entry_price:
                            tp_level = float(bb)

                    # NOTE: box 模式下不使用 tp_price 直接出場
                    tp_price = None

                pending_entry = None
                last_exit_reason = None  # we are in a trade now

            # if flat, manage campaign start/end + re-entry scheduling
            if position is None:
                # campaign end without position
                if campaign == "long" and can_end_long(i):
                    campaign = None
                    last_exit_reason = None
                    pending_entry = None
                elif campaign == "short" and can_end_short(i):
                    campaign = None
                    last_exit_reason = None
                    pending_entry = None

                # (1) start a new campaign if none active
                if campaign is None and pending_entry is None:
                    if can_start_long(i):
                        nxt = self._next_trading_day_index(dk["Date"], d)
                        if nxt is not None:
                            campaign_id += 1
                            pending_entry = ("long", nxt, campaign_id)
                            campaign = "long"
                    elif can_start_short(i):
                        nxt = self._next_trading_day_index(dk["Date"], d)
                        if nxt is not None:
                            campaign_id += 1
                            pending_entry = ("short", nxt, campaign_id)
                            campaign = "short"

                # (2) re-entry only after SL_MA
                if campaign == "long" and last_exit_reason == "SL_MA" and pending_entry is None:
                    c = dk.at[i, "Close"]; ma = dk.at[i, "MA"]
                    pc = dk.at[i, "prev_Close"]; pma = dk.at[i, "prev_MA"]
                    if pd.notna(pc) and pd.notna(pma) and pd.notna(c) and pd.notna(ma):
                        if float(pc) <= float(pma) and float(c) > float(ma):
                            nxt = self._next_trading_day_index(dk["Date"], d)
                            if nxt is not None:
                                pending_entry = ("long", nxt, campaign_id)

                if campaign == "short" and last_exit_reason == "SL_MA" and pending_entry is None:
                    c = dk.at[i, "Close"]; ma = dk.at[i, "MA"]
                    pc = dk.at[i, "prev_Close"]; pma = dk.at[i, "prev_MA"]
                    if pd.notna(pc) and pd.notna(pma) and pd.notna(c) and pd.notna(ma):
                        if float(pc) >= float(pma) and float(c) < float(ma):
                            nxt = self._next_trading_day_index(dk["Date"], d)
                            if nxt is not None:
                                pending_entry = ("short", nxt, campaign_id)

                continue  # next day

            # ---- manage exits while in position ----
            assert position is not None and entry_idx is not None and entry_price is not None and entry_date is not None

            exit_reason = None
            exit_price = None

            # campaign end has highest priority on Friday
            if position == "long" and can_end_long(i):
                exit_reason = "CAMPAIGN_END"
                exit_price = float(dk.at[i, "Close"])
            elif position == "short" and can_end_short(i):
                exit_reason = "CAMPAIGN_END"
                exit_price = float(dk.at[i, "Close"])

            # stopout by MA (daily close) -- keep as higher priority than TP

            if exit_reason is None:
                ma = dk.at[i, "MA"]
                c = dk.at[i, "Close"]
                if pd.notna(ma) and pd.notna(c):
                    if position == "long" and float(c) < float(ma):
                        exit_reason = "SL_MA"
                        exit_price = float(c)
                    elif position == "short" and float(c) > float(ma):
                        exit_reason = "SL_MA"
                        exit_price = float(c)


            # take profit
            if exit_reason is None and self.tp_mode != "none":
                hi = float(dk.at[i, "High"])
                lo = float(dk.at[i, "Low"])

                if self.tp_mode == "pct" and tp_price is not None:
                    if position == "long":
                        if hi >= tp_price:
                            exit_reason = "TP_PCT"
                            exit_price = float(tp_price)
                    else:
                        if lo <= tp_price:
                            exit_reason = "TP_PCT"
                            exit_price = float(tp_price)

                elif self.tp_mode == "box" and tp_level is not None:
                    # (1) first arm when touching box top/bottom
                    if not tp_armed:
                        if position == "long":
                            if hi >= tp_level:
                                tp_armed = True
                                tp_arm_idx = i
                                tp_arm_date = d
                        else:
                            if lo <= tp_level:
                                tp_armed = True
                                tp_arm_idx = i
                                tp_arm_date = d

                    # (2) once armed, wait for VA_detector daily turn to exit
                    if tp_armed:
                        if position == "long":
                            if bool(dk.at[i, "va_resistance_turn"]):
                                exit_reason = "TP_BOX_TURN"
                                exit_price = float(dk.at[i, "Close"])
                        else:
                            if bool(dk.at[i, "va_support_turn"]):
                                exit_reason = "TP_BOX_TURN"
                                exit_price = float(dk.at[i, "Close"])

            if exit_reason is None:
                continue  # still holding

            # record trade
            trade_id += 1
            x_date = d
            x_idx = i
            pnl = (exit_price - entry_price) if position == "long" else (entry_price - exit_price)
            pnl_pct = pnl / entry_price if entry_price != 0 else 0.0
            max_dd = compute_max_drawdown(position, entry_idx, x_idx, entry_price)
            max_dd_pct = max_dd / entry_price if entry_price != 0 else 0.0
            hold_days = int((x_date - entry_date).days)

            records.append(
                TradeRecord(
                    trade_id=trade_id,
                    campaign_id=campaign_id,
                    direction=position,
                    entry_date=entry_date,
                    entry_price=float(entry_price),
                    exit_date=x_date,
                    exit_price=float(exit_price),
                    exit_reason=str(exit_reason),
                    pnl=float(pnl),
                    pnl_pct=float(pnl_pct),
                    max_drawdown=float(max_dd),
                    max_drawdown_pct=float(max_dd_pct),
                    hold_days=hold_days,
                )
            )

            # update state
            position = None
            entry_idx = None
            entry_date = None
            entry_price = None
            tp_price = None

            if exit_reason == "SL_MA":
                # campaign continues, allow re-entry
                last_exit_reason = "SL_MA"
            elif exit_reason == "CAMPAIGN_END":
                campaign = None
                last_exit_reason = None
                pending_entry = None
            else:  # TP
                last_exit_reason = None
                if self.end_campaign_on_tp:
                    campaign = None
                    pending_entry = None

        trades_df = pd.DataFrame([r.__dict__ for r in records])

        stats = self._summarize(trades_df)
        return trades_df, stats

    @staticmethod
    def _summarize(trades_df: pd.DataFrame) -> Dict[str, float]:
        out: Dict[str, float] = {}
        if trades_df is None or len(trades_df) == 0:
            return {"trades": 0}

        # compounded equity from pnl_pct
        equity = 1.0
        eq_curve = []
        for r in trades_df["pnl_pct"].astype(float).values:
            equity *= (1.0 + r)
            eq_curve.append(equity)

        eq = np.array(eq_curve, dtype=float)
        peak = np.maximum.accumulate(eq)
        dd = (eq / peak) - 1.0
        max_dd = float(np.min(dd)) if len(dd) else 0.0

        out["trades"] = int(len(trades_df))
        out["win_rate"] = float((trades_df["pnl"] > 0).mean())
        out["total_return"] = float(eq[-1] - 1.0)
        out["max_drawdown_equity"] = float(max_dd)

        pos_sum = trades_df.loc[trades_df["pnl"] > 0, "pnl"].sum()
        neg_sum = -trades_df.loc[trades_df["pnl"] < 0, "pnl"].sum()
        out["profit_factor"] = float(pos_sum / neg_sum) if neg_sum > 0 else float("inf")

        out["avg_hold_days"] = float(trades_df["hold_days"].mean())
        out["median_hold_days"] = float(trades_df["hold_days"].median())
        return out
