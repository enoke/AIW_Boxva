from __future__ import annotations

from typing import Any

import pandas as pd


OPTIMIZER_TRADE_COLUMNS = [
    "strategy",
    "product",
    "symbol",
    "actual_product",
    "box_pct",
    "entry_mode",
    "record_type",
    "signal_status",
    "side",
    "direction",
    "entry_date",
    "entry_price",
    "entry_reason",
    "exit_date",
    "exit_price",
    "exit_reason",
    "pnl_pct",
    "pnl_pct_unit",
    "win",
]


def _first_existing(frame: pd.DataFrame, columns: tuple[str, ...]) -> pd.Series:
    for column in columns:
        if column in frame.columns:
            return frame[column]
    return pd.Series([pd.NA] * len(frame), index=frame.index)


def normalize_optimizer_trades(
    strategy: str,
    trades: pd.DataFrame | None,
    *,
    product: str,
    symbol: str,
    box_pct: float,
    entry_mode: str,
    sma_pnl_is_decimal: bool = True,
) -> pd.DataFrame:
    """Normalize V2 trades for compact OPT output and OPT MAX consumption."""
    if trades is None or trades.empty:
        return pd.DataFrame(columns=OPTIMIZER_TRADE_COLUMNS)

    source = trades.copy()
    source.columns = [str(column).strip() for column in source.columns]
    out = source.copy()

    out["strategy"] = str(strategy)
    out["product"] = str(product)
    out["symbol"] = str(symbol)
    out["actual_product"] = str(symbol)
    out["box_pct"] = float(box_pct)
    out["entry_mode"] = str(entry_mode)

    side = (
        _first_existing(source, ("side", "direction", "breakout_direction"))
        .fillna("")
        .astype(str)
        .str.strip()
        .str.lower()
    )
    out["side"] = side
    out["direction"] = side

    for column, candidates in (
        ("entry_date", ("entry_date",)),
        ("exit_date", ("exit_date",)),
    ):
        out[column] = pd.to_datetime(
            _first_existing(source, candidates),
            errors="coerce",
        )
        try:
            out[column] = out[column].dt.tz_localize(None)
        except (AttributeError, TypeError):
            pass

    for column, candidates in (
        ("entry_price", ("entry_price",)),
        ("exit_price", ("exit_price",)),
        ("pnl_pct", ("pnl_pct",)),
    ):
        out[column] = pd.to_numeric(
            _first_existing(source, candidates),
            errors="coerce",
        )

    if str(strategy).strip().upper() == "SMA" and sma_pnl_is_decimal:
        out["pnl_pct_raw"] = out["pnl_pct"]
        out["pnl_pct"] = out["pnl_pct"] * 100.0
    out["pnl_pct_unit"] = "percent"

    out["entry_reason"] = (
        _first_existing(source, ("entry_reason", "retest_mode"))
        .fillna("")
        .astype(str)
    )
    out["exit_reason"] = (
        _first_existing(source, ("exit_reason",)).fillna("").astype(str)
    )

    record_type = (
        _first_existing(source, ("record_type",)).fillna("").astype(str)
    )
    signal_status = (
        _first_existing(source, ("signal_status",)).fillna("").astype(str)
    )
    pending = record_type.str.lower().str.contains(
        "pending", na=False
    ) | signal_status.str.lower().str.contains("pending", na=False)
    valid_entry = out["entry_date"].notna() & out["entry_price"].notna()
    out = out.loc[valid_entry & ~pending].copy()

    if out.empty:
        return pd.DataFrame(columns=OPTIMIZER_TRADE_COLUMNS)

    has_exit = out["exit_date"].notna() & out["exit_price"].notna()
    normalized_record_type = record_type.loc[out.index].str.strip()
    out["record_type"] = normalized_record_type.mask(
        normalized_record_type.eq(""),
        has_exit.map({True: "completed_trade", False: "open_trade"}),
    )
    normalized_status = signal_status.loc[out.index].str.strip()
    out["signal_status"] = normalized_status.mask(
        normalized_status.eq(""),
        has_exit.map({True: "closed", False: "open"}),
    )

    existing_win = _first_existing(source, ("win",)).reindex(out.index)
    if existing_win.notna().any():
        out["win"] = existing_win.astype("boolean")
    else:
        out["win"] = (
            (out["pnl_pct"] > 0)
            .where(out["pnl_pct"].notna(), pd.NA)
            .astype("boolean")
        )

    remaining = [
        column
        for column in out.columns
        if column not in OPTIMIZER_TRADE_COLUMNS
    ]
    return out[OPTIMIZER_TRADE_COLUMNS + remaining].reset_index(drop=True)
