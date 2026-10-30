from __future__ import annotations

from concurrent.futures import ProcessPoolExecutor
import json
from pathlib import Path
import tempfile
import unittest
from unittest import mock

import pandas as pd

from strategy_v2.context import build_strategy_context
from strategy_v2.registry import (
    STRATEGY_SPECS,
    create_strategy_from_file,
    load_strategy_config,
)


BASE_DIR = Path(__file__).resolve().parent


def _process_strategy_type(instance) -> str:
    return type(instance).__name__


class StrategyV2ContractTests(unittest.TestCase):
    def test_registry_builds_all_six_strategies(self) -> None:
        expected = {
            "BOX": "BoxStrategy",
            "BOX_day": "BoxDayStrategy",
            "BOX_reverse": "BoxReverseStrategy",
            "VA": "VAStrategy",
            "MVA": "MVAStrategy",
            "SMA": "SMAStrategy",
        }
        self.assertEqual(set(STRATEGY_SPECS), set(expected))
        for strategy, class_name in expected.items():
            instance, _mapping, _path = create_strategy_from_file(
                BASE_DIR, strategy, "SP"
            )
            self.assertEqual(type(instance).__name__, class_name)

    def test_all_existing_parameter_files_parse(self) -> None:
        parsed = 0
        for strategy, spec in STRATEGY_SPECS.items():
            for path in sorted((BASE_DIR / spec.param_dir).glob("*.txt")):
                config, _mapping, source = load_strategy_config(
                    BASE_DIR, strategy, path.stem
                )
                self.assertIsNotNone(config)
                self.assertEqual(source, path)
                parsed += 1
        self.assertGreater(parsed, 0)

    def test_strategy_is_process_pool_serializable(self) -> None:
        instance, _mapping, _path = create_strategy_from_file(
            BASE_DIR, "MVA", "SP"
        )
        with ProcessPoolExecutor(max_workers=1) as executor:
            class_name = executor.submit(_process_strategy_type, instance).result(
                timeout=30
            )
        self.assertEqual(class_name, "MVAStrategy")

    def test_context_loads_each_period_once_and_optional_periods_may_be_missing(
        self,
    ) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            (root / "stock_data").mkdir()
            (root / "stock_data" / "box_configs.json").write_text(
                json.dumps(
                    {
                        "products": {
                            "TEST": {
                                "symbol": "TEST",
                                "anchor_date": "2020-01-01",
                                "initial_state": "up",
                            }
                        }
                    }
                ),
                encoding="utf-8",
            )
            rows = pd.DataFrame(
                {
                    "Date": pd.date_range("2020-01-01", periods=12, freq="D"),
                    "Open": range(100, 112),
                    "High": range(102, 114),
                    "Low": range(99, 111),
                    "Close": range(101, 113),
                    "Volume": range(1000, 1012),
                }
            )
            for period in ("DK", "WK"):
                folder = root / "data_S" / period
                folder.mkdir(parents=True)
                rows.to_csv(folder / "TEST.csv", index=False)

            with mock.patch(
                "strategy_v2.context.pd.read_csv", wraps=pd.read_csv
            ) as read_csv:
                context = build_strategy_context(
                    base_dir=root,
                    product="TEST",
                    anchor_date="2020-01-01",
                    box_h=5,
                    initial_state="up",
                    box_size_mode="percent",
                )
            self.assertEqual(read_csv.call_count, 2)
            loaded_paths = [Path(call.args[0]).resolve() for call in read_csv.call_args_list]
            self.assertEqual(len(loaded_paths), len(set(loaded_paths)))
            self.assertEqual(len(context.daily), 12)
            self.assertEqual(len(context.weekly), 12)
            self.assertTrue(context.monthly.empty)
            self.assertTrue(context.h4.empty)
            self.assertFalse(context.daily_box_map.empty)
            self.assertFalse(context.weekly_box_map.empty)


if __name__ == "__main__":
    unittest.main()
