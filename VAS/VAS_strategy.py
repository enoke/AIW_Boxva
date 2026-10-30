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
TPMethod = Literal["touch_close", "touch"]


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
    # box TP method: "touch_close"=用收盤確認, "touch"=long看High/short看Low
    tp_method: TPMethod = "touch_close"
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
            """
            新邏輯（你要求的大修版）：
            - 多頭：出現 VA support 後，等待「日線回測 support」進場（可設定回測週數）
            - 空頭：出現 VA resistance 後，等待「日線回測 resistance」進場（可設定回測週數）
            - TP：box（long->box_top, short->box_bottom）
            - SL：週線收盤跌破/站上該 level（long: close < support；short: close > resistance）
            """
            cfg = self.cfg
    
            # 強制此版本核心設定（仍可由 cfg 覆寫 lookahead / tol）
            if (cfg.exit_mode or "").lower() != "box":
                # 自動轉 box，避免誤用 tp_pct/ma
                cfg.exit_mode = "box"
            cfg.sl_tf = "week"  # 依你要求：SL 用週線
    
            def _next_signal_bounds(i: int, n: int = 1):
                if i + 1 >= len(sig):
                    return None, None
                n = max(int(n), 1)
                end_i = min(i + n, len(sig) - 1)
                return sig.loc[i, 'Date'], sig.loc[end_i, 'Date']
    
            def _days_after_signal(i: int, n: int = 1):
                start, end = _next_signal_bounds(i, n=n)
                if start is None:
                    return None
                return dk[(dk['Date'] > start) & (dk['Date'] <= end)].copy()
    
            # weekly stop only on week-end bars
            week_end_set = set(pd.to_datetime(wk_from_d['Date']).tolist())
    
            # helper: box selection
            def _find_box_for_date(d: pd.Timestamp, side: str) -> Optional[Dict[str, Any]]:
                if boxes_df is None or len(boxes_df) == 0:
                    return None
                _d = pd.to_datetime(d)
                b = boxes_df.copy()
    
                # 狀態過濾（若有 state/trend 欄）
                col = 'trend' if 'trend' in b.columns else ('state' if 'state' in b.columns else None)
                if col is not None and bool(getattr(cfg, 'enforce_box_state_match', True)):
                    s = b[col].astype(str).str.lower().str.strip()
                    if side == 'long':
                        b = b[s.isin({'up','reverse_up'})].copy()
                    else:
                        b = b[s.isin({'down','reverse_down'})].copy()
                    if b.empty:
                        return None
    
                m = (b['start_date'] <= _d) & (b['end_date'].isna() | (b['end_date'] >= _d))
                if m.any():
                    return b[m].iloc[-1].to_dict()
                m2 = (b['start_date'] <= _d)
                if m2.any():
                    return b[m2].iloc[-1].to_dict()
                return None
    
            # helper: entry side allowed by box state
            def _side_allowed_by_box(entry_dt: pd.Timestamp, side: str) -> bool:
                """
                在 up / reverse_up 的 box 僅允許做 support VA (long)
                在 down / reverse_down 的 box 僅允許做 resistance VA (short)
                若 boxes/state 不可得，回傳 False（避免不確定狀態下進場）。
                """
                if boxes_df is None or len(boxes_df) == 0:
                    return False
    
                _d = pd.to_datetime(entry_dt)
                b = boxes_df.copy()
    
                # 找狀態欄位
                col = 'trend' if 'trend' in b.columns else ('state' if 'state' in b.columns else None)
                if col is None:
                    return False
    
                # 取 entry date 所在 box（含 end_date 空值視為持續）
                m = (b['start_date'] <= _d) & (b['end_date'].isna() | (b['end_date'] >= _d))
                if m.any():
                    row = b[m].iloc[-1]
                else:
                    m2 = (b['start_date'] <= _d)
                    if not m2.any():
                        return False
                    row = b[m2].iloc[-1]
    
                st = str(row[col]).strip().lower()
                if side == 'long':
                    return st in {'up', 'reverse_up'}
                if side == 'short':
                    return st in {'down', 'reverse_down'}
                return False

            # helper: weekly SL + box TP exit
            def _exit_by_box_with_weekly_sl(entry_date: pd.Timestamp, side: str, entry_price: float, level_L: float, tp_target: float, tp_method: str = 'touch_close'):
                future = dk[dk['Date'] > entry_date].copy()
                if future.empty:
                    return None
    
                for _, r in future.iterrows():
                    d = pd.to_datetime(r['Date'])
                    c = float(r['Close'])
    
                    # Weekly SL only
                    if d in week_end_set:
                        if side == 'long' and c < float(level_L):
                            return (d, c, 'SL_week_close_below_support')
                        if side == 'short' and c > float(level_L):
                            return (d, c, 'SL_week_close_above_resistance')
    
                    # TP by box boundary
                    h = float(r['High']) if 'High' in r else c
                    l = float(r['Low']) if 'Low' in r else c
                    _tp_method = str(tp_method).strip().lower()
                    if _tp_method == 'touch':
                        # long: High touched box_top ; short: Low touched box_bottom
                        if side == 'long' and h >= float(tp_target):
                            return (d, float(tp_target), 'TP_box_top')
                        if side == 'short' and l <= float(tp_target):
                            return (d, float(tp_target), 'TP_box_bottom')
                    else:
                        # default: touch_close (close confirm)
                        if side == 'long' and c >= float(tp_target):
                            return (d, c, 'TP_box_top')
                        if side == 'short' and c <= float(tp_target):
                            return (d, c, 'TP_box_bottom')
    
                r = future.iloc[-1]
                return (pd.to_datetime(r['Date']), float(r['Close']), 'FORCED_LAST')
    
            # drawdown helpers
            def _max_drawdown_abs_close(entry_date: pd.Timestamp, exit_date: pd.Timestamp, side: str, entry_price: float) -> float:
                w = dk[(dk['Date'] >= entry_date) & (dk['Date'] <= exit_date)].copy()
                if w.empty:
                    return 0.0
                if side == 'long':
                    return float(max(0.0, entry_price - float(w['Close'].min())))
                return float(max(0.0, float(w['Close'].max()) - entry_price))
    
            def _max_drawdown_abs_hl(entry_date: pd.Timestamp, exit_date: pd.Timestamp, side: str, entry_price: float) -> float:
                w = dk[(dk['Date'] >= entry_date) & (dk['Date'] <= exit_date)].copy()
                if w.empty:
                    return 0.0
                if side == 'long':
                    worst = float(w['Low'].min()) if 'Low' in w.columns else float(w['Close'].min())
                    return float(max(0.0, entry_price - worst))
                worst = float(w['High'].max()) if 'High' in w.columns else float(w['Close'].max())
                return float(max(0.0, worst - entry_price))
    
            # inputs check
            if turns is None or turns.empty:
                if cfg.show_summary:
                    print(f"[{sym}] No turns.")
                return pd.DataFrame()
    
            sig_idx_map = {pd.to_datetime(sig.loc[i, 'Date']): int(i) for i in range(len(sig))}
            turns2 = turns.copy()
            turns2['date'] = pd.to_datetime(turns2['date'], errors='coerce')
            turns2 = turns2.dropna(subset=['date','type','price']).sort_values('date').reset_index(drop=True)

            # 日線 VA turns（用來判斷「有一個日VA」）
            day_turns = self._detect_turns_from_signal(dk[['Date','Open','High','Low','Close']].copy(), tf_name='day')
            if day_turns is None or day_turns.empty:
                day_turns = pd.DataFrame(columns=['date','type','price'])
            else:
                day_turns = day_turns.copy()
                day_turns['date'] = pd.to_datetime(day_turns['date'], errors='coerce')
                day_turns['type'] = day_turns['type'].astype(str).str.lower().str.strip()
                day_turns = day_turns.dropna(subset=['date']).sort_values('date').reset_index(drop=True)
    
            tol_up = 1.0 + float(cfg.retest_tol)
            tol_dn = 1.0 - float(cfg.retest_tol)
            n_retest_weeks = int(getattr(cfg, 'post_retest_lookahead_periods', 1))  # 直接用這個參數當「回測週數」
    
            trades = []
            for _, t in turns2.iterrows():
                turn_date = pd.to_datetime(t['date'])
                turn_type = str(t['type']).lower().strip()  # low/support -> long ; high/resistance -> short
                L = float(t['price'])
    
                idx = sig_idx_map.get(turn_date, None)
                if idx is None:
                    continue
                if idx + 1 >= len(sig):
                    continue
    
                if turn_type == 'low':
                    side = 'long'   # support
                elif turn_type == 'high':
                    side = 'short'  # resistance
                else:
                    continue
    
                # 回測窗口：turn 之後 N 週（日線）
                window = _days_after_signal(idx, n=n_retest_weeks)
                if window is None or window.empty:
                    continue
    
                # 回測定義（新版）
                # 1) 期間內需存在至少一個「日VA turn」
                # 2) 且該窗口內價格有觸及 L：
                #    long: 任一根 Low <= L
                #    short: 任一根 High >= L
                w0 = pd.to_datetime(window['Date'].min())
                w1 = pd.to_datetime(window['Date'].max())

                if side == 'long':
                    has_day_va = ((day_turns['date'] >= w0) & (day_turns['date'] <= w1) & (day_turns['type'] == 'low')).any()
                    cond = (window['Low'] <= L)
                else:
                    has_day_va = ((day_turns['date'] >= w0) & (day_turns['date'] <= w1) & (day_turns['type'] == 'high')).any()
                    cond = (window['High'] >= L)

                if not bool(has_day_va):
                    continue

                ok = window[cond]
                if ok.empty:
                    continue

                r = ok.iloc[0]
                entry_date = pd.to_datetime(r['Date'])
                entry_price = float(r['Close'])
                trigger_date = entry_date
                retest_mode = f"retest_{n_retest_weeks}w"
    
                # TP box
                b = _find_box_for_date(entry_date, side=side)
                if b is None:
                    continue
                tp_box_id = int(b.get('box_id')) if b.get('box_id') is not None else None
                tp_box_top = float(b.get('box_top')) if b.get('box_top') is not None else None
                tp_box_bottom = float(b.get('box_bottom')) if b.get('box_bottom') is not None else None
                tp_target = tp_box_top if side == 'long' else tp_box_bottom
                if tp_target is None or (isinstance(tp_target, float) and np.isnan(tp_target)):
                    continue
    
                exit_pack = _exit_by_box_with_weekly_sl(entry_date, side, entry_price, L, float(tp_target))
                if exit_pack is None:
                    continue
    
                exit_date, exit_price, exit_reason = exit_pack
                pnl = (exit_price - entry_price) if side == 'long' else (entry_price - exit_price)
                pnl_pct = (pnl / entry_price) * 100.0
    
                trades.append({
                    'symbol': sym,
                    'turn_week_date': turn_date,
                    'turn_type': turn_type,
                    'turn_price': L,
                    'breakout_week': pd.NaT,  # 新邏輯不使用 breakout
                    'gap_weeks_from_turn_to_breakout': np.nan,
                    'retest_tf': 'day',
                    'sl_tf': 'week',
                    'retest_mode': retest_mode,
                    'trigger_date': trigger_date,
                    'direction': side,
                    'entry_date': entry_date,
                    'entry_price': float(entry_price),
                    'exit_mode': 'box',
                    'exit_ma_days': None,
                    'tp_pct': None,
                    'tp_box_id': tp_box_id,
                    'tp_box_top': tp_box_top,
                    'tp_box_bottom': tp_box_bottom,
                    'tp_target': tp_target,
                    'exit_date': exit_date,
                    'exit_price': float(exit_price),
                    'exit_reason': exit_reason,
                    'pnl': float(pnl),
                    'pnl_pct': float(pnl_pct),
                    'max_drawdown': float(_max_drawdown_abs_close(entry_date, exit_date, side, float(entry_price))),
                    'max_drawdown_hl': float(_max_drawdown_abs_hl(entry_date, exit_date, side, float(entry_price))),
                    'dd_vs_support': np.nan,
                    'dd_vs_support_close': np.nan,
                })
    
            trades_df = pd.DataFrame(trades)
            if trades_df.empty:
                if cfg.show_summary:
                    print(f"[{sym}] No trades generated under support/resistance-retest logic.")
                return trades_df
    
            # 可選：同一 level 只留第一筆（避免極端重複）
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