from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pandas as pd


@dataclass(frozen=True)
class StrategyDataPaths:
    daily_csv: Path
    weekly_csv: Path
    monthly_csv: Path | None = None
    h4_csv: Path | None = None


@dataclass
class StrategyContext:
    product: str
    symbol: str
    paths: StrategyDataPaths
    daily: pd.DataFrame
    weekly: pd.DataFrame
    monthly: pd.DataFrame
    h4: pd.DataFrame
    daily_boxes: list[Any]
    weekly_boxes: list[Any]
    daily_box_map: pd.DataFrame
    weekly_box_map: pd.DataFrame
    daily_turns: pd.DataFrame
    weekly_turns: pd.DataFrame
    all_turns: pd.DataFrame
    breakout_summary: pd.DataFrame = field(default_factory=pd.DataFrame)


@dataclass
class StrategyResult:
    trades: pd.DataFrame = field(default_factory=pd.DataFrame)
    pending_signals: pd.DataFrame = field(default_factory=pd.DataFrame)
    levels: pd.DataFrame = field(default_factory=pd.DataFrame)
    artifacts: dict[str, pd.DataFrame] = field(default_factory=dict)
    diagnostics: dict[str, Any] = field(default_factory=dict)


class BaseStrategy(ABC):
    @abstractmethod
    def run(self, context: StrategyContext) -> StrategyResult:
        raise NotImplementedError
