from __future__ import annotations

from dataclasses import fields
import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

import entry_modes as em
from Box import BoxDay_strategy as legacy_box_day
from Box import BoxVA_strategy_boxloop as legacy_box
from Box import Box_reverse_strategy as legacy_box_reverse
from MVA.MVA_strategy import MVABacktestConfig as LegacyMVAConfig
from MVA.MVA_strategy import MVA_strategy as LegacyMVAStrategy
from SMA import SMA_strategy as legacy_sma
from VA.VA_strategy_breakout import (
    BreakoutSummaryBacktestConfig as LegacyVAConfig,
)
from VA.VA_strategy_breakout import BreakoutSummaryBacktester as LegacyVAStrategy

from .contracts import StrategyContext
from .registry import create_strategy, strategy_spec


DATE_HINTS = ("date", "time", "week")
SORT_COLUMNS = (
    "entry_date",
    "exit_date",
    "signal_date",
    "breakout_week",
    "box_id",
    "side",
    "direction",
)


def _boxes_frame(boxes: list[Any]) -> pd.DataFrame:
    return pd.DataFrame(
        [item.__dict__ if hasattr(item, "__dict__") else dict(item) for item in boxes]
    )


def _write_legacy_artifacts(context: StrategyContext, work_dir: Path) -> dict[str, Path]:
    work_dir.mkdir(parents=True, exist_ok=True)
    paths = {
        "daily_boxes": work_dir / "boxes_out.csv",
        "weekly_boxes": work_dir / "boxes_out_w.csv",
        "daily_turns": work_dir / "D_VA.csv",
        "weekly_turns": work_dir / "W_VA.csv",
        "trades": work_dir / "legacy_runtime_trades.csv",
    }
    _boxes_frame(context.daily_boxes).to_csv(
        paths["daily_boxes"], index=False, encoding="utf-8-sig"
    )
    _boxes_frame(context.weekly_boxes).to_csv(
        paths["weekly_boxes"], index=False, encoding="utf-8-sig"
    )
    context.daily_turns.to_csv(paths["daily_turns"], index=False, encoding="utf-8-sig")
    context.weekly_turns.to_csv(
        paths["weekly_turns"], index=False, encoding="utf-8-sig"
    )
    return paths


def _filtered_config(config_type: type[Any], mapping: dict[str, Any]) -> dict[str, Any]:
    accepted = {item.name for item in fields(config_type)}
    return {key: value for key, value in mapping.items() if key in accepted}


def run_legacy_strategy(
    strategy: str,
    mapping: dict[str, Any],
    context: StrategyContext,
    *,
    entry_mode: str,
    work_dir: Path,
) -> pd.DataFrame:
    name = strategy_spec(strategy).name
    cfg = em.apply_entry_mode_config(name, mapping, entry_mode)
    artifacts = _write_legacy_artifacts(context, work_dir)

    if name == "BOX":
        cfg = dict(cfg)
        cfg.pop("entry_mode", None)
        cfg.pop("box_h", None)
        cfg.pop("box_size_mode", None)
        cfg["out_trades_path"] = str(artifacts["trades"])
        return legacy_box.backtest_box_va_retest_strategy_runtime(
            daily_csv=str(context.paths.daily_csv),
            boxes=context.weekly_boxes,
            weekly_turns=context.weekly_turns,
            daily_turns=context.daily_turns,
            **cfg,
        )

    if name == "BOX_day":
        cfg = dict(cfg)
        cfg.pop("enabled", None)
        cfg.pop("box_h", None)
        cfg.pop("box_size_mode", None)
        cfg["out_trades_path"] = str(artifacts["trades"])
        return legacy_box_day.backtest_box_day_va_retest_strategy_runtime(
            daily_csv=str(context.paths.daily_csv),
            boxes=context.daily_boxes,
            daily_turns=context.daily_turns,
            **cfg,
        )

    if name == "BOX_reverse":
        cfg = dict(cfg)
        cfg.pop("enabled", None)
        cfg.pop("box_h", None)
        cfg.pop("box_size_mode", None)
        cfg["out_trades_path"] = str(artifacts["trades"])
        return legacy_box_reverse.backtest_box_reverse_strategy_runtime(
            daily_csv=str(context.paths.daily_csv),
            boxes=context.weekly_boxes,
            weekly_turns=context.weekly_turns,
            daily_turns=context.daily_turns,
            **cfg,
        )

    if name == "VA":
        cfg = dict(cfg)
        cfg["symbol"] = context.symbol
        legacy_cfg = LegacyVAConfig(**_filtered_config(LegacyVAConfig, cfg))
        boxes_path = (
            artifacts["weekly_boxes"]
            if str(legacy_cfg.box_tf).strip().lower() == "week"
            else artifacts["daily_boxes"]
        )
        return LegacyVAStrategy(legacy_cfg).run(
            breakouts_summary=context.breakout_summary,
            daily_csv=str(context.paths.daily_csv),
            weekly_csv=str(context.paths.weekly_csv),
            boxes_csv=str(boxes_path),
        )

    if name == "MVA":
        cfg = dict(cfg)
        cfg["symbol"] = context.symbol
        cfg["boxes_day_csv"] = str(artifacts["daily_boxes"])
        cfg["boxes_csv"] = str(artifacts["daily_boxes"])
        cfg["monthly_csv"] = (
            str(context.paths.monthly_csv)
            if context.paths.monthly_csv and context.paths.monthly_csv.exists()
            else None
        )
        legacy_cfg = LegacyMVAConfig(**_filtered_config(LegacyMVAConfig, cfg))
        return LegacyMVAStrategy(legacy_cfg).run(
            daily_csv=str(context.paths.daily_csv),
            monthly_csv=legacy_cfg.monthly_csv,
            daily_turns=context.daily_turns,
        )

    if name == "SMA":
        legacy_cfg = legacy_sma.WeeklyOnlyConfig(
            **_filtered_config(legacy_sma.WeeklyOnlyConfig, cfg)
        )
        execution_tf = legacy_sma.normalize_tf(legacy_cfg.execution_tf)
        return legacy_sma.backtest_weekly_only(
            str(context.paths.daily_csv),
            str(context.paths.weekly_csv),
            legacy_cfg,
            str(artifacts["weekly_turns"]),
            str(artifacts["daily_boxes"]),
            h4_csv=(
                str(context.paths.h4_csv)
                if execution_tf == "4h" and context.paths.h4_csv
                else None
            ),
        )

    raise ValueError(f"Unsupported legacy strategy: {name}")


