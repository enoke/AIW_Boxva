# VA_strategy.py
from __future__ import annotations

import pandas as pd
import numpy as np
from dataclasses import dataclass
from pathlib import Path
from typing import Optional, Tuple, Literal, Dict, Any

# Expect VA_detector.py to be alongside this file (or available in PYTHONPATH)
try:
    from Box.VA_detector import TurnDetector
except Exception:  # fallback for standalone usage
    from VA_detector import TurnDetector

SignalTF = Literal["week", "month"]
RetestTF = Literal["day", "week"]
StopTF = Literal["day", "week"]
ExitMode = Literal["tp_pct", "ma", "box"]


@dataclass
class VABacktestConfig:
    symbol: Optional[str] = None
    tp_pct: float = 0.03
    retest_tol: float = 0.0
    show_summary: bool = False
    direct_entry_no_retest: bool = True

    # NEW: if True, allow each support/resistance level (L) to generate its own trade even if they share the same breakout week.
    # If False (default), keep only the most recent level per (breakout_week, direction) to mimic the legacy \"latest level only\" behavior.
    multi_level_breakouts: bool = False
    # NEW: if True, generate signals from levels_df (invalidation table) so EACH support/resistance level
    # gets its own breakout_week (= invalid_week) and can produce its own trade ("run each still-valid level").
    # This matches the behavior: track older effective resistances (e.g., 61.5, 65.07) in parallel.
    use_levels_df_for_signals: bool = False


    # NEW: allow \"pre-retest\" (retest observed in breakout-previous N periods) to qualify entry
    allow_prev_retest_entry: bool = True
    # NEW: lookback N (in signal periods) for pre-retest windows
    prev_retest_lookback_weeks: int = 2

    # NEW: breakout 後往後看幾個「signal 週期」去找 retest（1 = 只看下一週/下一月）
    post_retest_lookahead_periods: int = 1
    signal_tf: SignalTF = "week"
    retest_tf: RetestTF = "day"
    sl_tf: StopTF = "day"  # stop-loss timeframe: "day" or "week"
    monthly_csv: Optional[str] = None

    exit_mode: ExitMode = "tp_pct"
    exit_ma_days: int = 20

    max_gap_weeks: Optional[int] = None
    export_excel_path: Optional[str] = None

    # box-based take-profit (use box_top for long / box_bottom for short)
    boxes_csv: Optional[str] = None
    # long only: up/reverse_up ; short only: down/reverse_down
    enforce_box_state_match: bool = True

    encoding: Optional[str] = None
     # NEW: VA 輸出
    export_va_turns_csv: Optional[str] = None   # turns (support/resistance turning points)
    export_va_levels_csv: Optional[str] = None  # levels_df (invalidation table)
    export_csv_encoding: str = "utf-8-sig"


