from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pandas as pd

from Box.Box_generator import BoxEngine
from Box.VA_detector import TurnDetector, TurnDetectorConfig

from .contracts import StrategyContext, StrategyDataPaths


PERIOD_DIRS = {
    "daily": "DK",
    "weekly": "WK",
    "monthly": "MK",
    "h4": "H4K",
}


def load_ohlcv(path: Path | None, *, required: bool) -> pd.DataFrame:
    if path is None or not path.exists():
        if required:
            raise FileNotFoundError(f"Missing OHLCV CSV: {path}")
        return pd.DataFrame()

    frame = pd.read_csv(path)
    frame.columns = [str(column).strip() for column in frame.columns]
    required_columns = {"Date", "Open", "High", "Low", "Close"}
    missing = required_columns - set(frame.columns)
    if missing:
        raise ValueError(f"{path} missing OHLC columns: {sorted(missing)}")

    frame = frame.copy()
    frame["Date"] = pd.to_datetime(frame["Date"], errors="coerce")
    for column in ("Open", "High", "Low", "Close", "Volume"):
        if column in frame.columns:
            frame[column] = pd.to_numeric(frame[column], errors="coerce")
    return (
        frame.dropna(subset=["Date", "Open", "High", "Low", "Close"])
        .sort_values("Date")
        .drop_duplicates("Date", keep="last")
        .reset_index(drop=True)
    )


def _box_input(frame: pd.DataFrame) -> pd.DataFrame:
    data = frame[["Date", "Open", "High", "Low", "Close"]].copy()
    data = (
        data.sort_values("Date")
        .groupby("Date", as_index=False)
        .agg(
            Open=("Open", "first"),
            High=("High", "max"),
            Low=("Low", "min"),
            Close=("Close", "last"),
        )
    )
    return data.set_index("Date")


def _boxes_to_frame(boxes: list[Any]) -> pd.DataFrame:
    return pd.DataFrame(
        [item.__dict__ if hasattr(item, "__dict__") else dict(item) for item in boxes]
    )