def run_v2_strategy(
    strategy: str,
    mapping: dict[str, Any],
    context: StrategyContext,
    *,
    entry_mode: str,
) -> pd.DataFrame:
    instance = create_strategy(
        strategy,
        mapping,
        entry_mode=entry_mode,
        source=f"{context.product}:{strategy}",
    )
    return instance.run(context).trades


def canonicalize_trades(frame: pd.DataFrame) -> pd.DataFrame:
    if frame is None:
        return pd.DataFrame()
    result = frame.copy()
    result.columns = [str(column).strip() for column in result.columns]
    for column in result.columns:
        if any(hint in column.lower() for hint in DATE_HINTS):
            parsed = pd.to_datetime(result[column], errors="coerce")
            if parsed.notna().any():
                try:
                    parsed = parsed.dt.tz_localize(None)
                except (AttributeError, TypeError):
                    parsed = pd.to_datetime(
                        result[column], errors="coerce", utc=True
                    ).dt.tz_convert("Asia/Taipei").dt.tz_localize(None)
                result[column] = parsed.dt.strftime("%Y-%m-%d %H:%M:%S.%f")
                result.loc[parsed.isna(), column] = pd.NA
    sort_columns = [column for column in SORT_COLUMNS if column in result.columns]
    if sort_columns:
        result = result.sort_values(sort_columns, na_position="last")
    return result.reset_index(drop=True)


def compare_trade_frames(
    legacy: pd.DataFrame,
    v2: pd.DataFrame,
    *,
    atol: float = 1e-10,
) -> tuple[dict[str, Any], pd.DataFrame]:
    left = canonicalize_trades(legacy)
    right = canonicalize_trades(v2)
    left_columns = list(left.columns)
    right_columns = list(right.columns)
    common_columns = [column for column in left_columns if column in right_columns]
    differences: list[dict[str, Any]] = []

    for column in sorted(set(left_columns) - set(right_columns)):
        differences.append(
            {"row": None, "column": column, "legacy": "present", "v2": "missing", "reason": "column"}
        )
    for column in sorted(set(right_columns) - set(left_columns)):
        differences.append(
            {"row": None, "column": column, "legacy": "missing", "v2": "present", "reason": "column"}
        )

    row_count = max(len(left), len(right))
    for row_index in range(row_count):
        if row_index >= len(left) or row_index >= len(right):
            differences.append(
                {
                    "row": row_index,
                    "column": "*",
                    "legacy": "present" if row_index < len(left) else "missing",
                    "v2": "present" if row_index < len(right) else "missing",
                    "reason": "row",
                }
            )
            continue
        for column in common_columns:
            legacy_value = left.at[row_index, column]
            v2_value = right.at[row_index, column]
            if pd.isna(legacy_value) and pd.isna(v2_value):
                continue
            numeric_left = pd.to_numeric(pd.Series([legacy_value]), errors="coerce").iloc[0]
            numeric_right = pd.to_numeric(pd.Series([v2_value]), errors="coerce").iloc[0]
            if pd.notna(numeric_left) and pd.notna(numeric_right):
                equal = bool(np.isclose(float(numeric_left), float(numeric_right), atol=atol, rtol=0.0))
            else:
                equal = str(legacy_value) == str(v2_value)
            if not equal:
                differences.append(
                    {
                        "row": row_index,
                        "column": column,
                        "legacy": legacy_value,
                        "v2": v2_value,
                        "reason": "value",
                    }
                )

    diff_frame = pd.DataFrame(
        differences, columns=["row", "column", "legacy", "v2", "reason"]
    )
    summary = {
        "equal": bool(diff_frame.empty),
        "legacy_rows": int(len(left)),
        "v2_rows": int(len(right)),
        "legacy_columns": left_columns,
        "v2_columns": right_columns,
        "difference_count": int(len(diff_frame)),
        "numeric_atol": float(atol),
    }
    return summary, diff_frame


def write_comparison_result(
    output_dir: Path,
    *,
    legacy: pd.DataFrame,
    v2: pd.DataFrame,
    summary: dict[str, Any],
    differences: pd.DataFrame,
) -> None:
    output_dir.mkdir(parents=True, exist_ok=True)
    canonicalize_trades(legacy).to_csv(
        output_dir / "legacy_trades.csv", index=False, encoding="utf-8-sig"
    )
    canonicalize_trades(v2).to_csv(
        output_dir / "v2_trades.csv", index=False, encoding="utf-8-sig"
    )
    differences.to_csv(
        output_dir / "differences.csv", index=False, encoding="utf-8-sig"
    )
    with (output_dir / "comparison_summary.json").open("w", encoding="utf-8") as handle:
        json.dump(summary, handle, ensure_ascii=False, indent=2, default=str)
