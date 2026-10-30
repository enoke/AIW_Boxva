from __future__ import annotations

from copy import deepcopy
from typing import Any


ENTRY_MODE_VALUES: dict[str, tuple[str, ...]] = {
    "VA": ("retest", "breakout", "new_extreme_breakout_else_retest"),
    "MVA": ("monthly_breakout_daily_dva_retest", "daily_dva_test_monthly_va", "monthly_breakout_no_retest"),
    "BOX_day": ("dva_retest", "box_edge_retest", "breakout_no_retest"),
    "BOX": ("box_breakout_no_retest", "box_daily_retest", "box_prev_or_daily_retest"),
    "BOX_reverse": ("reverse_daily_retest", "reverse_breakout_no_retest"),
    "SMA": ("sma_breakout_no_retest", "sma_breakout_monthly_retest"),
}
ENTRY_MODE_CHOICES: dict[str, tuple[str, ...]] = {
    strategy: ("All", *values) for strategy, values in ENTRY_MODE_VALUES.items()
}

ENTRY_MODE_ALIASES: dict[str, dict[str, str]] = {
    "VA": {
        "retest": "retest",
        "va_retest": "retest",
        "breakout": "breakout",
        "no_retest": "breakout",
        "no_retest_strict": "breakout",
        "strict": "breakout",
        "new_high_breakout_else_retest": "new_extreme_breakout_else_retest",
        "new_extreme_breakout_else_retest": "new_extreme_breakout_else_retest",
    },
    "MVA": {
        "monthly_breakout_daily_dva_retest": "monthly_breakout_daily_dva_retest",
        "month_breakout": "monthly_breakout_daily_dva_retest",
        "monthly_breakout": "monthly_breakout_daily_dva_retest",
        "breakout_dva_retest": "monthly_breakout_daily_dva_retest",
        "daily_dva_test_monthly_va": "daily_dva_test_monthly_va",
        "dva_test_mva": "daily_dva_test_monthly_va",
        "daily_test": "daily_dva_test_monthly_va",
        "monthly_breakout_no_retest": "monthly_breakout_no_retest",
        "mva_breakout": "monthly_breakout_no_retest",
        "monthly_no_retest": "monthly_breakout_no_retest",
        "breakout_no_retest": "monthly_breakout_no_retest",
        "no_retest": "monthly_breakout_no_retest",
    },
    "BOX_day": {
        "dva": "dva_retest",
        "va": "dva_retest",
        "dva_retest": "dva_retest",
        "box": "box_edge_retest",
        "edge": "box_edge_retest",
        "box_edge": "box_edge_retest",
        "box_edge_retest": "box_edge_retest",
        "no_retest": "breakout_no_retest",
        "breakout": "breakout_no_retest",
        "box_breakout": "breakout_no_retest",
        "breakout_no_retest": "breakout_no_retest",
    },
    "BOX": {
        "breakout": "box_breakout_no_retest",
        "no_retest": "box_breakout_no_retest",
        "box_breakout": "box_breakout_no_retest",
        "box_breakout_no_retest": "box_breakout_no_retest",
        "daily_retest": "box_daily_retest",
        "box_daily_retest": "box_daily_retest",
        "retest": "box_daily_retest",
        "prev_or_daily_retest": "box_prev_or_daily_retest",
        "box_prev_or_daily_retest": "box_prev_or_daily_retest",
        "prev_retest": "box_prev_or_daily_retest",
    },
    "BOX_reverse": {
        "reverse_daily_retest": "reverse_daily_retest",
        "daily_retest": "reverse_daily_retest",
        "retest": "reverse_daily_retest",
        "reverse_breakout_no_retest": "reverse_breakout_no_retest",
        "breakout_no_retest": "reverse_breakout_no_retest",
        "breakout": "reverse_breakout_no_retest",
        "no_retest": "reverse_breakout_no_retest",
    },
    "SMA": {
        "weekly_cross": "sma_breakout_no_retest",
        "cross": "sma_breakout_no_retest",
        "breakout": "sma_breakout_no_retest",
        "no_retest": "sma_breakout_no_retest",
        "sma_breakout_no_retest": "sma_breakout_no_retest",
        "weekly_above": "sma_breakout_monthly_retest",
        "monthly_retest": "sma_breakout_monthly_retest",
        "weekly_above_below_then_daily_retest_monthly": "sma_breakout_monthly_retest",
        "sma_breakout_monthly_retest": "sma_breakout_monthly_retest",
    },
}

