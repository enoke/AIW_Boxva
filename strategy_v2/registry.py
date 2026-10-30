from __future__ import annotations

from dataclasses import dataclass, fields
import json
from pathlib import Path
from typing import Any, TypeVar

import entry_modes as em

from .box_day_strategy import BoxDayConfig, BoxDayStrategy
from .box_reverse_strategy import BoxReverseConfig, BoxReverseStrategy
from .box_strategy import BoxConfig, BoxStrategy
from .contracts import BaseStrategy
from .mva_strategy import MVABacktestConfig, MVAStrategy
from .sma_strategy import SMAStrategy, WeeklyOnlyConfig
from .va_strategy import BreakoutSummaryBacktestConfig, VAStrategy


ConfigT = TypeVar("ConfigT")


@dataclass(frozen=True)
class StrategySpec:
    name: str
    param_dir: str
    config_type: type[Any]
    strategy_type: type[BaseStrategy]
    entry_modes: tuple[str, ...]


STRATEGY_SPECS: dict[str, StrategySpec] = {
    "BOX": StrategySpec(
        "BOX", "BoxVA_para", BoxConfig, BoxStrategy, em.ENTRY_MODE_VALUES["BOX"]
    ),
    "BOX_day": StrategySpec(
        "BOX_day",
        "BoxDay_para",
        BoxDayConfig,
        BoxDayStrategy,
        em.ENTRY_MODE_VALUES["BOX_day"],
    ),
    "BOX_reverse": StrategySpec(
        "BOX_reverse",
        "BoxReverse_para",
        BoxReverseConfig,
        BoxReverseStrategy,
        em.ENTRY_MODE_VALUES["BOX_reverse"],
    ),
    "VA": StrategySpec(
        "VA",
        "VA_para",
        BreakoutSummaryBacktestConfig,
        VAStrategy,
        em.ENTRY_MODE_VALUES["VA"],
    ),
    "MVA": StrategySpec(
        "MVA",
        "MVA_para",
        MVABacktestConfig,
        MVAStrategy,
        em.ENTRY_MODE_VALUES["MVA"],
    ),
    "SMA": StrategySpec(
        "SMA",
        "SMA_para",
        WeeklyOnlyConfig,
        SMAStrategy,
        em.ENTRY_MODE_VALUES["SMA"],
    ),
}


STRATEGY_ALIASES = {
    "box": "BOX",
    "box_day": "BOX_day",
    "boxday": "BOX_day",
    "box_reverse": "BOX_reverse",
    "boxreverse": "BOX_reverse",
    "va": "VA",
    "mva": "MVA",
    "sma": "SMA",
}


COMPATIBILITY_FIELDS = {
    "enabled",
    "box_h",
    "box_size_mode",
    "boxes_csv",
    "entry_modes",
    "multi_level_breakouts",
    "use_levels_df_for_signals",
}


def normalize_strategy_name(value: str) -> str:
    raw = str(value).strip()
    if raw in STRATEGY_SPECS:
        return raw
    normalized = STRATEGY_ALIASES.get(raw.lower().replace("-", "_"))
    if normalized is None:
        raise ValueError(
            f"Unsupported strategy {value!r}; choose one of {', '.join(STRATEGY_SPECS)}"
        )
    return normalized


def strategy_spec(value: str) -> StrategySpec:
    return STRATEGY_SPECS[normalize_strategy_name(value)]


def load_config_mapping(
    base_dir: str | Path,
    strategy: str,
    product: str,
) -> tuple[dict[str, Any], Path]:
    spec = strategy_spec(strategy)
    path = Path(base_dir).resolve() / spec.param_dir / f"{product}.txt"
    if not path.exists():
        raise FileNotFoundError(f"Missing {spec.name} parameter file: {path}")
    with path.open("r", encoding="utf-8-sig") as handle:
        value = json.load(handle)
    if not isinstance(value, dict):
        raise ValueError(f"{path} must contain a JSON object")
    return value, path


def config_from_mapping(
    strategy: str,
    mapping: dict[str, Any],
    *,
    entry_mode: str | None = None,
    source: str | Path = "<mapping>",
) -> Any:
    spec = strategy_spec(strategy)
    normalized = dict(mapping)
    if entry_mode is not None:
        normalized = em.apply_entry_mode_config(spec.name, normalized, entry_mode)

    accepted = {item.name for item in fields(spec.config_type)}
    ignored = COMPATIBILITY_FIELDS | {"entry_mode"}
    if "entry_mode" in accepted:
        ignored.discard("entry_mode")
    unknown = sorted(set(normalized) - accepted - ignored)
    if unknown:
        raise ValueError(
            f"{source} has unsupported {spec.name} parameters: {', '.join(unknown)}"
        )
    values = {key: value for key, value in normalized.items() if key in accepted}
    return spec.config_type(**values)


def load_strategy_config(
    base_dir: str | Path,
    strategy: str,
    product: str,
    *,
    entry_mode: str | None = None,
) -> tuple[Any, dict[str, Any], Path]:
    mapping, path = load_config_mapping(base_dir, strategy, product)
    config = config_from_mapping(
        strategy,
        mapping,
        entry_mode=entry_mode,
        source=path,
    )
    return config, mapping, path


def create_strategy(
    strategy: str,
    mapping: dict[str, Any],
    *,
    entry_mode: str | None = None,
    source: str | Path = "<mapping>",
) -> BaseStrategy:
    spec = strategy_spec(strategy)
    config = config_from_mapping(
        spec.name,
        mapping,
        entry_mode=entry_mode,
        source=source,
    )
    return spec.strategy_type(config)


def create_strategy_from_file(
    base_dir: str | Path,
    strategy: str,
    product: str,
    *,
    entry_mode: str | None = None,
) -> tuple[BaseStrategy, dict[str, Any], Path]:
    config, mapping, path = load_strategy_config(
        base_dir,
        strategy,
        product,
        entry_mode=entry_mode,
    )
    spec = strategy_spec(strategy)
    return spec.strategy_type(config), mapping, path
