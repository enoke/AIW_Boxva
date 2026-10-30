# -*- coding: utf-8 -*-
from dataclasses import dataclass
from typing import Optional, List, Dict, Any
import pandas as pd
import numpy as np

from .contracts import BaseStrategy, StrategyContext, StrategyResult
from .context import context_artifacts


@dataclass
class WeeklyOnlyConfig:
    enable_long: bool = True
    enable_short: bool = True

    weekly_ma_long: int = 5
    weekly_ma_short: int = 5
    lookahead_weeks: int = 1
    signal_tf: str = "week"
    execution_tf: str = "day"
    entry_lookahead_bars_4h: int = 30

    # weekly_cross | weekly_above | all
    entry_selector_long: str = "weekly_cross"
    entry_selector_short: str = "weekly_cross"
    entry_mode: str = ""
    entry_modes: Optional[List[str]] = None

    # for weekly_above mode: daily retest monthly MA entry
    entry_monthly_ma_days_long: int = 20
    entry_monthly_ma_days_short: int = 20
    entry_retest_tol_long: float = 0.0
    entry_retest_tol_short: float = 0.0
    entry_require_close_confirm_long: bool = True
    entry_require_close_confirm_short: bool = True

    # ===== TP strategy =====
    # pct | box | weekly_ma_exit
    tp_mode: str = "pct"
    tp_pct: float = 0.03
    # when tp_mode="box", uses boxes_out_w.csv columns:
    # Date + box_top + box_bottom  (auto-detect some aliases)
    tp_box_buffer: float = 0.0  # e.g. 0.001 = 0.1%

    max_hold_days: int = 20

    # ===== SL strategy =====
    # weekly_ma | weekly_va | monthly_ma
    sl_mode: str = "weekly_va"
    sl_monthly_ma_days: int = 20
    sl_monthly_ma_buffer: float = 0.0
    sl_weekly_va_buffer: float = 0.0

    allow_multiple_entries_same_day: bool = False


def _normalize_entry_mode_name(value: str) -> str:
    s = str(value or "").strip().lower()
    aliases = {
        "weekly_cross": "sma_breakout_no_retest",
        "cross": "sma_breakout_no_retest",
        "breakout": "sma_breakout_no_retest",
        "sma_breakout_no_retest": "sma_breakout_no_retest",
        "weekly_above": "sma_breakout_monthly_retest",
        "monthly_retest": "sma_breakout_monthly_retest",
        "weekly_above_below_then_daily_retest_monthly": "sma_breakout_monthly_retest",
        "sma_breakout_monthly_retest": "sma_breakout_monthly_retest",
    }
    if s == "all":
        return "all"
    if s in aliases:
        return aliases[s]
    raise ValueError(f"Unknown SMA entry mode: {value}")


def _resolve_entry_modes(selector: str):
    s = str(selector).strip().lower()
    if s == "all":
        return ["sma_breakout_no_retest", "sma_breakout_monthly_retest"]
    return [_normalize_entry_mode_name(s)]


def _config_entry_modes(cfg: WeeklyOnlyConfig, side: str) -> list[str]:
    if cfg.entry_modes:
        raw = cfg.entry_modes
    elif str(getattr(cfg, "entry_mode", "") or "").strip():
        raw = [cfg.entry_mode]
    else:
        selector = cfg.entry_selector_long if side == "long" else cfg.entry_selector_short
        raw = _resolve_entry_modes(selector)

    modes: list[str] = []
    for item in raw:
        if str(item).strip().lower() == "all":
            candidates = ["sma_breakout_no_retest", "sma_breakout_monthly_retest"]
        else:
            candidates = [_normalize_entry_mode_name(str(item))]
        for mode in candidates:
            if mode not in modes:
                modes.append(mode)
    return modes