VA_ENGINE_ENTRY_MODE = {
    "retest": "retest",
    "breakout": "breakout",
    "new_extreme_breakout_else_retest": "new_extreme_breakout_else_retest",
}


def entry_mode_values(strategy: str) -> tuple[str, ...]:
    return ENTRY_MODE_VALUES.get(str(strategy).strip(), ())


def entry_mode_choices(strategy: str, *, include_all: bool = False) -> list[str]:
    values = list(entry_mode_values(strategy))
    return (["All"] + values) if include_all and values else values


def strategy_supports_entry_mode(strategy: str, entry_mode: Any) -> bool:
    raw = str(entry_mode or "").strip()
    if not raw or raw.lower() == "all":
        return True
    try:
        normalize_entry_mode(strategy, raw, allow_all=False)
    except ValueError:
        return False
    return True


def default_entry_mode(strategy: str) -> str:
    values = entry_mode_values(strategy)
    return values[0] if values else ""


def normalize_entry_mode(strategy: str, value: Any, *, allow_all: bool = False) -> str:
    strategy = str(strategy).strip()
    raw = str(value or "").strip()
    if allow_all and (not raw or raw.lower() == "all"):
        return "All"
    if not raw:
        return default_entry_mode(strategy)

    normalized = ENTRY_MODE_ALIASES.get(strategy, {}).get(raw.lower(), raw)
    if normalized not in entry_mode_values(strategy):
        choices = ", ".join((("All",) if allow_all else ()) + entry_mode_values(strategy))
        raise ValueError(f"Unsupported {strategy} entry mode {raw!r}. Choose one of: {choices}.")
    return normalized


def normalize_entry_modes(strategy: str, value: Any = None, *, allow_all: bool = True) -> list[str]:
    strategy = str(strategy).strip()
    values = list(entry_mode_values(strategy))
    if not values:
        return [""]
    if value is None:
        return values
    if isinstance(value, str):
        raw_values = [part.strip() for part in value.split(",") if part.strip()]
    else:
        raw_values = [str(part).strip() for part in value if str(part).strip()]
    if allow_all and (not raw_values or any(part.lower() == "all" for part in raw_values)):
        return values

    modes: list[str] = []
    for raw in raw_values:
        mode = normalize_entry_mode(strategy, raw, allow_all=False)
        if mode not in modes:
            modes.append(mode)
    return modes


def config_entry_mode(strategy: str, cfg: dict[str, Any] | None) -> str:
    cfg = cfg or {}
    if strategy == "VA":
        modes = cfg.get("entry_modes")
        if isinstance(modes, list) and modes:
            return normalize_entry_mode(strategy, modes[0])
    if strategy == "MVA":
        modes = cfg.get("entry_modes")
        if isinstance(modes, list) and modes:
            return normalize_entry_mode(strategy, modes[0])
    if strategy == "SMA":
        modes = cfg.get("entry_modes")
        if isinstance(modes, list) and modes:
            return normalize_entry_mode(strategy, modes[0])
        selector = cfg.get("entry_selector_long") or cfg.get("entry_selector_short")
        if selector:
            return normalize_entry_mode(strategy, selector)
    return normalize_entry_mode(strategy, cfg.get("entry_mode", ""))


def apply_entry_mode_config(strategy: str, cfg: dict[str, Any], entry_mode: str) -> dict[str, Any]:
    out = deepcopy(cfg)
    mode = normalize_entry_mode(strategy, entry_mode)
    if strategy == "VA":
        out["entry_modes"] = [mode]
        out["entry_mode"] = VA_ENGINE_ENTRY_MODE[mode]
    elif strategy == "MVA":
        out["entry_modes"] = [mode]
        out["entry_mode"] = mode
    elif strategy == "BOX_day":
        out["entry_mode"] = mode
    elif strategy == "BOX":
        out["entry_mode"] = mode
        require_retest = mode in ("box_daily_retest", "box_prev_or_daily_retest")
        out["box_entry_rules"] = {
            key: {"enable_entry": True, "require_retest": require_retest}
            for key in ("up", "down", "reverse_up", "reverse_down")
        }
        out["allow_prev_retest_entry"] = mode == "box_prev_or_daily_retest"
    elif strategy == "BOX_reverse":
        out["entry_mode"] = mode
    elif strategy == "SMA":
        out["entry_mode"] = mode
        out["entry_modes"] = [mode]
        out["entry_selector_long"] = mode
        out["entry_selector_short"] = mode
    return out
