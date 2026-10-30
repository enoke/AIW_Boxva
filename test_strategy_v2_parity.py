from __future__ import annotations

import json
from pathlib import Path
import tempfile
import unittest

from strategy_v2.comparison import (
    compare_trade_frames,
    run_legacy_strategy,
    run_v2_strategy,
)
from strategy_v2.context import build_strategy_context
from strategy_v2.registry import STRATEGY_SPECS, load_config_mapping


BASE_DIR = Path(__file__).resolve().parent


class StrategyV2ParityTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        path = BASE_DIR / "stock_data" / "box_configs.json"
        with path.open("r", encoding="utf-8") as handle:
            payload = json.load(handle)
        cls.product_config = payload.get("products", payload)["SP"]

    def test_all_sp_entry_modes_match_legacy(self) -> None:
        failures: list[str] = []
        with tempfile.TemporaryDirectory() as raw:
            output_root = Path(raw)
            for strategy, spec in STRATEGY_SPECS.items():
                mapping, _path = load_config_mapping(BASE_DIR, strategy, "SP")
                context = build_strategy_context(
                    base_dir=BASE_DIR,
                    product="SP",
                    anchor_date=str(self.product_config["anchor_date"]),
                    box_h=mapping.get("box_h", self.product_config.get("box_h")),
                    initial_state=str(self.product_config["initial_state"]),
                    box_size_mode=str(
                        mapping.get(
                            "box_size_mode",
                            self.product_config.get("box_size_mode", "percent"),
                        )
                    ),
                    max_gap_weeks=8,
                )
                for entry_mode in spec.entry_modes:
                    case_dir = output_root / strategy / entry_mode
                    legacy = run_legacy_strategy(
                        strategy,
                        mapping,
                        context,
                        entry_mode=entry_mode,
                        work_dir=case_dir,
                    )
                    v2 = run_v2_strategy(
                        strategy,
                        mapping,
                        context,
                        entry_mode=entry_mode,
                    )
                    summary, differences = compare_trade_frames(legacy, v2)
                    if not summary["equal"]:
                        sample = differences.head(5).to_dict("records")
                        failures.append(
                            f"{strategy}/{entry_mode}: "
                            f"{summary['difference_count']} differences; {sample}"
                        )
        self.assertEqual(failures, [])

    def test_comparator_reports_value_difference(self) -> None:
        import pandas as pd

        legacy = pd.DataFrame(
            [{"entry_date": "2026-01-01", "entry_price": 100.0}]
        )
        v2 = pd.DataFrame(
            [{"entry_date": "2026-01-01", "entry_price": 101.0}]
        )
        summary, differences = compare_trade_frames(legacy, v2)
        self.assertFalse(summary["equal"])
        self.assertEqual(differences.iloc[0]["column"], "entry_price")


if __name__ == "__main__":
    unittest.main()