def _normalize_tf(tf: str) -> str:
    s = str(tf or "").strip().lower().replace("-", "").replace("_", "")
    if s in ("week", "weekly", "wk", "w", "週", "周", "週線", "周線"):
        return "week"
    if s in ("day", "daily", "dk", "d", "日", "日線"):
        return "day"
    if s in ("4h", "h4", "4hk", "h4k", "4hour", "4hr", "fourhour", "四小時", "4小時"):
        return "4h"
    raise ValueError(f"Unknown timeframe: {tf}")


normalize_tf = _normalize_tf


def _parse_datetime_series(values: pd.Series) -> pd.Series:
    raw = values.astype(str).str.strip()
    tz_mask = raw.str.contains(r"(?:Z|[+-]\d{2}:?\d{2})$", regex=True, na=False)
    out = pd.Series(pd.NaT, index=values.index, dtype="datetime64[ns]")

    if tz_mask.any():
        parsed_tz = pd.to_datetime(values.loc[tz_mask], errors="coerce")
        try:
            parsed_tz = parsed_tz.dt.tz_localize(None)
        except (AttributeError, TypeError):
            parsed_tz = pd.to_datetime(values.loc[tz_mask], errors="coerce", utc=True).dt.tz_convert("Asia/Taipei").dt.tz_localize(None)
        out.loc[tz_mask] = parsed_tz

    if (~tz_mask).any():
        out.loc[~tz_mask] = pd.to_datetime(values.loc[~tz_mask], errors="coerce")

    return out


def _coerce_datetime_ns(values) -> pd.Series:
    out = pd.to_datetime(values, errors="coerce")
    try:
        out = out.dt.tz_localize(None)
    except (AttributeError, TypeError):
        pass
    return out.astype("datetime64[ns]")


def _load_ohlc(csv_path: str) -> pd.DataFrame:
    df = pd.read_csv(csv_path)
    df.columns = [str(c).strip() for c in df.columns]
    need = {"Date", "Open", "High", "Low", "Close"}
    miss = need - set(df.columns)
    if miss:
        raise ValueError(f"CSV missing required columns: {miss}. Got columns: {list(df.columns)}")

    df["Date"] = _parse_datetime_series(df["Date"])
    for c in ["Open", "High", "Low", "Close"]:
        df[c] = pd.to_numeric(df[c], errors="coerce")
    if "Volume" in df.columns:
        df["Volume"] = pd.to_numeric(df["Volume"], errors="coerce").fillna(0)
    return df.dropna(subset=["Date", "Open", "High", "Low", "Close"]).sort_values("Date").reset_index(drop=True)


def _prepare_signal(df: pd.DataFrame, cfg: WeeklyOnlyConfig) -> pd.DataFrame:
    out = df.copy()
    lw, sw = int(cfg.weekly_ma_long), int(cfg.weekly_ma_short)
    out[f"L_MA{lw}"] = out["Close"].rolling(lw, min_periods=lw).mean()
    out[f"S_MA{sw}"] = out["Close"].rolling(sw, min_periods=sw).mean()
    out["prev_close"] = out["Close"].shift(1)
    out[f"L_prev_MA{lw}"] = out[f"L_MA{lw}"].shift(1)
    out[f"S_prev_MA{sw}"] = out[f"S_MA{sw}"].shift(1)
    return out


def _prepare_execution(df: pd.DataFrame, cfg: WeeklyOnlyConfig) -> pd.DataFrame:
    out = df.copy()
    m = int(cfg.sl_monthly_ma_days)
    out[f"SL_MA{m}"] = out["Close"].rolling(m, min_periods=m).mean()
    ml = int(cfg.entry_monthly_ma_days_long)
    ms = int(cfg.entry_monthly_ma_days_short)
    out[f"ENTRY_MA_L{ml}"] = out["Close"].rolling(ml, min_periods=ml).mean()
    out[f"ENTRY_MA_S{ms}"] = out["Close"].rolling(ms, min_periods=ms).mean()
    return out