class VA_strategy:
    """
    這個 class 把你原本的 backtest_candle_turn_strategy_v6 外移成獨立檔案，
    並且「轉折 turns」改為直接使用 VA_detector.py 的 TurnDetector 產生。

    使用方式：
        from VA_strategy import VA_strategy, VABacktestConfig
        cfg = VABacktestConfig(tp_pct=0.03, signal_tf="week", retest_tf="day", exit_mode="tp_pct")
        bt = VA_strategy(cfg)
        trades_df, levels_df = bt.run(weekly_csv="xxx_WK.csv", daily_csv="xxx_DK.csv")
    """

    def __init__(self, cfg: Optional[VABacktestConfig] = None, *, detector: Optional[TurnDetector] = None) -> None:
        self.cfg = cfg or VABacktestConfig()
        self.detector = detector or TurnDetector()

    # -----------------------------
    # Public API
    # -----------------------------
    def run(self, *, weekly_csv: str, daily_csv: str, turns_df: Optional[pd.DataFrame] = None, levels_df_in: Optional[pd.DataFrame] = None) -> Tuple[pd.DataFrame, pd.DataFrame]:
        """
        回傳：(trades_df, levels_df)
        """
        cfg = self.cfg

        dk = self._load_daily(daily_csv, exit_ma_days=cfg.exit_ma_days, encoding=cfg.encoding)
        sig = self._load_signal(weekly_csv, daily_df=dk, signal_tf=cfg.signal_tf, monthly_csv=cfg.monthly_csv, encoding=cfg.encoding)
        wk_from_d = self._resample_week_from_daily(dk)
        # -------------------------------------------------
        # VA turns/levels can be injected from outside (BOX-like usage)
        # - turns_df: either TurnDetector raw output (tf,type,turn_date,value,...) or strategy turns (date,type,price)
        # - levels_df_in: if provided, strategy will not rebuild invalidation table
        # -------------------------------------------------
        if turns_df is not None:
            turns = self._normalize_external_turns(turns_df, tf_name=cfg.signal_tf)
        else:
            turns = self._detect_turns_from_signal(sig, tf_name=cfg.signal_tf)

        if levels_df_in is not None:
            levels_df = levels_df_in.copy()
        else:
            levels_df = self._build_levels_table(sig, turns)

        # NEW: export VA to CSV
        if cfg.export_va_turns_csv:
            _t = turns.copy()
            if 'date' in _t.columns:
                _t['date'] = pd.to_datetime(_t['date'], errors='coerce')
            _t.to_csv(cfg.export_va_turns_csv, index=False, encoding=cfg.export_csv_encoding)

        if cfg.export_va_levels_csv:
            _lv = levels_df.copy()
            for c in ['turn_week_date', 'invalid_week']:
                if c in _lv.columns:
                    _lv[c] = pd.to_datetime(_lv[c], errors='coerce')
            _lv.to_csv(cfg.export_va_levels_csv, index=False, encoding=cfg.export_csv_encoding)

        boxes_df = None
        if (self.cfg.exit_mode or '').strip().lower() == 'box':
            if not self.cfg.boxes_csv:
                raise ValueError("exit_mode='box' 需要提供 cfg.boxes_csv (Box output CSV 路徑)")
            boxes_df = self._load_boxes(self.cfg.boxes_csv, encoding=self.cfg.encoding)

        sym = self._infer_symbol(cfg.symbol, weekly_csv, daily_csv)

        trades_df = self._backtest_core(
            sym=sym,
            dk=dk,
            sig=sig,
            wk_from_d=wk_from_d,
            turns=turns,
            levels_df=levels_df,
            boxes_df=boxes_df,
        )

        # export
        if cfg.export_excel_path:
            self._export_excel(cfg.export_excel_path, trades_df=trades_df, levels_df=levels_df)

        return trades_df, levels_df

    # -----------------------------
    # Loading / preprocessing
    # -----------------------------
    def _load_daily(self, daily_csv: str, *, exit_ma_days: int, encoding: Optional[str]) -> pd.DataFrame:
        dk = pd.read_csv(daily_csv, encoding=encoding, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
        dk[f'EXIT_SMA{exit_ma_days}']      = dk['Close'].rolling(exit_ma_days, min_periods=exit_ma_days).mean()
        dk['prev_Close']                   = dk['Close'].shift(1)
        dk[f'prev_EXIT_SMA{exit_ma_days}'] = dk[f'EXIT_SMA{exit_ma_days}'].shift(1)
        return dk

    def _load_signal(
        self,
        weekly_csv: str,
        *,
        daily_df: pd.DataFrame,
        signal_tf: SignalTF,
        monthly_csv: Optional[str],
        encoding: Optional[str],
    ) -> pd.DataFrame:
        stf = (signal_tf or "week").lower().strip()
        if stf not in ("week", "month"):
            raise ValueError("signal_tf 必須為 'week' 或 'month'")

        if stf == "week":
            sig = pd.read_csv(weekly_csv, encoding=encoding, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
            return sig

        # month
        if monthly_csv:
            sig = pd.read_csv(monthly_csv, encoding=encoding, parse_dates=['Date']).sort_values('Date').reset_index(drop=True)
            return sig

        _d = daily_df.set_index('Date')
        sig = _d.resample('M', label='right', closed='right').agg({
            'Open':'first','High':'max','Low':'min','Close':'last','Volume':'sum'
        }).dropna(subset=['Open','High','Low','Close']).reset_index()
        return sig


    def _load_boxes(self, boxes_csv: str, *, encoding: Optional[str]) -> pd.DataFrame:
        """
        讀取 BoxEngine 輸出的箱體 CSV（通常是 weekly boxes），並把日期欄位轉成 Timestamp。

        期待至少包含欄位：
          - box_id, box_top, box_bottom
          - start_date, end_date (end_date 允許為空，代表最後一個箱)
        """
        b = pd.read_csv(boxes_csv, encoding=encoding)
        # normalize date columns
        for c in ['anchor_date', 'start_date', 'end_date', 'touch_confirm_date', 'break_confirm_date', 'progress_confirm_date']:
            if c in b.columns:
                b[c] = pd.to_datetime(b[c], errors='coerce')
        # minimal validation
        need = ['box_id', 'box_top', 'box_bottom', 'start_date']
        miss = [c for c in need if c not in b.columns]
        if miss:
            raise ValueError(f"boxes_csv 缺少必要欄位: {miss}. 目前欄位: {list(b.columns)}")
        if 'end_date' not in b.columns:
            b['end_date'] = pd.NaT

        b = b.sort_values(['start_date','box_id']).reset_index(drop=True)
        return b

    def _resample_week_from_daily(self, dk: pd.DataFrame) -> pd.DataFrame:
        return dk.set_index('Date').resample('W-FRI', label='right', closed='right').agg({
            'Open':'first','High':'max','Low':'min','Close':'last','Volume':'sum'
        }).dropna(subset=['Open','High','Low','Close']).reset_index()

    def _infer_symbol(self, sym: Optional[str], weekly_csv: str, daily_csv: str) -> str:
        if sym:
            return str(sym)
        for p in [weekly_csv, daily_csv]:
            try:
                name = Path(p).stem
                if name:
                    return name
            except Exception:
                pass
        return ""

    # -----------------------------
    # Turns / levels (VA detector)
    # -----------------------------
    def _normalize_external_turns(self, turns_df: pd.DataFrame, *, tf_name: str) -> pd.DataFrame:
        """
        Normalize external VA turns into strategy format: columns ['date','type','price'].

        Accepts:
          1) TurnDetector raw output (from VA_detector.py):
              tf, type(resistance/support), turn_date, value, ...
          2) Strategy-like turns:
              date/turn_date, type(high/low or resistance/support), price/value

        Notes:
          - If 'tf' column exists, will filter by tf_name (e.g., 'week'/'month').
          - Maps: resistance -> high, support -> low.
        """
        if turns_df is None or len(turns_df) == 0:
            return pd.DataFrame(columns=["date", "type", "price"])

        x = turns_df.copy()

        # filter timeframe if available
        if "tf" in x.columns:
            x = x[x["tf"].astype(str).str.lower() == str(tf_name).lower()].copy()

        # detect date/value columns
        date_col = "date" if "date" in x.columns else ("turn_date" if "turn_date" in x.columns else None)
        price_col = "price" if "price" in x.columns else ("value" if "value" in x.columns else None)
        if date_col is None or price_col is None or "type" not in x.columns:
            raise ValueError(f"turns_df columns not recognized. Need date/turn_date, price/value, type. Got: {list(x.columns)}")

        out = pd.DataFrame({
            "date": pd.to_datetime(x[date_col], errors="coerce"),
            "type": x["type"].astype(str).str.lower(),
            "price": pd.to_numeric(x[price_col], errors="coerce"),
        }).dropna(subset=["date", "price"]).reset_index(drop=True)

        # map detector labels to strategy labels
        out["type"] = out["type"].replace({"resistance": "high", "support": "low"})
        # also allow synonyms
        out["type"] = out["type"].replace({"r": "high", "s": "low"})

        # keep only high/low
        out = out[out["type"].isin(["high", "low"])].copy()
        out = out.sort_values("date").reset_index(drop=True)
        return out

    def _detect_turns_from_signal(self, sig: pd.DataFrame, *, tf_name: str) -> pd.DataFrame:
        """
        TurnDetector output columns:
          tf, type(resistance/support), turn_date, value, ...trace...
        回傳給策略用的 turns columns:
          date, type(high/low), price
        """
        raw = self.detector.detect_from_df(sig, tf_name=tf_name)

        if raw is None or len(raw) == 0:
            return pd.DataFrame(columns=['date','type','price'])

        turns = raw.copy()
        turns['type'] = turns['type'].map({'resistance': 'high', 'support': 'low'}).fillna(turns['type'])
        turns = turns.rename(columns={'turn_date': 'date', 'value': 'price'})
        turns = turns[['date','type','price']].copy()
        return turns

    def _build_levels_table(self, sig: pd.DataFrame, turns: pd.DataFrame) -> pd.DataFrame:
        """
        失效表：以 signal_tf 的 Close 判定
        """
        if turns is None or turns.empty:
            return pd.DataFrame(columns=[
                'turn_week_date','level_type','level_price','invalid_week','invalid_reason','still_valid'
            ])

        rows = []
        idx_map = {sig.loc[i, 'Date']: i for i in range(len(sig))}

        for _, t in turns.iterrows():
            t_date = pd.to_datetime(t['date'])
            level_type = 'resistance' if t['type'] == 'high' else 'support'
            L = float(t['price'])

            i0 = idx_map.get(t_date, None)
            invalid_week = pd.NaT
            invalid_reason = ""

            if i0 is not None:
                for j in range(i0 + 1, len(sig)):
                    c = float(sig.loc[j, 'Close'])
                    d = sig.loc[j, 'Date']
                    if level_type == 'support':
                        if c < L:
                            invalid_week = d
                            invalid_reason = 'close_below_support'
                            break
                    else:
                        if c > L:
                            invalid_week = d
                            invalid_reason = 'close_above_resistance'
                            break

            rows.append({
                'turn_week_date': t_date,
                'level_type': level_type,
                'level_price': L,
                'invalid_week': invalid_week,
                'invalid_reason': invalid_reason,
                'still_valid': pd.isna(invalid_week),
            })

        return pd.DataFrame(rows).sort_values('turn_week_date').reset_index(drop=True)

    # -----------------------------
    # Core backtest (same logic as your v6)
    # -----------------------------
    def _backtest_core(
        self,
        *,
        sym: str,
        dk: pd.DataFrame,
        sig: pd.DataFrame,
        wk_from_d: pd.DataFrame,
        turns: pd.DataFrame,
        levels_df: pd.DataFrame,
        boxes_df: Optional[pd.DataFrame] = None,
    ) -> pd.DataFrame:
        cfg = self.cfg

        # next signal bounds (support look-ahead N signal periods)
        def _next_signal_bounds(i: int, n: int = 1):
            if i + 1 >= len(sig):
                return None, None
            n = max(int(n), 1)
            end_i = min(i + n, len(sig) - 1)
            return sig.loc[i, 'Date'], sig.loc[end_i, 'Date']

        def _days_in_next_period(i: int, n: int = 1):
            start, end = _next_signal_bounds(i, n=n)
            if start is None:
                return None
            return dk[(dk['Date'] > start) & (dk['Date'] <= end)].copy()

        def _weeks_in_next_period(i: int, n: int = 1):
            start, end = _next_signal_bounds(i, n=n)
            if start is None:
                return None
            return wk_from_d[(wk_from_d['Date'] > start) & (wk_from_d['Date'] <= end)].copy()

        # normalize retest_tf
        _rt = (cfg.retest_tf or "day").strip().lower()
        if _rt in ("day", "daily", "d"):
            norm_retest_tf: RetestTF = "day"
        elif _rt in ("week", "weekly", "w"):
            norm_retest_tf = "week"
        else:
            raise ValueError("retest_tf 必須為 'day' 或 'week'（也相容 'daily'/'weekly'）")

        # normalize stop-loss tf (day or week)
        _sl = (cfg.sl_tf or "day").strip().lower()
        if _sl in ("day", "daily", "d"):
            norm_sl_tf: StopTF = "day"
        elif _sl in ("week", "weekly", "w"):
            norm_sl_tf = "week"
        else:
            raise ValueError("sl_tf 必須為 'day' 或 'week'（也相容 'daily'/'weekly'）")

        # week-end dates set (for weekly stop-loss checks)
        week_end_set = set(pd.to_datetime(wk_from_d['Date']).tolist())

        # exit mode
        em = (cfg.exit_mode or "tp_pct").strip().lower()
        if em not in ("tp_pct", "ma", "box"):
            raise ValueError("exit_mode 必須是 'tp_pct' 或 'ma'")
        exit_mode: ExitMode = em  # type: ignore

        exit_ma_days = int(cfg.exit_ma_days)

        def _exit_by_tp(entry_date: pd.Timestamp, side: str, entry_price: float, sl_level: float):
            future = dk[dk['Date'] > entry_date].copy()
            if future.empty:
                return None
            target = entry_price * (1.0 + float(cfg.tp_pct)) if side == 'long' else entry_price * (1.0 - float(cfg.tp_pct))

            for _, r in future.iterrows():
                c = float(r['Close'])
                if side == 'long':
                    if (norm_sl_tf == 'day' and c < sl_level) or (norm_sl_tf == 'week' and (r['Date'] in week_end_set) and c < sl_level):
                        return (r['Date'], c, 'SL_turn_level_break')
                    if c >= target:
                        return (r['Date'], c, 'TP_pct')
                else:
                    if (norm_sl_tf == 'day' and c > sl_level) or (norm_sl_tf == 'week' and (r['Date'] in week_end_set) and c > sl_level):
                        return (r['Date'], c, 'SL_turn_level_break')
                    if c <= target:
                        return (r['Date'], c, 'TP_pct')

            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST')


        def _find_box_for_date(d: pd.Timestamp, side: Optional[str] = None, signal_trend: Optional[str] = None) -> Optional[Dict[str, Any]]:
            """
            找到 entry_date 所屬的箱（以 start_date/end_date 判斷；若找不到就用最近一個 start_date <= d 的箱）。
            若 cfg.enforce_box_state_match=True 且 boxes_df 有 'state' 欄位，會依 side 過濾合法箱型：
              - long : up / reverse_up
              - short: down / reverse_down
            """
            if boxes_df is None or len(boxes_df) == 0:
                return None

            _d = pd.to_datetime(d)
            b = boxes_df.copy()

            # optional: enforce strict reverse mapping with trade direction and signal type
            # rule requested:
            #   - if entry from reverse_up   -> TP box trend must be up
            #   - if entry from reverse_down -> TP box trend must be down
            # fallback (non-reverse):
            #   - long  -> up / reverse_up
            #   - short -> down / reverse_down
            if bool(getattr(cfg, 'enforce_box_state_match', True)) and (side in ('long', 'short')):
                col = None
                if 'trend' in b.columns:
                    col = 'trend'
                elif 'state' in b.columns:
                    col = 'state'

                if col is not None:
                    sig = str(signal_trend).strip().lower() if signal_trend is not None else ''
                    series = b[col].astype(str).str.strip().str.lower()

                    if sig == 'reverse_up':
                        valid_states = {'up'}
                    elif sig == 'reverse_down':
                        valid_states = {'down'}
                    else:
                        if side == 'long':
                            valid_states = {'up', 'reverse_up'}
                        else:
                            valid_states = {'down', 'reverse_down'}

                    b = b[series.isin(valid_states)].copy()
                    if b.empty:
                        return None

            # first try: within [start_date, end_date] (end_date can be NaT -> open-ended)
            m = (b['start_date'] <= _d) & (b['end_date'].isna() | (b['end_date'] >= _d))
            if m.any():
                r = b[m].iloc[-1]
                return r.to_dict()

            # fallback: last box with start_date <= d
            m2 = (b['start_date'] <= _d)
            if m2.any():
                r = b[m2].iloc[-1]
                return r.to_dict()

            return None

            _d = pd.to_datetime(d)
            b = boxes_df

            # first try: within [start_date, end_date] (end_date can be NaT -> open-ended)
            m = (b['start_date'] <= _d) & (b['end_date'].isna() | (b['end_date'] >= _d))
            if m.any():
                r = b[m].iloc[-1]
                return r.to_dict()

            # fallback: last box with start_date <= d
            m2 = (b['start_date'] <= _d)
            if m2.any():
                r = b[m2].iloc[-1]
                return r.to_dict()

            return None

        def _exit_by_box_tp(entry_date: pd.Timestamp, side: str, entry_price: float, sl_level: float, tp_target: float):
            """
            停利：用箱緣判斷
              - long: Close >= box_top
              - short: Close <= box_bottom
            停損：沿用 turn level L（與 tp_pct 相同）
            """
            future = dk[dk['Date'] > entry_date].copy()
            if future.empty:
                return None

            for _, r in future.iterrows():
                c = float(r['Close'])

                # stop-loss check (same as _exit_by_tp)
                if side == 'long':
                    if (norm_sl_tf == 'day' and c < sl_level) or (norm_sl_tf == 'week' and (r['Date'] in week_end_set) and c < sl_level):
                        return (r['Date'], c, 'SL_turn_level_break')
                    if c >= float(tp_target):
                        return (r['Date'], c, 'TP_box_top')
                else:
                    if (norm_sl_tf == 'day' and c > sl_level) or (norm_sl_tf == 'week' and (r['Date'] in week_end_set) and c > sl_level):
                        return (r['Date'], c, 'SL_turn_level_break')
                    if c <= float(tp_target):
                        return (r['Date'], c, 'TP_box_bottom')

            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST')

        def _exit_by_ma(entry_date: pd.Timestamp, side: str, sl_level: Optional[float] = None):
            col_s  = f'EXIT_SMA{exit_ma_days}'
            col_ps = f'prev_EXIT_SMA{exit_ma_days}'
            future = dk[dk['Date'] > entry_date].copy()
            if future.empty:
                return None

            for _, r in future.iterrows():
                c  = float(r['Close'])
                pc = float(r['prev_Close']) if not np.isnan(r['prev_Close']) else None
                s  = float(r[col_s])  if not np.isnan(r[col_s])  else None
                ps = float(r[col_ps]) if not np.isnan(r[col_ps]) else None

                if sl_level is not None:
                    _is_week_end = (r['Date'] in week_end_set)
                    if norm_sl_tf == 'day':
                        if (side == 'long' and c < sl_level) or (side == 'short' and c > sl_level):
                            return (r['Date'], c, 'SL_turn_level_break')
                    else:
                        # weekly stop-loss: only evaluate on week-end (W-FRI) bars
                        if _is_week_end and ((side == 'long' and c < sl_level) or (side == 'short' and c > sl_level)):
                            return (r['Date'], c, 'SL_turn_level_break')

                if s is None or ps is None or pc is None:
                    continue

                if side == 'long':
                    if (pc >= ps) and (c < s):
                        return (r['Date'], c, f'MA{exit_ma_days}_cross')
                else:
                    if (pc <= ps) and (c > s):
                        return (r['Date'], c, f'MA{exit_ma_days}_cross')

            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST')

        # ✅ 最大回撤（實際數值，不是%）：進場到出場期間，離進場點最不利的那一段
        # ✅ 最大回撤（實際數值，不是%）
        # - Close-based: 你指定的「以收盤價 Close 為標準」
        # - HL-based:    保留一份用 High/Low 計算的版本（可用來對照/除錯）
        def _max_drawdown_abs_close(entry_date: pd.Timestamp, exit_date: pd.Timestamp, side: str, entry_price: float) -> float:
            """
            最大回撤（Close-based，實際價格差，不是%）
            long : max(0, entry_price - min(Close)) (entry~exit)
            short: max(0, max(Close) - entry_price) (entry~exit)
            """
            w = dk[(dk['Date'] >= entry_date) & (dk['Date'] <= exit_date)].copy()
            if w.empty:
                return 0.0

            if side == 'long':
                worst = float(w['Close'].min())
                return float(max(0.0, entry_price - worst))
            else:
                worst = float(w['Close'].max())
                return float(max(0.0, worst - entry_price))

        def _max_drawdown_abs_hl(entry_date: pd.Timestamp, exit_date: pd.Timestamp, side: str, entry_price: float) -> float:
            """
            最大回撤（HL-based，實際價格差，不是%）
            long : max(0, entry_price - min(Low))  (entry~exit)
            short: max(0, max(High) - entry_price) (entry~exit)
            """
            w = dk[(dk['Date'] >= entry_date) & (dk['Date'] <= exit_date)].copy()
            if w.empty:
                return 0.0

            if side == 'long':
                worst = float(w['Low'].min()) if 'Low' in w.columns else float(w['Close'].min())
                return float(max(0.0, entry_price - worst))
            else:
                worst = float(w['High'].max()) if 'High' in w.columns else float(w['Close'].max())
                return float(max(0.0, worst - entry_price))


        def _dd_vs_support_gap(entry_date: pd.Timestamp, exit_date: pd.Timestamp, side: str, level_L: float) -> float:
            w = dk[(dk['Date'] >= entry_date) & (dk['Date'] <= exit_date)].copy()
            if w.empty:
                return 0.0

            if side == 'long':
                worst = float(w['Low'].min()) if 'Low' in w.columns else float(w['Close'].min())
                return float(worst - level_L)
            else:
                worst = float(w['High'].max()) if 'High' in w.columns else float(w['Close'].max())
                return float(level_L - worst)

        def _dd_vs_support_gap_close(entry_date: pd.Timestamp, exit_date: pd.Timestamp, side: str, level_L: float) -> float:
            """Close-based version of dd_vs_support (points, not %).
            long: min(Close) - L
            short: L - max(Close)
            """
            w = dk[(dk['Date'] >= entry_date) & (dk['Date'] <= exit_date)].copy()
            if w.empty:
                return 0.0

            if side == 'long':
                worst_close = float(w['Close'].min())
                return float(worst_close - level_L)
            else:
                worst_close = float(w['Close'].max())
                return float(level_L - worst_close)


        trades: list[Dict[str, Any]] = []
        tol_up = 1.0 + float(cfg.retest_tol)
        tol_dn = 1.0 - float(cfg.retest_tol)

        # index map for fast lookup
        sig_idx_map = {pd.to_datetime(sig.loc[i, 'Date']): int(i) for i in range(len(sig))}

        # If you want to "run each still-effective level" (multi resistance/support tracking),
        # drive signals from the invalidation table (levels_df):
        #   resistance: breakout_week == first Close > L  (levels_df.invalid_week)
        #   support   : breakout_week == first Close < L  (levels_df.invalid_week)
        use_levels = bool(getattr(cfg, 'use_levels_df_for_signals', False))

        if use_levels:
            if levels_df is None or levels_df.empty:
                if cfg.show_summary:
                    print(f"[{sym}] No levels_df to generate signals.")
                return pd.DataFrame()

            # build candidate levels that actually broke (invalid_week not NaT)
            cand_lv = levels_df.copy()
            for c in ['turn_week_date', 'invalid_week']:
                if c in cand_lv.columns:
                    cand_lv[c] = pd.to_datetime(cand_lv[c], errors='coerce')
            cand_lv = cand_lv.dropna(subset=['turn_week_date', 'invalid_week', 'level_type', 'level_price']).copy()

            # Map to strategy turn fields
            cand_lv['turn_type'] = cand_lv['level_type'].map({'resistance': 'high', 'support': 'low'}).fillna('')
            cand_lv = cand_lv[cand_lv['turn_type'].isin(['high', 'low'])].copy()

            # sort by breakout so results are deterministic
            cand_lv = cand_lv.sort_values(['invalid_week', 'turn_week_date']).reset_index(drop=True)

            iter_rows = cand_lv.to_dict(orient='records')
        else:
            if turns is None or turns.empty:
                if cfg.show_summary:
                    print(f"[{sym}] No turns. (levels: {len(levels_df)})")
                return pd.DataFrame()
            # sort turns to ensure deterministic ordering
            _t = turns.copy()
            _t['date'] = pd.to_datetime(_t['date'], errors='coerce')
            _t = _t.dropna(subset=['date', 'type', 'price']).sort_values('date').reset_index(drop=True)
            iter_rows = _t.to_dict(orient='records')

        for t in iter_rows:
            if use_levels:
                turn_period_end = pd.to_datetime(t['turn_week_date'])
                turn_type = str(t['turn_type'])
                L = float(t['level_price'])
                breakout_period_end = pd.to_datetime(t['invalid_week'])

                idx = sig_idx_map.get(turn_period_end, None)
                breakout_idx = sig_idx_map.get(breakout_period_end, None)
                if idx is None or breakout_idx is None:
                    continue
                if breakout_idx <= idx:
                    continue
            else:
                turn_period_end = pd.to_datetime(t['date'])
                turn_type = str(t['type'])  # 'high' / 'low'
                L = float(t['price'])

                idx = sig_idx_map.get(turn_period_end, None)
                if idx is None:
                    continue
                if idx + 1 >= len(sig):
                    continue

                future_sig = sig.iloc[idx + 1:].copy()
                if turn_type == 'high':
                    hit_sig = future_sig[future_sig['Close'] > L]
                    side = 'long'
                else:
                    hit_sig = future_sig[future_sig['Close'] < L]
                    side = 'short'

                if hit_sig.empty:
                    continue

                breakout_period_end = pd.to_datetime(hit_sig.iloc[0]['Date'])
                breakout_idx = int(hit_sig.index[0])

            # direction (side) for the remaining logic
            if turn_type == 'high':
                side = 'long'
            else:
                side = 'short'

            # gap in signal periods between turn formation and breakout week
            if cfg.signal_tf == 'week':
                gap_weeks = int(breakout_idx - idx)
            else:
                gap_weeks = int((breakout_period_end - turn_period_end).days // 7)

            if (cfg.max_gap_weeks is not None) and (gap_weeks > int(cfg.max_gap_weeks)):
                continue

            n_post = int(getattr(cfg, 'post_retest_lookahead_periods', 1))
            window = _days_in_next_period(breakout_idx, n_post) if norm_retest_tf == 'day' else _weeks_in_next_period(breakout_idx, n_post)
            if window is None or window.empty:
                continue

            if cfg.direct_entry_no_retest:
                d0 = window.iloc[0]
                trigger_date = d0['Date']
                entry_date = trigger_date

                # ✅ 突破確認後：下一週第一根K「開盤價」進場
                _op = d0.get('Open', np.nan)
                entry_price = float(_op) if not (pd.isna(_op) or np.isnan(_op)) else float(d0['Close'])

                retest_mode = 'NO_RETEST_NEXT_OPEN'
            else:
                entry_date = None
                entry_price = None
                trigger_date = None

                # NEW: include retests found in the previous N periods BEFORE breakout ("pre-retest")
                pre_ok = False
                pre_mode = None
                if getattr(cfg, 'allow_prev_retest_entry', False) and int(getattr(cfg, 'prev_retest_lookback_weeks', 0)) > 0:
                    N = int(getattr(cfg, 'prev_retest_lookback_weeks', 0))
                    for k in range(1, N + 1):
                        prev_idx = breakout_idx - k
                        if prev_idx < 0:
                            continue
                        prev_window = _days_in_next_period(prev_idx) if norm_retest_tf == 'day' else _weeks_in_next_period(prev_idx)
                        if prev_window is None or prev_window.empty:
                            continue

                        if norm_retest_tf == 'day':
                            if side == 'long':
                                condA_prev = (prev_window['Low'] <= L * tol_up) & (prev_window['Close'] > prev_window['Open']) & (prev_window['Close'] > L)
                            else:
                                condA_prev = (prev_window['High'] >= L * tol_dn) & (prev_window['Close'] < prev_window['Open']) & (prev_window['Close'] < L)

                            if condA_prev.any():
                                pre_ok = True
                                pre_mode = f'PREV_{N}W_A_touch_bounce'
                                break
                            else:
                                found_prev = False
                                for i2p in range(len(prev_window) - 1):
                                    d1p = prev_window.iloc[i2p]
                                    d2p = prev_window.iloc[i2p + 1]
                                    if side == 'long':
                                        if (d1p['Open'] > d1p['Close'] and d1p['Close'] < L) and (d2p['Open'] < d2p['Close'] and d2p['Close'] > L):
                                            pre_ok = True
                                            pre_mode = f'PREV_{N}W_B_two_day'
                                            found_prev = True
                                            break
                                    else:
                                        if (d1p['Open'] < d1p['Close'] and d1p['Close'] > L) and (d2p['Open'] > d2p['Close'] and d2p['Close'] < L):
                                            pre_ok = True
                                            pre_mode = f'PREV_{N}W_B_two_day'
                                            found_prev = True
                                            break
                                if found_prev:
                                    break
                        else:
                            if side == 'long':
                                condW_prev = (prev_window['Low'] <= L * tol_up) & (prev_window['Close'] > prev_window['Open']) & (prev_window['Close'] > L)
                            else:
                                condW_prev = (prev_window['High'] >= L * tol_dn) & (prev_window['Close'] < prev_window['Open']) & (prev_window['Close'] < L)

                            if condW_prev.any():
                                pre_ok = True
                                pre_mode = f'PREV_{N}W_W_touch_bounce'
                                break

                if pre_ok:
                    # Enter on the breakout-confirm next period first bar OPEN (same behavior as NO_RETEST_NEXT_OPEN)
                    d0 = window.iloc[0]
                    trigger_date = d0['Date']
                    entry_date = trigger_date
                    _op = d0.get('Open', np.nan)
                    entry_price = float(_op) if not (pd.isna(_op) or np.isnan(_op)) else float(d0['Close'])
                    retest_mode = pre_mode if pre_mode is not None else 'PREV_NW_RETEST_NEXT_OPEN'

                if not pre_ok:
                    if norm_retest_tf == 'day':
                        if side == 'long':
                            condA = (window['Low'] <= L * tol_up) & (window['Close'] > window['Open']) & (window['Close'] > L)
                        else:
                            condA = (window['High'] >= L * tol_dn) & (window['Close'] < window['Open']) & (window['Close'] < L)

                        if condA.any():
                            r = window[condA].iloc[0]
                            trigger_date = r['Date']
                            entry_date = r['Date']
                            entry_price = float(r['Close'])
                            retest_mode = 'A_touch_bounce'
                        else:
                            found = False
                            for i2 in range(len(window) - 1):
                                d1 = window.iloc[i2]
                                d2 = window.iloc[i2 + 1]
                                if side == 'long':
                                    if (d1['Open'] > d1['Close'] and d1['Close'] < L) and (d2['Open'] < d2['Close'] and d2['Close'] > L):
                                        trigger_date = d2['Date']
                                        entry_date = d2['Date']
                                        entry_price = float(d2['Close'])
                                        retest_mode = 'B_two_day'
                                        found = True
                                        break
                                else:
                                    if (d1['Open'] < d1['Close'] and d1['Close'] > L) and (d2['Open'] > d2['Close'] and d2['Close'] < L):
                                        trigger_date = d2['Date']
                                        entry_date = d2['Date']
                                        entry_price = float(d2['Close'])
                                        retest_mode = 'B_two_day'
                                        found = True
                                        break
                            if not found:
                                continue
                    else:
                        if side == 'long':
                            condW = (window['Low'] <= L * tol_up) & (window['Close'] > window['Open']) & (window['Close'] > L)
                        else:
                            condW = (window['High'] >= L * tol_dn) & (window['Close'] < window['Open']) & (window['Close'] < L)

                        ok = window[condW]
                        if ok.empty:
                            continue
                        r = ok.iloc[0]
                        trigger_date = r['Date']
                        entry_date = r['Date']
                        entry_price = float(r['Close'])
                        retest_mode = 'W_touch_bounce'
            if entry_date is None or entry_price is None:
                continue

            tp_box_id = None
            tp_box_top = None
            tp_box_bottom = None
            tp_target = None

            if exit_mode == 'tp_pct':
                exit_pack = _exit_by_tp(entry_date, side, entry_price, L)
            elif exit_mode == 'ma':
                exit_pack = _exit_by_ma(entry_date, side, sl_level=L)
            else:
                # exit_mode == 'box'
                b = _find_box_for_date(pd.to_datetime(entry_date), side=side, signal_trend=t.get('trend', None))
                if b is None:
                    continue
                tp_box_id = int(b.get('box_id')) if b.get('box_id') is not None else None
                tp_box_top = float(b.get('box_top')) if b.get('box_top') is not None else None
                tp_box_bottom = float(b.get('box_bottom')) if b.get('box_bottom') is not None else None
                tp_target = tp_box_top if side == 'long' else tp_box_bottom
                if tp_target is None or (isinstance(tp_target, float) and (np.isnan(tp_target))):
                    continue
                exit_pack = _exit_by_box_tp(entry_date, side, entry_price, L, float(tp_target))

            if exit_pack is None:
                continue

            exit_date, exit_price, exit_reason = exit_pack
            pnl = (exit_price - entry_price) if side == 'long' else (entry_price - exit_price)
            pnl_pct = (pnl / entry_price) * 100.0

            # ✅ 最大回撤（實際價格差 / 點數）
            # max_drawdown: Close-based（以收盤價為標準）
            max_drawdown = _max_drawdown_abs_close(entry_date, exit_date, side, float(entry_price))
            # max_drawdown_hl: High/Low-based（保留對照）
            max_drawdown_hl = _max_drawdown_abs_hl(entry_date, exit_date, side, float(entry_price))

            dd_vs_support = _dd_vs_support_gap(entry_date, exit_date, side, float(L))
            dd_vs_support_close = _dd_vs_support_gap_close(entry_date, exit_date, side, float(L))
            trades.append({
                'symbol': sym,
                'turn_week_date': turn_period_end,
                'turn_type': turn_type,
                'turn_price': L,
                'breakout_week': breakout_period_end,
                'gap_weeks_from_turn_to_breakout': int(gap_weeks),
                'retest_tf': norm_retest_tf,
                'sl_tf': norm_sl_tf,
                'retest_mode': retest_mode,
                'trigger_date': trigger_date,
                'direction': side,
                'entry_date': entry_date,
                'entry_price': float(entry_price),
                'exit_mode': exit_mode,
                'exit_ma_days': (exit_ma_days if exit_mode == 'ma' else None),
                'tp_pct': (float(cfg.tp_pct) if exit_mode == 'tp_pct' else None),
                'tp_box_id': tp_box_id,
                'tp_box_top': tp_box_top,
                'tp_box_bottom': tp_box_bottom,
                'tp_target': tp_target,
                'exit_date': exit_date,
                'exit_price': float(exit_price),
                'exit_reason': exit_reason,
                'pnl': float(pnl),
                'pnl_pct': float(pnl_pct),
                'max_drawdown': float(max_drawdown),  # Close-based
                'max_drawdown_hl': float(max_drawdown_hl),
                'dd_vs_support': float(dd_vs_support),  # worst price vs support/resistance L (pts)
                'dd_vs_support_close': float(dd_vs_support_close),  # Close-based worst Close vs L (pts)

            })

        trades_df = pd.DataFrame(trades)
        if trades_df.empty:
            if cfg.show_summary:
                print(f"[{sym}] No trades generated. (levels: {len(levels_df)})")
            return trades_df

        # If multi-level is disabled, keep only the most recent level per (breakout_week, direction)
        # to mimic legacy behavior that prioritizes the latest valid support/resistance.
        if not bool(getattr(cfg, "multi_level_breakouts", False)):
            # keep the trade whose turn_week_date is the latest for the same breakout_week + direction
            trades_df = (
                trades_df.sort_values(["breakout_week", "direction", "turn_week_date"])
                         .groupby(["breakout_week", "direction"], as_index=False)
                         .tail(1)
                         .reset_index(drop=True)
            )

        trades_df = trades_df.sort_values(['entry_date','exit_date']).reset_index(drop=True)
        trades_df['holding_days'] = (trades_df['exit_date'] - trades_df['entry_date']).dt.days

        if cfg.show_summary:
            self._print_summary(sym, trades_df)

        return trades_df

    # -----------------------------
    # Reporting / export
    # -----------------------------
    def _print_summary(self, sym: str, trades_df: pd.DataFrame) -> None:
        gap_col = 'gap_weeks_from_turn_to_breakout'
        n_trades = len(trades_df)
        win_rate = (trades_df['pnl'] > 0).mean()
        total_ret = (1 + trades_df['pnl_pct']/100).prod() - 1
        long_n = int((trades_df['direction'] == 'long').sum())
        short_n = n_trades - long_n

        g = trades_df[gap_col].dropna().astype(int)
        gap_stats = {
            'count': int(g.count()),
            'min': int(g.min()) if len(g) else None,
            'max': int(g.max()) if len(g) else None,
            'mean': float(g.mean()) if len(g) else None,
            'median': float(g.median()) if len(g) else None,
        }

        def _bucket(x: int):
            if x <= 2: return '0-2'
            if x <= 4: return '3-4'
            if x <= 8: return '5-8'
            return '9+'

        dist = g.map(_bucket).value_counts().to_dict() if len(g) else {}

        try:
            gap_by_win = trades_df.assign(win=(trades_df['pnl']>0)).groupby('win')[gap_col].mean().to_dict()
        except Exception:
            gap_by_win = {}

        print(
            f"[{sym}] Trades: {n_trades}, WinRate: {win_rate:.2%}, TotalRet: {total_ret:.2%}  "
            f"(long={long_n}, short={short_n})"
        )
        mean_val = gap_stats.get('mean')
        print(
            f"gap_weeks: count={gap_stats.get('count')}, min={gap_stats.get('min')}, "
            f"median={gap_stats.get('median')}, mean={None if mean_val is None else round(mean_val, 2)}, "
            f"max={gap_stats.get('max')}"
        )
        if dist:
            print(f"gap buckets: {dist}")
        if gap_by_win:
            print(f"avg gap by win/loss: {gap_by_win}")

    def _export_excel(self, path: str, *, trades_df: pd.DataFrame, levels_df: pd.DataFrame) -> None:
        cfg = self.cfg

        summary_rows = []
        if trades_df is not None and not trades_df.empty:
            n_trades = len(trades_df)
            win_rate = (trades_df['pnl'] > 0).mean()
            total_ret = (1 + trades_df['pnl_pct']/100).prod() - 1
            long_n = int((trades_df['direction']=='long').sum())
            short_n = n_trades - long_n

            gap_col = 'gap_weeks_from_turn_to_breakout'
            g = trades_df[gap_col].dropna().astype(int)
            gap_stats = {
                'count': int(g.count()),
                'min': int(g.min()) if len(g) else None,
                'max': int(g.max()) if len(g) else None,
                'mean': float(g.mean()) if len(g) else None,
                'median': float(g.median()) if len(g) else None,
            }

            def _bucket(x: int):
                if x <= 2: return '0-2'
                if x <= 4: return '3-4'
                if x <= 8: return '5-8'
                return '9+'
            dist = g.map(_bucket).value_counts().to_dict() if len(g) else {}

            summary_rows = [
                {'metric': 'symbol', 'value': self._infer_symbol(cfg.symbol, "", "")},
                {'metric': 'trades', 'value': n_trades},
                {'metric': 'win_rate', 'value': f"{win_rate:.4f}"},
                {'metric': 'total_ret', 'value': f"{total_ret:.6f}"},
                {'metric': 'long_trades', 'value': long_n},
                {'metric': 'short_trades', 'value': short_n},
                {'metric': 'signal_tf', 'value': cfg.signal_tf},
                {'metric': 'retest_tf', 'value': cfg.retest_tf},
                {'metric': 'exit_mode', 'value': cfg.exit_mode},
                {'metric': 'exit_ma_days', 'value': cfg.exit_ma_days if cfg.exit_mode == 'ma' else None},
                {'metric': 'tp_pct', 'value': cfg.tp_pct if cfg.exit_mode == 'tp_pct' else None},
                {'metric': 'boxes_csv', 'value': cfg.boxes_csv if cfg.exit_mode == 'box' else None},
                {'metric': 'max_gap_weeks_filter', 'value': cfg.max_gap_weeks},
                {'metric': 'gap_count', 'value': gap_stats.get('count')},
                {'metric': 'gap_min', 'value': gap_stats.get('min')},
                {'metric': 'gap_median', 'value': gap_stats.get('median')},
                {'metric': 'gap_mean', 'value': gap_stats.get('mean')},
                {'metric': 'gap_max', 'value': gap_stats.get('max')},
            ]
            for k, v in dist.items():
                summary_rows.append({'metric': f'gap_bucket_{k}', 'value': v})
        else:
            summary_rows = [
                {'metric': 'symbol', 'value': self._infer_symbol(cfg.symbol, "", "")},
                {'metric': 'trades', 'value': 0},
                {'metric': 'signal_tf', 'value': cfg.signal_tf},
                {'metric': 'retest_tf', 'value': cfg.retest_tf},
                {'metric': 'exit_mode', 'value': cfg.exit_mode},
                {'metric': 'exit_ma_days', 'value': cfg.exit_ma_days if cfg.exit_mode == 'ma' else None},
                {'metric': 'tp_pct', 'value': cfg.tp_pct if cfg.exit_mode == 'tp_pct' else None},
                {'metric': 'boxes_csv', 'value': cfg.boxes_csv if cfg.exit_mode == 'box' else None},
                {'metric': 'max_gap_weeks_filter', 'value': cfg.max_gap_weeks},
            ]

        summary_df = pd.DataFrame(summary_rows, columns=['metric','value'])

        with pd.ExcelWriter(path) as xw:
            (trades_df if trades_df is not None else pd.DataFrame()).to_excel(xw, index=False, sheet_name='trades')
            (levels_df if levels_df is not None else pd.DataFrame()).to_excel(xw, index=False, sheet_name='levels')
            summary_df.to_excel(xw, index=False, sheet_name='summary')


if __name__ == "__main__":
    # Quick demo (edit paths)
    cfg = VABacktestConfig(
        tp_pct=0.03,
        retest_tol=0.0,
        show_summary=True,
        direct_entry_no_retest=True,
        signal_tf="week",
        retest_tf="day",
        sl_tf="day",
        exit_mode="tp_pct",
        exit_ma_days=20,
        max_gap_weeks=None,
        export_excel_path=None,
    )
    bt = VA_strategy(cfg)
    # trades_df, levels_df = bt.run(weekly_csv="YOUR_WK.csv", daily_csv="YOUR_DK.csv")
    # print(trades_df.head())


# Backward-compatible alias (if you referenced the old name)
VAStrategyBacktesterV6 = VA_strategy