def build_breakout_summary(
    weekly_turns: pd.DataFrame,
    weekly: pd.DataFrame,
    *,
    max_gap_weeks: int | None = None,
    only_broken: bool = True,
) -> pd.DataFrame:
    columns = [
        "turn_date",
        "level_type",
        "level_price",
        "breakout_week",
        "breakout_close",
        "breakout_type",
        "breakout_direction",
        "bars_from_turn_to_breakout",
        "gap_weeks_from_turn_to_breakout",
        "still_valid",
        "passes_gap_filter",
    ]
    if weekly_turns.empty or weekly.empty:
        return pd.DataFrame(columns=columns)

    turns = weekly_turns.copy()
    turns["turn_date"] = pd.to_datetime(turns["turn_date"], errors="coerce")
    turns["type"] = turns["type"].astype(str).str.strip().str.lower()
    turns["value"] = pd.to_numeric(turns["value"], errors="coerce")
    turns = turns[turns["type"].isin(["support", "resistance"])]
    turns = turns.dropna(subset=["turn_date", "value"]).sort_values("turn_date")

    wk = weekly[["Date", "Open", "High", "Low", "Close"]].copy()
    wk["Date"] = pd.to_datetime(wk["Date"], errors="coerce")
    wk = wk.dropna(subset=["Date", "Close"]).sort_values("Date").reset_index(drop=True)
    index_by_date = {pd.Timestamp(value): index for index, value in enumerate(wk["Date"])}

    rows: list[dict[str, Any]] = []
    for turn in turns.itertuples(index=False):
        turn_date = pd.Timestamp(turn.turn_date)
        level_type = str(turn.type)
        level_price = float(turn.value)
        future = wk[wk["Date"] > turn_date]
        if level_type == "resistance":
            hits = future[future["Close"] > level_price]
            breakout_type = "close_above_resistance"
            direction = "long"
        else:
            hits = future[future["Close"] < level_price]
            breakout_type = "close_below_support"
            direction = "short"

        breakout_week = pd.NaT
        breakout_close = float("nan")
        bars = float("nan")
        if not hits.empty:
            first = hits.iloc[0]
            breakout_week = pd.Timestamp(first["Date"])
            breakout_close = float(first["Close"])
            turn_index = index_by_date.get(turn_date)
            breakout_index = index_by_date.get(breakout_week)
            if turn_index is not None and breakout_index is not None:
                bars = int(breakout_index - turn_index)
            else:
                bars = int((breakout_week - turn_date).days // 7)

        passes_gap = True
        if max_gap_weeks is not None and pd.notna(bars):
            passes_gap = int(bars) <= int(max_gap_weeks)
        rows.append(
            {
                "turn_date": turn_date,
                "level_type": level_type,
                "level_price": level_price,
                "breakout_week": breakout_week,
                "breakout_close": breakout_close,
                "breakout_type": breakout_type if pd.notna(breakout_week) else None,
                "breakout_direction": direction if pd.notna(breakout_week) else None,
                "bars_from_turn_to_breakout": bars,
                "gap_weeks_from_turn_to_breakout": bars,
                "still_valid": pd.isna(breakout_week),
                "passes_gap_filter": passes_gap,
            }
        )

    result = pd.DataFrame(rows, columns=columns)
    if only_broken and not result.empty:
        result = result[result["breakout_week"].notna()]
    return result.sort_values(
        ["breakout_week", "turn_date", "level_type"], na_position="last"
    ).reset_index(drop=True)


def resolve_product_paths(base_dir: str | Path, product: str) -> tuple[str, StrategyDataPaths]:
    root = Path(base_dir).resolve()
    config_path = root / "stock_data" / "box_configs.json"
    with config_path.open("r", encoding="utf-8") as handle:
        payload = json.load(handle)
    products = payload.get("products", payload)
    if product not in products:
        raise KeyError(f"Product {product!r} not found in {config_path}")
    symbol = str(products[product].get("symbol", "")).strip()
    if not symbol:
        raise ValueError(f"Product {product!r} has no symbol in {config_path}")
    return symbol, StrategyDataPaths(
        daily_csv=root / "data_S" / PERIOD_DIRS["daily"] / f"{symbol}.csv",
        weekly_csv=root / "data_S" / PERIOD_DIRS["weekly"] / f"{symbol}.csv",
        monthly_csv=root / "data_S" / PERIOD_DIRS["monthly"] / f"{symbol}.csv",
        h4_csv=root / "data_S" / PERIOD_DIRS["h4"] / f"{symbol}.csv",
    )


def _filter_data_end(
    frame: pd.DataFrame,
    data_end: Any = None,
) -> pd.DataFrame:
    if frame.empty or data_end is None:
        return frame
    end_ts = pd.to_datetime(data_end, errors="coerce")
    if pd.isna(end_ts):
        raise ValueError(f"Invalid strategy context data_end: {data_end!r}")
    if getattr(end_ts, "tzinfo", None) is not None:
        end_ts = end_ts.tz_localize(None)
    return frame.loc[frame["Date"] <= pd.Timestamp(end_ts)].reset_index(drop=True)


def build_strategy_context_from_paths(
    *,
    product: str,
    symbol: str,
    paths: StrategyDataPaths,
    anchor_date: str,
    box_h: float | str,
    initial_state: str,
    box_size_mode: str = "percent",
    max_gap_weeks: int | None = None,
    data_end: Any = None,
) -> StrategyContext:
    daily = _filter_data_end(
        load_ohlcv(paths.daily_csv, required=True),
        data_end,
    )
    weekly = _filter_data_end(
        load_ohlcv(paths.weekly_csv, required=True),
        data_end,
    )
    monthly = _filter_data_end(
        load_ohlcv(paths.monthly_csv, required=False),
        data_end,
    )
    h4 = _filter_data_end(
        load_ohlcv(paths.h4_csv, required=False),
        data_end,
    )
    if daily.empty:
        raise ValueError(f"No daily data on or before {data_end}: {paths.daily_csv}")
    if weekly.empty:
        raise ValueError(f"No weekly data on or before {data_end}: {paths.weekly_csv}")

    daily_engine = BoxEngine(
        anchor_date=anchor_date,
        box_h=box_h,
        initial_state=initial_state,
        box_size_mode=box_size_mode,
    )
    weekly_engine = BoxEngine(
        anchor_date=anchor_date,
        box_h=box_h,
        initial_state=initial_state,
        box_size_mode=box_size_mode,
    )
    daily_boxes, daily_map = daily_engine.build(_box_input(daily))
    weekly_boxes, weekly_map = weekly_engine.build(_box_input(weekly))

    detector = TurnDetector(TurnDetectorConfig(value_scheme="classic"))
    daily_turns = detector.detect_from_df(daily, tf_name="day")
    weekly_turns = detector.detect_from_df(weekly, tf_name="week")
    all_turns = pd.concat([daily_turns, weekly_turns], ignore_index=True)
    breakout_summary = build_breakout_summary(
        weekly_turns,
        weekly,
        max_gap_weeks=max_gap_weeks,
        only_broken=True,
    )

    return StrategyContext(
        product=product,
        symbol=symbol,
        paths=paths,
        daily=daily,
        weekly=weekly,
        monthly=monthly,
        h4=h4,
        daily_boxes=daily_boxes,
        weekly_boxes=weekly_boxes,
        daily_box_map=daily_map,
        weekly_box_map=weekly_map,
        daily_turns=daily_turns,
        weekly_turns=weekly_turns,
        all_turns=all_turns,
        breakout_summary=breakout_summary,
    )


def build_strategy_context(
    *,
    base_dir: str | Path,
    product: str,
    anchor_date: str,
    box_h: float | str,
    initial_state: str,
    box_size_mode: str = "percent",
    max_gap_weeks: int | None = None,
) -> StrategyContext:
    symbol, paths = resolve_product_paths(base_dir, product)
    return build_strategy_context_from_paths(
        product=product,
        symbol=symbol,
        paths=paths,
        anchor_date=anchor_date,
        box_h=box_h,
        initial_state=initial_state,
        box_size_mode=box_size_mode,
        max_gap_weeks=max_gap_weeks,
    )


def context_artifacts(context: StrategyContext) -> dict[str, pd.DataFrame]:
    return {
        "boxes_out": _boxes_to_frame(context.daily_boxes),
        "boxes_out_w": _boxes_to_frame(context.weekly_boxes),
        "daily_with_boxes": context.daily_box_map.copy(),
        "D_VA": context.daily_turns.copy(),
        "W_VA": context.weekly_turns.copy(),
    }