def _attach_weekly_ma_exit_levels(exec_df: pd.DataFrame, signal_df: pd.DataFrame, cfg: WeeklyOnlyConfig) -> pd.DataFrame:
    lw = int(cfg.weekly_ma_long)
    sw = int(cfg.weekly_ma_short)
    exec_out = exec_df.copy()
    sig_out = signal_df.copy()
    exec_out["Date"] = _coerce_datetime_ns(exec_out["Date"])
    sig_out["Date"] = _coerce_datetime_ns(sig_out["Date"])

    cols = ["Date"]
    for col in (f"L_MA{lw}", f"S_MA{sw}"):
        if col in sig_out.columns:
            cols.append(col)
    if len(cols) == 1:
        return exec_out

    levels = sig_out[cols].dropna(subset=["Date"]).sort_values("Date")
    levels["WEEKLY_MA_EXIT_DATE"] = levels["Date"]
    out = pd.merge_asof(exec_out.sort_values("Date"), levels, on="Date", direction="backward")
    if f"L_MA{lw}" in out.columns:
        out["WEEKLY_MA_EXIT_LONG"] = pd.to_numeric(out[f"L_MA{lw}"], errors="coerce")
    if f"S_MA{sw}" in out.columns:
        out["WEEKLY_MA_EXIT_SHORT"] = pd.to_numeric(out[f"S_MA{sw}"], errors="coerce")
    return out


def _load_daily(daily_csv: str, cfg: WeeklyOnlyConfig) -> pd.DataFrame:
    return _prepare_execution(_load_ohlc(daily_csv), cfg)


def _load_weekly(weekly_csv: str, cfg: WeeklyOnlyConfig) -> pd.DataFrame:
    return _prepare_signal(_load_ohlc(weekly_csv), cfg)


