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
StopLossMode = Literal["turn_level", "recent_va"]
ExitMode = Literal["tp_pct", "ma", "box"]
BoxTF = Literal["week", "day"]

EntryMode = Literal["no_retest_strict", "va_retest", "breakout_body_retest"]


@dataclass
class VABacktestConfig:
    symbol: Optional[str] = None
    tp_pct: float = 0.03
    retest_tol: float = 0.0
    show_summary: bool = False
    include_open_entries: bool = False
    entry_mode: EntryMode = "va_retest"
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
    sl_tf: StopTF = "week"  # stop-loss timeframe: "day" or "week"
    stop_loss_mode: StopLossMode = "recent_va"
    monthly_csv: Optional[str] = None

    exit_mode: ExitMode = "tp_pct"
    exit_ma_days: int = 20

    max_gap_weeks: Optional[int] = None
    export_excel_path: Optional[str] = None
    copy_price_csv_dir: Optional[str] = None  # NEW: copy DK/WK into this directory after run

    # box-based take-profit (use box_top for long / box_bottom for short)
    # Choose which box timeframe to use when exit_mode='box'
    # - 'week': use boxes_week_csv
    # - 'day' : use boxes_day_csv
    box_tf: BoxTF = "week"
    boxes_week_csv: Optional[str] = None
    boxes_day_csv: Optional[str] = None

    # Backward compatibility: if you still provide boxes_csv, it will be used as a fallback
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
        trades_df, levels_df, breakouts_df = bt.run(weekly_csv="xxx_WK.csv", daily_csv="xxx_DK.csv")
    """

    def __init__(self, cfg: Optional[VABacktestConfig] = None, *, detector: Optional[TurnDetector] = None) -> None:
        self.cfg = cfg or VABacktestConfig()
        self.detector = detector or TurnDetector()

    # -----------------------------
    # Public API
    # -----------------------------
    def run(self, *, weekly_csv: str, daily_csv: str, turns_df: Optional[pd.DataFrame] = None, levels_df_in: Optional[pd.DataFrame] = None) -> Tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
        """
        回傳：(trades_df, levels_df, breakouts_df)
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
            tf = (getattr(self.cfg, "box_tf", None) or "week").strip().lower()
            if tf == "week":
                path = getattr(self.cfg, "boxes_week_csv", None) or self.cfg.boxes_csv
            elif tf == "day":
                path = getattr(self.cfg, "boxes_day_csv", None) or self.cfg.boxes_csv
            else:
                raise ValueError("box_tf 必須是 'week' 或 'day'")

            if not path:
                raise ValueError(f"exit_mode='box' 需要提供對應 boxes CSV：box_tf={tf} (cfg.boxes_week_csv / cfg.boxes_day_csv 或 cfg.boxes_csv)")

            boxes_df = self._load_boxes(path, encoding=self.cfg.encoding)

        sym = self._infer_symbol(cfg.symbol, weekly_csv, daily_csv)
        # NEW: copy source price CSVs to a target directory (if configured)
        if getattr(cfg, 'copy_price_csv_dir', None):
            import shutil
            from pathlib import Path
            dst_dir = Path(cfg.copy_price_csv_dir)
            dst_dir.mkdir(parents=True, exist_ok=True)

            # Rename & copy: daily -> DK(.csv), weekly -> WK(.csv)
            try:
                dk_suffix = Path(daily_csv).suffix or ".csv"
                shutil.copy2(daily_csv, str(dst_dir / f"DK{dk_suffix}"))
            except Exception:
                pass
            try:
                wk_suffix = Path(weekly_csv).suffix or ".csv"
                shutil.copy2(weekly_csv, str(dst_dir / f"WK{wk_suffix}"))
            except Exception:
                pass

        trades_df, breakouts_df = self._backtest_core(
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
            self._export_excel(
                cfg.export_excel_path,
                trades_df=trades_df,
                levels_df=levels_df,
                breakouts_df=breakouts_df,
            )

        return trades_df, levels_df, breakouts_df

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
    ) -> Tuple[pd.DataFrame, pd.DataFrame]:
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

        stop_loss_mode = str(getattr(cfg, "stop_loss_mode", "recent_va") or "recent_va").strip().lower()
        if stop_loss_mode not in ("turn_level", "recent_va"):
            raise ValueError("stop_loss_mode must be 'turn_level' or 'recent_va'")

        # week-end dates set (for weekly stop-loss checks)
        week_end_set = set(pd.to_datetime(wk_from_d['Date']).tolist())

        # exit mode
        em = (cfg.exit_mode or "tp_pct").strip().lower()
        if em not in ("tp_pct", "ma", "box"):
            raise ValueError("exit_mode 必須是 'tp_pct' / 'ma' / 'box'")
        exit_mode: ExitMode = em  # type: ignore

        exit_ma_days = int(cfg.exit_ma_days)

        va_turns = turns.copy() if turns is not None else pd.DataFrame()
        if not va_turns.empty:
            va_turns["date"] = pd.to_datetime(va_turns["date"], errors="coerce")
            va_turns["type"] = va_turns["type"].astype(str).str.lower().str.strip()
            va_turns["price"] = pd.to_numeric(va_turns["price"], errors="coerce")
            va_turns = va_turns.dropna(subset=["date", "price"]).sort_values("date").reset_index(drop=True)

        def _sl_level_for_date(side: str, check_date: pd.Timestamp, fallback_level: float):
            if stop_loss_mode != "recent_va" or va_turns.empty:
                source = "TURN_LEVEL" if stop_loss_mode != "recent_va" else "TURN_LEVEL_FALLBACK"
                return float(fallback_level), pd.NaT, source
            turn_type = "low" if side == "long" else "high"
            cutoff = pd.to_datetime(check_date, errors="coerce")
            candidates = va_turns[(va_turns["type"] == turn_type) & (va_turns["date"] <= cutoff)]
            if candidates.empty:
                return float(fallback_level), pd.NaT, "TURN_LEVEL_FALLBACK"
            last = candidates.iloc[-1]
            return float(last["price"]), pd.Timestamp(last["date"]), "RECENT_VA"

        def _exit_by_tp(entry_date: pd.Timestamp, side: str, entry_price: float, sl_level: float):
            future = dk[dk['Date'] > entry_date].copy()
            if future.empty:
                return None
            target = entry_price * (1.0 + float(cfg.tp_pct)) if side == 'long' else entry_price * (1.0 - float(cfg.tp_pct))
            last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, entry_date, sl_level)

            for _, r in future.iterrows():
                c = float(r['Close'])
                check_sl = norm_sl_tf == 'day' or (norm_sl_tf == 'week' and (r['Date'] in week_end_set))
                if check_sl:
                    last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, r['Date'], sl_level)
                if side == 'long':
                    if check_sl and c < last_sl_level:
                        return (r['Date'], c, 'SL_turn_level_break', last_sl_level, last_sl_date, last_sl_source)
                    if c >= target:
                        return (r['Date'], c, 'TP_pct', last_sl_level, last_sl_date, last_sl_source)
                else:
                    if check_sl and c > last_sl_level:
                        return (r['Date'], c, 'SL_turn_level_break', last_sl_level, last_sl_date, last_sl_source)
                    if c <= target:
                        return (r['Date'], c, 'TP_pct', last_sl_level, last_sl_date, last_sl_source)

            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST', last_sl_level, last_sl_date, last_sl_source)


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
            last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, entry_date, sl_level)

            for _, r in future.iterrows():
                c = float(r['Close'])
                h = float(r['High']) if 'High' in r else c
                l = float(r['Low']) if 'Low' in r else c
                check_sl = norm_sl_tf == 'day' or (norm_sl_tf == 'week' and (r['Date'] in week_end_set))
                if check_sl:
                    last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, r['Date'], sl_level)
                # stop-loss check (same as _exit_by_tp)
                if side == 'long':
                    if check_sl and c < last_sl_level:
                        return (r['Date'], c, 'SL_turn_level_break', last_sl_level, last_sl_date, last_sl_source)
                    if h >= float(tp_target):
                        return (r['Date'], c, 'TP_box_top', last_sl_level, last_sl_date, last_sl_source)
                else:
                    if check_sl and c > last_sl_level:
                        return (r['Date'], c, 'SL_turn_level_break', last_sl_level, last_sl_date, last_sl_source)
                    if l <= float(tp_target):
                        return (r['Date'], c, 'TP_box_bottom', last_sl_level, last_sl_date, last_sl_source)

            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST', last_sl_level, last_sl_date, last_sl_source)

        def _exit_by_ma(entry_date: pd.Timestamp, side: str, sl_level: Optional[float] = None):
            col_s  = f'EXIT_SMA{exit_ma_days}'
            col_ps = f'prev_EXIT_SMA{exit_ma_days}'
            future = dk[dk['Date'] > entry_date].copy()
            if future.empty:
                return None
            fallback_sl = float(sl_level) if sl_level is not None else np.nan
            last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, entry_date, fallback_sl) if sl_level is not None else (np.nan, pd.NaT, "")

            for _, r in future.iterrows():
                c  = float(r['Close'])
                pc = float(r['prev_Close']) if not np.isnan(r['prev_Close']) else None
                s  = float(r[col_s])  if not np.isnan(r[col_s])  else None
                ps = float(r[col_ps]) if not np.isnan(r[col_ps]) else None

                if sl_level is not None:
                    _is_week_end = (r['Date'] in week_end_set)
                    check_sl = norm_sl_tf == 'day' or (norm_sl_tf == 'week' and _is_week_end)
                    if check_sl:
                        last_sl_level, last_sl_date, last_sl_source = _sl_level_for_date(side, r['Date'], fallback_sl)
                        if (side == 'long' and c < last_sl_level) or (side == 'short' and c > last_sl_level):
                            return (r['Date'], c, 'SL_turn_level_break', last_sl_level, last_sl_date, last_sl_source)

                if s is None or ps is None or pc is None:
                    continue

                if side == 'long':
                    if (pc >= ps) and (c < s):
                        return (r['Date'], c, f'MA{exit_ma_days}_cross', last_sl_level, last_sl_date, last_sl_source)
                else:
                    if (pc <= ps) and (c > s):
                        return (r['Date'], c, f'MA{exit_ma_days}_cross', last_sl_level, last_sl_date, last_sl_source)

            r = future.iloc[-1]
            return (r['Date'], float(r['Close']), 'FORCED_LAST', last_sl_level, last_sl_date, last_sl_source)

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
        breakouts: list[Dict[str, Any]] = []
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
                return pd.DataFrame(), pd.DataFrame()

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
                return pd.DataFrame(), pd.DataFrame()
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

            breakout_rec = {
                'symbol': sym,
                'signal_tf': cfg.signal_tf,
                'turn_week_date': turn_period_end,
                'turn_type': turn_type,
                'level_type': ('resistance' if turn_type == 'high' else 'support'),
                'turn_price': float(L),
                'breakout_week': breakout_period_end,
                'breakout_direction': side,
                'breakout_type': ('break_above' if side == 'long' else 'break_below'),
                'gap_weeks_from_turn_to_breakout': int(gap_weeks),
                'used_levels_df_signal': bool(use_levels),
                'max_gap_weeks_filter': cfg.max_gap_weeks,
                'passes_gap_filter': True,
                'entry_found': False,
                'entry_date': pd.NaT,
                'entry_price': np.nan,
                'retest_mode': None,
                'trigger_date': pd.NaT,
                'exit_date': pd.NaT,
                'exit_price': np.nan,
                'exit_reason': None,
            }
            if (cfg.max_gap_weeks is not None) and (gap_weeks > int(cfg.max_gap_weeks)):
                breakout_rec['passes_gap_filter'] = False
                breakouts.append(breakout_rec)
                continue

            n_post = int(getattr(cfg, 'post_retest_lookahead_periods', 1))
            window = _days_in_next_period(breakout_idx, n_post) if norm_retest_tf == 'day' else _weeks_in_next_period(breakout_idx, n_post)
            if window is None or window.empty:
                breakout_rec['record_type'] = 'pending_breakout'
                breakout_rec['signal_status'] = 'pending_no_next_retest_window'
                breakout_rec['trigger_date'] = breakout_period_end
                breakouts.append(breakout_rec)
                continue

            entry_mode = str(getattr(cfg, 'entry_mode', 'va_retest') or 'va_retest').strip().lower()
            if entry_mode not in ('no_retest_strict', 'va_retest', 'breakout_body_retest'):
                raise ValueError("entry_mode 必須為 'no_retest_strict' / 'va_retest' / 'breakout_body_retest'")
            L_retest = float(L)
            if entry_mode == 'breakout_body_retest':
                # 使用「突破那根 signal K」的 body 作為回測支撐/壓力：
                # long: min(Open,Close) 當支撐；short: max(Open,Close) 當壓力
                bo = sig.iloc[breakout_idx]
                bo_open = float(bo.get('Open', np.nan))
                bo_close = float(bo.get('Close', np.nan))
                if side == 'long':
                    L_retest = float(min(bo_open, bo_close))
                else:
                    L_retest = float(max(bo_open, bo_close))

            if entry_mode == 'no_retest_strict':
                d0 = window.iloc[0]
                trigger_date = d0['Date']
                entry_date = trigger_date

                # ✅ 突破確認後：下一週第一根K「開盤價」進場
                _op = d0.get('Open', np.nan)
                entry_price = float(_op) if not (pd.isna(_op) or np.isnan(_op)) else float(d0['Close'])

                retest_mode = 'NO_RETEST_NEXT_OPEN_STRICT'
            else:
                entry_date = None
                entry_price = None
                trigger_date = None

                # NEW: include retests found in the previous N periods BEFORE breakout ("pre-retest")
                pre_ok = False
                pre_mode = None
                if (entry_mode == 'va_retest') and getattr(cfg, 'allow_prev_retest_entry', False) and int(getattr(cfg, 'prev_retest_lookback_weeks', 0)) > 0:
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
                                condA_prev = (prev_window['Low'] <= L_retest * tol_up) & (prev_window['Close'] > prev_window['Open']) & (prev_window['Close'] > L_retest)
                            else:
                                condA_prev = (prev_window['High'] >= L_retest * tol_dn) & (prev_window['Close'] < prev_window['Open']) & (prev_window['Close'] < L_retest)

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
                                        if (d1p['Open'] > d1p['Close'] and d1p['Close'] < L_retest) and (d2p['Open'] < d2p['Close'] and d2p['Close'] > L_retest):
                                            pre_ok = True
                                            pre_mode = f'PREV_{N}W_B_two_day'
                                            found_prev = True
                                            break
                                    else:
                                        if (d1p['Open'] < d1p['Close'] and d1p['Close'] > L_retest) and (d2p['Open'] > d2p['Close'] and d2p['Close'] < L_retest):
                                            pre_ok = True
                                            pre_mode = f'PREV_{N}W_B_two_day'
                                            found_prev = True
                                            break
                                if found_prev:
                                    break
                        else:
                            if side == 'long':
                                condW_prev = (prev_window['Low'] <= L_retest * tol_up) & (prev_window['Close'] > prev_window['Open']) & (prev_window['Close'] > L_retest)
                            else:
                                condW_prev = (prev_window['High'] >= L_retest * tol_dn) & (prev_window['Close'] < prev_window['Open']) & (prev_window['Close'] < L_retest)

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
                            condA = (window['Low'] <= L_retest * tol_up) & (window['Close'] > window['Open']) & (window['Close'] > L_retest)
                        else:
                            condA = (window['High'] >= L_retest * tol_dn) & (window['Close'] < window['Open']) & (window['Close'] < L_retest)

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
                                    if (d1['Open'] > d1['Close'] and d1['Close'] < L_retest) and (d2['Open'] < d2['Close'] and d2['Close'] > L_retest):
                                        trigger_date = d2['Date']
                                        entry_date = d2['Date']
                                        entry_price = float(d2['Close'])
                                        retest_mode = 'B_two_day'
                                        found = True
                                        break
                                else:
                                    if (d1['Open'] < d1['Close'] and d1['Close'] > L_retest) and (d2['Open'] > d2['Close'] and d2['Close'] < L_retest):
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
                            condW = (window['Low'] <= L_retest * tol_up) & (window['Close'] > window['Open']) & (window['Close'] > L_retest)
                        else:
                            condW = (window['High'] >= L_retest * tol_dn) & (window['Close'] < window['Open']) & (window['Close'] < L_retest)

                        ok = window[condW]
                        if ok.empty:
                            continue
                        r = ok.iloc[0]
                        trigger_date = r['Date']
                        entry_date = r['Date']
                        entry_price = float(r['Close'])
                        retest_mode = 'W_touch_bounce'
            if entry_date is None or entry_price is None:
                breakouts.append(breakout_rec)
                continue

            breakout_rec['entry_found'] = True
            breakout_rec['entry_date'] = entry_date
            breakout_rec['entry_price'] = float(entry_price)
            breakout_rec['retest_mode'] = retest_mode
            breakout_rec['trigger_date'] = trigger_date

            if entry_mode == 'breakout_body_retest' and retest_mode in ('A_touch_bounce', 'B_two_day', 'W_touch_bounce'):
                retest_mode = f"{retest_mode}_BODY"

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
                # NEW: TP target must be in favorable direction; otherwise search forward boxes for a valid target
                if tp_target is not None and not (isinstance(tp_target, float) and np.isnan(tp_target)):
                    unfavorable = (side == 'long' and float(tp_target) <= float(entry_price)) or (side != 'long' and float(tp_target) >= float(entry_price))
                else:
                    unfavorable = True
                if unfavorable:
                    # find next box whose target is favorable vs entry_price
                    if boxes_df is None or boxes_df.empty:
                        continue
                    bs = boxes_df.sort_values('start_date').reset_index(drop=True).copy()
                    cur_idx = None
                    if tp_box_id is not None and 'box_id' in bs.columns:
                        m = (bs['box_id'] == tp_box_id)
                        if m.any():
                            cur_idx = int(bs.index[m][0])
                    if cur_idx is None:
                        # fallback: last box with start_date <= entry_date
                        m2 = (bs['start_date'] <= pd.to_datetime(entry_date))
                        if m2.any():
                            cur_idx = int(bs.index[m2][-1])
                        else:
                            cur_idx = -1
                    found2 = False
                    for j in range(cur_idx + 1, len(bs)):
                        row = bs.iloc[j].to_dict()
                        _top = row.get('box_top', None)
                        _bot = row.get('box_bottom', None)
                        _tgt = _top if side == 'long' else _bot
                        if _tgt is None:
                            continue
                        try:
                            _tgt_f = float(_tgt)
                        except Exception:
                            continue
                        if np.isnan(_tgt_f):
                            continue
                        if (side == 'long' and _tgt_f > float(entry_price)) or (side != 'long' and _tgt_f < float(entry_price)):
                            # update box info + tp_target
                            tp_box_id = int(row.get('box_id')) if row.get('box_id') is not None else tp_box_id
                            tp_box_top = float(_top) if _top is not None else tp_box_top
                            tp_box_bottom = float(_bot) if _bot is not None else tp_box_bottom
                            tp_target = _tgt_f
                            found2 = True
                            break
                    if not found2:
                        continue
                if tp_target is None or (isinstance(tp_target, float) and (np.isnan(tp_target))):
                    continue
                exit_pack = _exit_by_box_tp(entry_date, side, entry_price, L, float(tp_target))

            if exit_pack is None:
                breakouts.append(breakout_rec)
                if bool(getattr(cfg, "include_open_entries", False)):
                    sl_level, sl_level_date, sl_level_source = _sl_level_for_date(side, entry_date, L)
                    if pd.isna(sl_level_date):
                        sl_level_date = turn_period_end
                    trades.append({
                        'symbol': sym,
                        'entry_mode': entry_mode,
                        'turn_week_date': turn_period_end,
                        'turn_type': turn_type,
                        'turn_price': L,
                        'breakout_week': breakout_period_end,
                        'gap_weeks_from_turn_to_breakout': int(gap_weeks),
                        'retest_tf': norm_retest_tf,
                        'sl_tf': norm_sl_tf,
                        'stop_loss_mode': stop_loss_mode,
                        'sl_level': sl_level,
                        'sl_level_date': sl_level_date,
                        'sl_level_source': sl_level_source,
                        'first_level': sl_level,
                        'first_level_date': sl_level_date,
                        'first_level_source': sl_level_source,
                        'retest_mode': retest_mode,
                        'direction': side,
                        'record_type': 'open_entry',
                        'signal_status': 'open',
                        'signal_date': breakout_period_end,
                        'trigger_date': trigger_date,
                        'entry_date': entry_date,
                        'entry_price': float(entry_price),
                        'exit_mode': exit_mode,
                        'exit_ma_days': (exit_ma_days if exit_mode == 'ma' else None),
                        'tp_pct': (float(cfg.tp_pct) if exit_mode == 'tp_pct' else None),
                        'tp_box_id': tp_box_id,
                        'tp_box_top': tp_box_top,
                        'tp_box_bottom': tp_box_bottom,
                        'tp_target': tp_target,
                        'exit_date': pd.NaT,
                        'exit_price': np.nan,
                        'exit_reason': '',
                        'pnl': np.nan,
                        'pnl_pct': np.nan,
                        'max_drawdown': np.nan,
                        'max_drawdown_hl': np.nan,
                        'dd_vs_support': np.nan,
                        'dd_vs_support_close': np.nan,
                        'win': pd.NA,
                    })
                continue

            exit_date, exit_price, exit_reason, sl_level, sl_level_date, sl_level_source = exit_pack
            if pd.isna(sl_level_date):
                sl_level_date = turn_period_end
            breakout_rec['exit_date'] = exit_date
            breakout_rec['exit_price'] = float(exit_price)
            breakout_rec['exit_reason'] = exit_reason
            breakout_rec['stop_loss_mode'] = stop_loss_mode
            breakout_rec['sl_level'] = sl_level
            breakout_rec['sl_level_date'] = sl_level_date
            breakout_rec['sl_level_source'] = sl_level_source

            # Mode1: strict no-retest entry — 若「進場後」出現回測到原 VA L，則刪除這筆交易
            if entry_mode == 'no_retest_strict':
                window_end = pd.to_datetime(window['Date']).max() if 'window' in locals() and window is not None and len(window)>0 else pd.to_datetime(exit_date)
                cut_end = min(pd.to_datetime(exit_date), window_end)
                w_post = dk[(dk['Date'] > pd.to_datetime(entry_date)) & (dk['Date'] <= cut_end)]
                if not w_post.empty:
                    if side == 'long':
                        post_retest = (w_post['Low'] <= float(L) * tol_up).any()
                    else:
                        post_retest = (w_post['High'] >= float(L) * tol_dn).any()
                    if bool(post_retest):
                        breakouts.append(breakout_rec)
                        continue
            pnl = (exit_price - entry_price) if side == 'long' else (entry_price - exit_price)
            pnl_pct = (pnl / entry_price) * 100.0

            # ✅ 最大回撤（實際價格差 / 點數）
            # max_drawdown: Close-based（以收盤價為標準）
            max_drawdown = _max_drawdown_abs_close(entry_date, exit_date, side, float(entry_price))
            # max_drawdown_hl: High/Low-based（保留對照）
            max_drawdown_hl = _max_drawdown_abs_hl(entry_date, exit_date, side, float(entry_price))

            dd_vs_support = _dd_vs_support_gap(entry_date, exit_date, side, float(L))
            dd_vs_support_close = _dd_vs_support_gap_close(entry_date, exit_date, side, float(L))
            breakouts.append(breakout_rec)
            trades.append({
                'symbol': sym,
                'entry_mode': entry_mode,
                'turn_week_date': turn_period_end,
                'turn_type': turn_type,
                'turn_price': L,
                'breakout_week': breakout_period_end,
                'gap_weeks_from_turn_to_breakout': int(gap_weeks),
                'retest_tf': norm_retest_tf,
                'sl_tf': norm_sl_tf,
                'stop_loss_mode': stop_loss_mode,
                'sl_level': sl_level,
                'sl_level_date': sl_level_date,
                'sl_level_source': sl_level_source,
                'first_level': sl_level,
                'first_level_date': sl_level_date,
                'first_level_source': sl_level_source,
                'retest_mode': retest_mode,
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
        breakouts_df = pd.DataFrame(breakouts)

        if breakouts_df.empty:
            breakouts_df = pd.DataFrame(columns=[
                'symbol', 'signal_tf', 'turn_week_date', 'turn_type', 'level_type',
                'turn_price', 'breakout_week', 'breakout_direction', 'breakout_type',
                'gap_weeks_from_turn_to_breakout', 'used_levels_df_signal', 'max_gap_weeks_filter',
                'passes_gap_filter', 'entry_found', 'entry_date', 'entry_price', 'retest_mode',
                'trigger_date', 'exit_date', 'exit_price', 'exit_reason'
            ])

        if trades_df.empty:
            if cfg.show_summary:
                print(f"[{sym}] No trades generated. (levels: {len(levels_df)})")
            return trades_df, breakouts_df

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

        return trades_df, breakouts_df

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

    def _export_excel(self, path: str, *, trades_df: pd.DataFrame, levels_df: pd.DataFrame, breakouts_df: Optional[pd.DataFrame] = None) -> None:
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
            (breakouts_df if breakouts_df is not None else pd.DataFrame()).to_excel(xw, index=False, sheet_name='breakouts')
            summary_df.to_excel(xw, index=False, sheet_name='summary')



# ============================================================
# Convenience: run ALL entry modes and export ONE Excel
# ============================================================

ALL_ENTRY_MODES: Tuple[EntryMode, ...] = ("no_retest_strict", "va_retest", "breakout_body_retest")

def _summarize_trades_simple(trades_df: pd.DataFrame) -> Dict[str, Any]:
    """Compute simple summary stats. Assumes pnl_pct is in percent units (e.g., 1.2 means 1.2%)."""
    if trades_df is None or trades_df.empty:
        return {
            "trades": 0,
            "win_rate_pct": None,
            "total_return_pct": None,
            "avg_pnl_per_trade_pct": None,
            "profit_factor": None,
            "max_drawdown_pct": None,
            "avg_holding_days": None,
        }

    df = trades_df.copy()
    df["entry_date"] = pd.to_datetime(df["entry_date"])
    df["exit_date"] = pd.to_datetime(df["exit_date"])
    pnl_pct = df["pnl_pct"].astype(float)
    pnl = pnl_pct / 100.0

    win_rate = float((pnl > 0).mean()) if len(pnl) else 0.0

    wins = float(pnl[pnl > 0].sum())
    losses = float((-pnl[pnl < 0]).sum())
    profit_factor = (wins / losses) if losses > 0 else (float("inf") if wins > 0 else None)

    equity = (1.0 + pnl).cumprod()
    peak = equity.cummax()
    dd = (equity / peak) - 1.0
    max_dd = float(dd.min()) if len(dd) else 0.0

    total_return = float(equity.iloc[-1] - 1.0) if len(equity) else 0.0
    avg_hold = float((df["exit_date"] - df["entry_date"]).dt.days.mean())

    return {
        "trades": int(len(df)),
        "win_rate_pct": round(win_rate * 100.0, 2),
        "total_return_pct": round(total_return * 100.0, 2),
        "avg_pnl_per_trade_pct": round(float(pnl_pct.mean()), 3),
        "profit_factor": (round(float(profit_factor), 3) if profit_factor not in (None, float("inf")) else ("inf" if profit_factor == float("inf") else None)),
        "max_drawdown_pct": round(max_dd * 100.0, 2),
        "avg_holding_days": round(avg_hold, 2),
    }

def run_all_entry_modes(
    base_cfg: VABacktestConfig,
    *,
    weekly_csv: str,
    daily_csv: str,
    turns_df: Optional[pd.DataFrame] = None,
    levels_df_in: Optional[pd.DataFrame] = None,
    start_date: str = "2024-01-01",
    end_date: str = "2026-12-31",
    export_excel_path: Optional[str] = None,
) -> Dict[str, Any]:
    """
    Run all entry modes without requiring the caller to set cfg.entry_mode.
    Returns dict with per-mode trades, summaries, and the (last) levels_df.
    Also exports ONE Excel with a Summary sheet + per-mode Trades sheets.
    """
    start_ts = pd.Timestamp(start_date)
    end_ts = pd.Timestamp(end_date)

    per_mode: Dict[str, Any] = {}
    last_levels_df: Optional[pd.DataFrame] = None

    for mode in ALL_ENTRY_MODES:
        cfg = VABacktestConfig(**{**base_cfg.__dict__, "entry_mode": mode})
        strat = VA_strategy(cfg)
        trades_df, levels_df = strat.run(weekly_csv=weekly_csv, daily_csv=daily_csv, turns_df=turns_df, levels_df_in=levels_df_in)
        last_levels_df = levels_df

        if trades_df is not None and not trades_df.empty:
            trades_df = trades_df.copy()
            trades_df["entry_date"] = pd.to_datetime(trades_df["entry_date"])
            trades_df = trades_df[(trades_df["entry_date"] >= start_ts) & (trades_df["entry_date"] <= end_ts)].copy()

        summary = _summarize_trades_simple(trades_df if trades_df is not None else pd.DataFrame())
        per_mode[mode] = {"trades_df": trades_df, "summary": summary}

    # Export ONE Excel (if requested)
    if export_excel_path:
        with pd.ExcelWriter(export_excel_path, engine="openpyxl") as writer:
            summary_rows = []
            for mode in ALL_ENTRY_MODES:
                s = per_mode[mode]["summary"]
                summary_rows.append({"entry_mode": mode, **s})
            pd.DataFrame(summary_rows).to_excel(writer, sheet_name="Summary", index=False)

            for mode in ALL_ENTRY_MODES:
                df = per_mode[mode]["trades_df"]
                if df is not None and "trigger_date" in df.columns:
                    df = df.drop(columns=["trigger_date"])
                sheet = f"Trades_{mode}"
                if df is None or df.empty:
                    pd.DataFrame({"note": [f"No trades for mode {mode} in [{start_date}, {end_date}]"]}).to_excel(writer, sheet_name=sheet, index=False)
                else:
                    cols = list(df.columns)
                    pri = ["symbol","entry_mode","direction","entry_date","entry_price","exit_date","exit_price","pnl","pnl_pct","retest_mode","turn_week_date","turn_type","turn_price","breakout_week"]
                    ordered = [c for c in pri if c in cols] + [c for c in cols if c not in pri]
                    df[ordered].to_excel(writer, sheet_name=sheet, index=False)

    return {"per_mode": per_mode, "levels_df": last_levels_df}




if __name__ == "__main__":
    import argparse
    import os

    p = argparse.ArgumentParser(description="Run VA strategy for each entry_mode separately and export 3 Excel files.")
    p.add_argument("--daily_csv", default="DK.csv", help="Daily OHLCV CSV (DK)")
    p.add_argument("--weekly_csv", default="WK.csv", help="Weekly OHLCV CSV (WK)")
    p.add_argument("--turns_csv", default="W_VA.csv", help="Turns/VA CSV (weekly VA output)")
    p.add_argument("--boxes_csv", default="boxes_out.csv", help="Boxes CSV for exit_mode=box")
    p.add_argument("--start", default="2024-01-01", help="Start date (YYYY-MM-DD) for filtering trades by entry_date")
    p.add_argument("--end", default="2026-12-31", help="End date (YYYY-MM-DD) for filtering trades by entry_date")
    p.add_argument("--export_dir", default=".", help="Directory to write outputs")
    p.add_argument("--export_prefix", default="backtest", help="Output file prefix (3 files will be generated)")
    p.add_argument("--retest_tol", type=float, default=0.01, help="Retest tolerance (fraction). 0.01=1%")
    p.add_argument("--post_retest_lookahead_periods", type=int, default=1, help="Post-breakout lookahead periods for retest")
    p.add_argument("--allow_prev_retest_entry", action="store_true", help="Allow pre-retest entry")
    p.add_argument("--prev_retest_lookback_weeks", type=int, default=2, help="Lookback weeks for pre-retest")
    p.add_argument("--exit_mode", default="box", choices=["tp_pct", "ma", "box"], help="Exit mode")
    p.add_argument("--tp_pct", type=float, default=0.03, help="TP percent for tp_pct exit")
    p.add_argument("--exit_ma_days", type=int, default=20, help="MA days for ma exit")
    p.add_argument("--signal_tf", default="week", choices=["week", "month"], help="Signal timeframe")
    p.add_argument("--retest_tf", default="day", choices=["day", "week"], help="Retest timeframe")
    p.add_argument("--sl_tf", default="week", choices=["day", "week"], help="Stop-loss timeframe")
    p.add_argument("--stop_loss_mode", default="recent_va", choices=["turn_level", "recent_va"], help="Stop-loss level source")
    p.add_argument("--max_gap_weeks", type=int, default=8, help="Max gap weeks for signals (legacy)")
    p.add_argument("--multi_level_breakouts", action="store_true", help="Allow multiple levels per breakout week")
    p.add_argument("--use_levels_df_for_signals", action="store_true", help="Use levels_df for signals (multi-level run)")
    args = p.parse_args()

    export_dir = Path(args.export_dir)
    export_dir.mkdir(parents=True, exist_ok=True)

    # Load turns (VA) once
    turns_df = pd.read_csv(args.turns_csv)

    # Base config (entry_mode will be overridden per mode)
    base_cfg = VABacktestConfig(
        symbol=None,
        tp_pct=float(args.tp_pct),
        retest_tol=float(args.retest_tol),
        entry_mode="va_retest",  # placeholder, overridden
        signal_tf=args.signal_tf,
        retest_tf=args.retest_tf,
        sl_tf=args.sl_tf,
        stop_loss_mode=args.stop_loss_mode,
        post_retest_lookahead_periods=int(args.post_retest_lookahead_periods),
        allow_prev_retest_entry=bool(args.allow_prev_retest_entry),
        prev_retest_lookback_weeks=int(args.prev_retest_lookback_weeks),
        exit_mode=args.exit_mode,
        exit_ma_days=int(args.exit_ma_days),
        boxes_csv=args.boxes_csv,
        max_gap_weeks=int(args.max_gap_weeks),
        multi_level_breakouts=bool(args.multi_level_breakouts),
        use_levels_df_for_signals=bool(args.use_levels_df_for_signals),
        export_excel_path=None,
        show_summary=False,
    )

    # Run all modes (no combined export)
    out = run_all_entry_modes(
        base_cfg,
        weekly_csv=args.weekly_csv,
        daily_csv=args.daily_csv,
        turns_df=turns_df,
        levels_df_in=None,
        start_date=args.start,
        end_date=args.end,
        export_excel_path=None,
    )

    # Write 3 separate files (each contains Summary + Trades sheet)
    for mode in ALL_ENTRY_MODES:
        mode_out = out["per_mode"][mode]
        trades_df = mode_out["trades_df"]
        summary = mode_out["summary"]

        # Print concise summary in terminal
        print(
            f"[{mode}] trades={summary.get('trades', 0)} "
            f"win_rate={summary.get('win_rate', float('nan')):.2f}% "
            f"sum_pnl_pct={summary.get('sum_pnl_pct', float('nan')):.2f}% "
            f"comp_ret_pct={summary.get('comp_ret_pct', float('nan')):.2f}% "
            f"max_dd_pct={summary.get('max_dd_pct', float('nan')):.2f}% "
            f"profit_factor={summary.get('profit_factor', float('nan')):.3f}"
        )

        out_path = export_dir / f"{args.export_prefix}_{mode}_{args.start}_to_{args.end}.xlsx"
        with pd.ExcelWriter(out_path, engine="openpyxl") as writer:
            pd.DataFrame([{"entry_mode": mode, **summary}]).to_excel(writer, sheet_name="Summary", index=False)

            if trades_df is None or trades_df.empty:
                pd.DataFrame({"note": [f"No trades for mode {mode} in [{args.start}, {args.end}]"]}).to_excel(
                    writer, sheet_name="Trades", index=False
                )
            else:
                df = trades_df.copy()
                if "trigger_date" in df.columns:
                    df = df.drop(columns=["trigger_date"])
                # Ensure entry_mode exists
                df["entry_mode"] = mode
                cols = list(df.columns)
                pri = ["symbol","entry_mode","direction","entry_date","entry_price","exit_date","exit_price","pnl","pnl_pct","retest_mode","turn_week_date","turn_type","turn_price","breakout_week"]
                ordered = [c for c in pri if c in cols] + [c for c in cols if c not in pri]
                df[ordered].to_excel(writer, sheet_name="Trades", index=False)

        print(f"  -> wrote {out_path}")