def _attach_weekly_va(
    wk: pd.DataFrame,
    wva_csv: str | None = None,
    wva_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    out = wk.copy()
    out["Date"] = _coerce_datetime_ns(out["Date"])
    if wva_df is not None:
        wva = wva_df.copy()
    elif wva_csv is not None:
        wva = pd.read_csv(wva_csv)
    else:
        raise ValueError("weekly VA data is required")
    wva.columns = [str(c).strip() for c in wva.columns]
    need = {"type", "turn_date", "value"}
    if not need.issubset(set(wva.columns)):
        raise ValueError("W_VA.csv must contain columns: type, turn_date, value")
    wva["type"] = wva["type"].astype(str).str.strip().str.lower()
    wva["turn_date"] = _coerce_datetime_ns(wva["turn_date"])
    wva["value"] = pd.to_numeric(wva["value"], errors="coerce")
    wva = wva.dropna(subset=["turn_date", "value"]).sort_values("turn_date")

    sup = wva[wva["type"] == "support"][["turn_date", "value"]].rename(
        columns={"turn_date": "Date", "value": "va_support"}
    ).sort_values("Date")
    sup["va_support_date"] = sup["Date"]
    res = wva[wva["type"] == "resistance"][["turn_date", "value"]].rename(
        columns={"turn_date": "Date", "value": "va_resistance"}
    ).sort_values("Date")
    res["va_resistance_date"] = res["Date"]

    out = pd.merge_asof(out.sort_values("Date"), sup, on="Date", direction="backward")
    out = pd.merge_asof(out.sort_values("Date"), res, on="Date", direction="backward")
    return out


def _pick_first_existing(cols, candidates):
    low = {c.lower(): c for c in cols}
    for cand in candidates:
        if cand.lower() in low:
            return low[cand.lower()]
    return None


def _attach_box_levels(
    dk: pd.DataFrame,
    boxes_csv: str | None = None,
    boxes_df: pd.DataFrame | None = None,
) -> pd.DataFrame:
    if boxes_df is not None:
        bx = boxes_df.copy()
    elif boxes_csv is not None:
        bx = pd.read_csv(boxes_csv)
    else:
        raise ValueError("box data is required")
    bx.columns = [str(c).strip() for c in bx.columns]

    date_col = _pick_first_existing(bx.columns, ["Date","date","week_date","signal_week_date","box_date","break_confirm_date","event_end","event_start"])
    top_col  = _pick_first_existing(bx.columns, ["box_top","top","H","high","upper","box_high"])
    bot_col  = _pick_first_existing(bx.columns, ["box_bottom","bottom","L","low","lower","box_low"])

    if date_col is None or top_col is None or bot_col is None:
        raise ValueError("boxes_out_w.csv must contain date + box_top + box_bottom (or alias columns).")

    tmp = bx[[date_col, top_col, bot_col]].copy()
    tmp.columns = ["Date","box_top","box_bottom"]
    tmp["Date"] = _coerce_datetime_ns(tmp["Date"])
    tmp["box_top"] = pd.to_numeric(tmp["box_top"], errors="coerce")
    tmp["box_bottom"] = pd.to_numeric(tmp["box_bottom"], errors="coerce")
    tmp = tmp.dropna(subset=["Date","box_top","box_bottom"]).sort_values("Date").reset_index(drop=True)

    out = dk.copy()
    out["Date"] = _coerce_datetime_ns(out["Date"])
    # for each daily row, take latest known weekly box levels
    out = pd.merge_asof(out.sort_values("Date"), tmp.sort_values("Date"), on="Date", direction="backward")
    return out


def _weekly_cross_up(wk,i,cfg):
    if i<=0: return False
    lw=int(cfg.weekly_ma_long); r=wk.iloc[i]
    vals=[r["Close"],r["prev_close"],r[f"L_MA{lw}"],r[f"L_prev_MA{lw}"]]
    if any(pd.isna(v) for v in vals): return False
    return (r["prev_close"]<=r[f"L_prev_MA{lw}"]) and (r["Close"]>r[f"L_MA{lw}"])


def _weekly_cross_down(wk,i,cfg):
    if i<=0: return False
    sw=int(cfg.weekly_ma_short); r=wk.iloc[i]
    vals=[r["Close"],r["prev_close"],r[f"S_MA{sw}"],r[f"S_prev_MA{sw}"]]
    if any(pd.isna(v) for v in vals): return False
    return (r["prev_close"]>=r[f"S_prev_MA{sw}"]) and (r["Close"]<r[f"S_MA{sw}"])


def _weekly_above_ma(wk,i,weeks):
    if i<0: return False
    m=f"L_MA{weeks}"; r=wk.iloc[i]
    return (m in wk.columns) and pd.notna(r["Close"]) and pd.notna(r[m]) and float(r["Close"])>float(r[m])


def _weekly_below_ma(wk,i,weeks):
    if i<0: return False
    m=f"S_MA{weeks}"; r=wk.iloc[i]
    return (m in wk.columns) and pd.notna(r["Close"]) and pd.notna(r[m]) and float(r["Close"])<float(r[m])


def _daily_window(dk, wk_date, lookahead_weeks):
    return dk[(dk["Date"]>=wk_date) & (dk["Date"]<wk_date+pd.Timedelta(days=7*lookahead_weeks))].copy()


def _execution_window(exec_df: pd.DataFrame, signal_date: pd.Timestamp, cfg: WeeklyOnlyConfig, signal_tf: str, execution_tf: str) -> pd.DataFrame:
    if execution_tf == "4h":
        return exec_df[exec_df["Date"] >= signal_date].head(int(cfg.entry_lookahead_bars_4h)).copy()

    days = 7 * int(cfg.lookahead_weeks) if signal_tf == "week" else int(cfg.lookahead_weeks)
    return exec_df[(exec_df["Date"] >= signal_date) & (exec_df["Date"] < signal_date + pd.Timedelta(days=days))].copy()


def _used_entry_key(entry_date: pd.Timestamp) -> pd.Timestamp:
    return pd.Timestamp(entry_date).normalize()


def _find_retest_entry_in_window(win, side, cfg):
    if win.empty: return None, None
    if side=="long":
        m=int(cfg.entry_monthly_ma_days_long); ma_col=f"ENTRY_MA_L{m}"; tol=float(cfg.entry_retest_tol_long); req=bool(cfg.entry_require_close_confirm_long)
    else:
        m=int(cfg.entry_monthly_ma_days_short); ma_col=f"ENTRY_MA_S{m}"; tol=float(cfg.entry_retest_tol_short); req=bool(cfg.entry_require_close_confirm_short)
    if ma_col not in win.columns: return None, None
    for idx,r in win.iterrows():
        ma=r[ma_col]
        if pd.isna(ma): continue
        ma=float(ma); hi,lo,cl=float(r["High"]),float(r["Low"]),float(r["Close"])
        if side=="long":
            touched=lo<=ma*(1+tol); confirmed=(cl>=ma*(1-tol)) if req else True
            if touched and confirmed: return idx, cl
        else:
            touched=hi>=ma*(1-tol); confirmed=(cl<=ma*(1+tol)) if req else True
            if touched and confirmed: return idx, cl
    return None, None


def _get_tp_price(entry_price: float, side: str, cfg: WeeklyOnlyConfig, row_after_entry: pd.Series):
    if cfg.tp_mode == "weekly_ma_exit":
        return None, "TP_weekly_ma_exit"

    if cfg.tp_mode == "pct":
        return entry_price * (1 + cfg.tp_pct) if side == "long" else entry_price * (1 - cfg.tp_pct), "TP_pct"

    if cfg.tp_mode == "box":
        top = row_after_entry.get("box_top", np.nan)
        bot = row_after_entry.get("box_bottom", np.nan)
        if side == "long":
            if pd.isna(top):
                return None, "TP_box_missing"
            return float(top) * (1 - cfg.tp_box_buffer), "TP_box_top"
        else:
            if pd.isna(bot):
                return None, "TP_box_missing"
            return float(bot) * (1 + cfg.tp_box_buffer), "TP_box_bottom"

    raise ValueError(f"Unknown tp_mode: {cfg.tp_mode}")


def _normalize_sl_mode(value: str) -> str:
    s = str(value or "weekly_ma").strip().lower()
    aliases = {
        "weekly_ma": "weekly_ma",
        "weekly_ma_exit": "weekly_ma",
        "weekly_sma": "weekly_ma",
        "ma": "weekly_ma",
        "weekly_va": "weekly_va",
        "va": "weekly_va",
        "monthly_ma": "monthly_ma",
        "monthly_sma": "monthly_ma",
    }
    if s in aliases:
        return aliases[s]
    raise ValueError(f"Unknown SMA sl_mode: {value}")


normalize_sl_mode = _normalize_sl_mode


def _entry_signal_for_mode(signal_df: pd.DataFrame, i: int, side: str, mode: str, cfg: WeeklyOnlyConfig) -> bool:
    mode = _normalize_entry_mode_name(mode)
    if side == "long":
        if mode == "sma_breakout_no_retest":
            return _weekly_cross_up(signal_df, i, cfg)
        if mode == "sma_breakout_monthly_retest":
            return _weekly_above_ma(signal_df, i, int(cfg.weekly_ma_long))
    else:
        if mode == "sma_breakout_no_retest":
            return _weekly_cross_down(signal_df, i, cfg)
        if mode == "sma_breakout_monthly_retest":
            return _weekly_below_ma(signal_df, i, int(cfg.weekly_ma_short))
    return False


def _stop_check_for_row(row: pd.Series, signal_row: pd.Series | None, side: str, cfg: WeeklyOnlyConfig):
    mode = _normalize_sl_mode(cfg.sl_mode)
    close = float(row["Close"])
    level = np.nan
    level_date = pd.NaT
    source = mode
    label = mode

    if mode == "weekly_ma":
        col = "WEEKLY_MA_EXIT_LONG" if side == "long" else "WEEKLY_MA_EXIT_SHORT"
        level = row[col] if col in row.index else np.nan
        level_date = row.get("WEEKLY_MA_EXIT_DATE", pd.NaT)
        label = "weekly_ma_exit"
    elif mode == "weekly_va":
        if signal_row is not None:
            col = "va_support" if side == "long" else "va_resistance"
            date_col = "va_support_date" if side == "long" else "va_resistance_date"
            level = signal_row[col] if col in signal_row.index else np.nan
            level_date = signal_row.get(date_col, signal_row.get("Date", pd.NaT))
            if pd.notna(level):
                buffer = float(cfg.sl_weekly_va_buffer)
                level = float(level) * (1 - buffer if side == "long" else 1 + buffer)
    elif mode == "monthly_ma":
        col = f"SL_MA{int(cfg.sl_monthly_ma_days)}"
        level = row[col] if col in row.index else np.nan
        level_date = row.get("Date", pd.NaT)
        if pd.notna(level):
            buffer = float(cfg.sl_monthly_ma_buffer)
            level = float(level) * (1 - buffer if side == "long" else 1 + buffer)

    if pd.isna(level):
        return False, None, label, np.nan, source, pd.NaT

    level = float(level)
    hit = close < level if side == "long" else close > level
    return hit, close if hit else None, label, level, source, level_date


def _simulate_trade(exec_df: pd.DataFrame, signal_df: pd.DataFrame, entry_idx: int, signal_date: pd.Timestamp, side: str, cfg: WeeklyOnlyConfig, signal_tf: str, execution_tf: str):
    e = exec_df.iloc[entry_idx]
    entry_date = e["Date"]
    entry = float(e["Close"])

    tp, tp_reason = _get_tp_price(entry, side, cfg, e)
    signal_match = signal_df[signal_df["Date"] == signal_date]
    signal_row = None if signal_match.empty else signal_match.iloc[0]

    va = None
    if _normalize_sl_mode(cfg.sl_mode) == "weekly_va" and signal_row is not None:
        col = "va_support" if side == "long" else "va_resistance"
        if col in signal_row.index and pd.notna(signal_row[col]):
            va = float(signal_row[col])

    last = min(len(exec_df) - 1, entry_idx + int(cfg.max_hold_days))
    exd = exp = reason = None
    exit_sl_level = np.nan
    exit_sl_source = ""
    exit_sl_date = pd.NaT
    last_sl_level = np.nan
    last_sl_source = ""
    last_sl_date = pd.NaT

    for j in range(entry_idx + 1, last + 1):
        r = exec_df.iloc[j]
        hi, lo = float(r["High"]), float(r["Low"])
        d = r["Date"]
        hit_sl, slp, sl_label, sl_level, sl_source, sl_date = _stop_check_for_row(r, signal_row, side, cfg)
        if pd.notna(sl_level):
            last_sl_level = sl_level
            last_sl_source = sl_source
            last_sl_date = sl_date

        if tp is None:
            hit_tp = False
        else:
            hit_tp = (hi >= tp) if side == "long" else (lo <= tp)

        if hit_sl and hit_tp:
            exit_pnl = (slp / entry - 1) if side == "long" else (entry / slp - 1)
            exit_kind = "TP" if exit_pnl >= 0 else "SL"
            exd, exp, reason = d, slp, f"{exit_kind}_{sl_label}&{tp_reason}_same_bar_stop_first"
            exit_sl_level, exit_sl_source, exit_sl_date = sl_level, sl_source, sl_date
            break
        if hit_sl:
            exit_pnl = (slp / entry - 1) if side == "long" else (entry / slp - 1)
            exit_kind = "TP" if exit_pnl >= 0 else "SL"
            exd, exp, reason = d, slp, f"{exit_kind}_{sl_label}"
            exit_sl_level, exit_sl_source, exit_sl_date = sl_level, sl_source, sl_date
            break
        if hit_tp:
            exd, exp, reason = d, tp, tp_reason
            break

    if exd is None:
        r = exec_df.iloc[last]
        exd, exp, reason = r["Date"], float(r["Close"]), "TIME"

    out_sl_level = exit_sl_level if pd.notna(exit_sl_level) else last_sl_level
    out_sl_source = exit_sl_source or last_sl_source
    out_sl_date = exit_sl_date if pd.notna(exit_sl_date) else last_sl_date
    pnl = (exp / entry - 1) if side == "long" else (entry / exp - 1)
    return {
        "side": side,
        "entry_date": entry_date,
        "entry_price": entry,
        "exit_date": exd,
        "exit_price": exp,
        "exit_reason": reason,
        "pnl_pct": pnl,
        "signal_week_date": signal_date,
        "signal_date": signal_date,
        "va_level": va,
        "tp_mode": cfg.tp_mode,
        "tp_price": tp,
        "signal_tf": signal_tf,
        "execution_tf": execution_tf,
        "entry_lookahead_bars_used": int(cfg.entry_lookahead_bars_4h) if execution_tf == "4h" else np.nan,
        "stop_loss_mode": _normalize_sl_mode(cfg.sl_mode),
        "sl_level": out_sl_level,
        "sl_level_source": out_sl_source,
        "sl_level_date": out_sl_date,
    }


def backtest_weekly_only(
    daily_csv,
    weekly_csv,
    cfg,
    wva_csv=None,
    boxes_csv=None,
    h4_csv=None,
    *,
    daily_df=None,
    weekly_df=None,
    h4_df=None,
    wva_df=None,
    boxes_df=None,
):
    signal_tf = _normalize_tf(getattr(cfg, "signal_tf", "week"))
    execution_tf = _normalize_tf(getattr(cfg, "execution_tf", "day"))

    if signal_tf == "week":
        signal_df = _prepare_signal(
            weekly_df.copy() if weekly_df is not None else _load_ohlc(weekly_csv), cfg
        )
    elif signal_tf == "day":
        signal_df = _prepare_signal(
            daily_df.copy() if daily_df is not None else _load_ohlc(daily_csv), cfg
        )
    else:
        raise ValueError("SMA signal_tf supports 'week' or 'day'. Use execution_tf='4h' for 4HK execution.")

    if execution_tf == "day":
        exec_df = _prepare_execution(
            daily_df.copy() if daily_df is not None else _load_ohlc(daily_csv), cfg
        )
    elif execution_tf == "4h":
        if h4_csv is None and h4_df is None:
            raise ValueError("execution_tf='4h' requires h4_csv.")
        exec_df = _prepare_execution(
            h4_df.copy() if h4_df is not None else _load_ohlc(h4_csv), cfg
        )
    else:
        raise ValueError("SMA execution_tf supports 'day' or '4h'.")

    if signal_df.empty or exec_df.empty:
        return pd.DataFrame()

    cfg.sl_mode = _normalize_sl_mode(cfg.sl_mode)
    if cfg.sl_mode == "weekly_va":
        if wva_csv is None and wva_df is None:
            raise ValueError("sl_mode='weekly_va' requires wva_csv.")
        signal_df = _attach_weekly_va(signal_df, wva_csv, wva_df)

    if cfg.tp_mode=="box":
        if boxes_csv is None and boxes_df is None:
            raise ValueError("tp_mode='box' requires boxes_csv.")
        exec_df = _attach_box_levels(exec_df, boxes_csv, boxes_df)

    if execution_tf == "4h":
        signal_df = signal_df[signal_df["Date"] >= exec_df["Date"].min()].reset_index(drop=True)
        if signal_df.empty:
            return pd.DataFrame()

    exec_df = _attach_weekly_ma_exit_levels(exec_df, signal_df, cfg)

    long_modes=_config_entry_modes(cfg, "long"); short_modes=_config_entry_modes(cfg, "short")
    trades=[]; used=set()

    for i in range(1,len(signal_df)):
        signal_date=signal_df.iloc[i]["Date"]

        if cfg.enable_long:
            for mode in long_modes:
                sig=_entry_signal_for_mode(signal_df, i, "long", mode, cfg)
                if not sig: continue
                win=_execution_window(exec_df,signal_date,cfg,signal_tf,execution_tf)
                if win.empty: continue
                entry_idx = win.index[0] if mode=="sma_breakout_no_retest" else _find_retest_entry_in_window(win,"long",cfg)[0]
                if entry_idx is None: continue
                ed=exec_df.loc[entry_idx,"Date"]
                used_key = _used_entry_key(ed)
                if (not cfg.allow_multiple_entries_same_day) and (used_key in used): continue
                t=_simulate_trade(exec_df,signal_df,entry_idx,signal_date,"long",cfg,signal_tf,execution_tf)
                t["entry_mode"]=mode; trades.append(t); used.add(used_key)

        if cfg.enable_short:
            for mode in short_modes:
                sig=_entry_signal_for_mode(signal_df, i, "short", mode, cfg)
                if not sig: continue
                win=_execution_window(exec_df,signal_date,cfg,signal_tf,execution_tf)
                if win.empty: continue
                entry_idx = win.index[0] if mode=="sma_breakout_no_retest" else _find_retest_entry_in_window(win,"short",cfg)[0]
                if entry_idx is None: continue
                ed=exec_df.loc[entry_idx,"Date"]
                used_key = _used_entry_key(ed)
                if (not cfg.allow_multiple_entries_same_day) and (used_key in used): continue
                t=_simulate_trade(exec_df,signal_df,entry_idx,signal_date,"short",cfg,signal_tf,execution_tf)
                t["entry_mode"]=mode; trades.append(t); used.add(used_key)

    out=pd.DataFrame(trades)
    return out.sort_values("entry_date").reset_index(drop=True) if not out.empty else out


def summarize(trades):
    if trades.empty:
        base=pd.DataFrame([{"total_trades":0,"win_rate":np.nan,"avg_pnl_pct":np.nan,"sum_pnl_pct":np.nan,
                            "long_trades":0,"short_trades":0,"start_entry_date":pd.NaT,"end_entry_date":pd.NaT}])
        by_mode=pd.DataFrame(columns=["entry_mode","trades","win_rate","avg_pnl_pct","sum_pnl_pct"])
        return base, by_mode

    by=trades.groupby("entry_mode").agg(
        trades=("pnl_pct","size"),
        win_rate=("pnl_pct",lambda s:(s>0).mean()),
        avg_pnl_pct=("pnl_pct","mean"),
        sum_pnl_pct=("pnl_pct","sum")
    ).reset_index()

    base=pd.DataFrame([{"total_trades":len(trades),"win_rate":(trades["pnl_pct"]>0).mean(),
                        "avg_pnl_pct":trades["pnl_pct"].mean(),"sum_pnl_pct":trades["pnl_pct"].sum(),
                        "long_trades":int((trades["side"]=="long").sum()),
                        "short_trades":int((trades["side"]=="short").sum()),
                        "start_entry_date":trades["entry_date"].min(),"end_entry_date":trades["entry_date"].max()}])
    return base, by


SMAConfig = WeeklyOnlyConfig


class SMAStrategy(BaseStrategy):
    def __init__(self, config: WeeklyOnlyConfig) -> None:
        self.config = config

    def run(self, context: StrategyContext) -> StrategyResult:
        boxes = pd.DataFrame(
            [item.__dict__ if hasattr(item, "__dict__") else dict(item) for item in context.daily_boxes]
        )
        trades = backtest_weekly_only(
            str(context.paths.daily_csv),
            str(context.paths.weekly_csv),
            self.config,
            h4_csv=str(context.paths.h4_csv) if context.paths.h4_csv else None,
            daily_df=context.daily,
            weekly_df=context.weekly,
            h4_df=context.h4,
            wva_df=context.weekly_turns,
            boxes_df=boxes,
        )
        return StrategyResult(
            trades=trades,
            artifacts=context_artifacts(context),
            diagnostics={"strategy": "SMA", "product": context.product},
        )
