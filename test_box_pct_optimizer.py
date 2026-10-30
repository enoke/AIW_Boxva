from __future__ import annotations

import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock

import pandas as pd

from BOX_OPT import box_pct_optimizer as bpo
from strategy_v2.contracts import StrategyResult
from strategy_v2.trade_normalization import (
    OPTIMIZER_TRADE_COLUMNS,
    normalize_optimizer_trades,
)


def _case(
    root: Path,
    *,
    strategy: str = "BOX",
    entry_mode: str = "mode_a",
    pct: float = 5.0,
    engine: str = "v2",
) -> dict:
    return bpo.build_optimizer_case(
        product="TEST",
        cfg={
            "symbol": "TEST=F",
            "anchor_date": "2020-01-01",
            "initial_state": "up",
        },
        pct=pct,
        output_root=root,
        runs_dir=root / strategy / "TEST" / "runs",
        logs_dir=root / strategy / "TEST",
        strategy=strategy,
        box_anchor_mode="manual",
        box_anchor_date="2020-01-01",
        config_anchor_date="2020-01-01",
        entry_mode=entry_mode,
        engine=engine,
    )


def _trade(pnl_pct: float = 2.5) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "entry_date": "2026-01-01",
                "entry_price": 100.0,
                "exit_date": "2026-01-02",
                "exit_price": 102.5,
                "direction": "long",
                "pnl_pct": pnl_pct,
            }
        ]
    )


class OptimizerTradeNormalizationTests(unittest.TestCase):
    def test_sma_decimal_pnl_is_converted_to_percent(self) -> None:
        result = normalize_optimizer_trades(
            "SMA",
            _trade(0.025),
            product="SP",
            symbol="ES=F",
            box_pct=5.0,
            entry_mode="sma_breakout_no_retest",
        )
        self.assertAlmostEqual(float(result.iloc[0]["pnl_pct"]), 2.5)
        self.assertEqual(result.iloc[0]["pnl_pct_unit"], "percent")

    def test_pending_rows_are_not_written_to_optimizer_trades(self) -> None:
        frame = pd.concat(
            [
                _trade(),
                pd.DataFrame(
                    [
                        {
                            "record_type": "pending_breakout",
                            "signal_status": "pending",
                            "entry_date": "2026-01-03",
                            "entry_price": 103.0,
                        }
                    ]
                ),
            ],
            ignore_index=True,
        )
        result = normalize_optimizer_trades(
            "BOX",
            frame,
            product="SP",
            symbol="ES=F",
            box_pct=5.0,
            entry_mode="retest",
        )
        self.assertEqual(len(result), 1)
        self.assertEqual(result.iloc[0]["record_type"], "completed_trade")


class V2OptimizerCaseTests(unittest.TestCase):
    def test_context_is_built_once_for_all_entry_modes_in_pct_group(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            cases = [
                _case(root, entry_mode="mode_a"),
                _case(root, entry_mode="mode_b"),
            ]
            instances = []
            for pnl in (1.0, -0.5):
                instance = mock.Mock()
                instance.run.return_value = StrategyResult(trades=_trade(pnl))
                instances.append(instance)

            with (
                mock.patch(
                    "BOX_OPT.box_pct_optimizer.load_config_mapping",
                    return_value=({}, Path("BoxVA_para/TEST.txt")),
                ),
                mock.patch(
                    "BOX_OPT.box_pct_optimizer.build_strategy_context",
                    return_value=SimpleNamespace(symbol="TEST=F"),
                ) as build_context,
                mock.patch(
                    "BOX_OPT.box_pct_optimizer.create_strategy",
                    side_effect=instances,
                ) as create_strategy,
            ):
                results = bpo.run_v2_optimizer_case_group(cases)

            self.assertEqual(len(results), 2)
            build_context.assert_called_once()
            self.assertEqual(create_strategy.call_count, 2)
            for case, result in zip(cases, results):
                self.assertEqual(result["row"]["status"], "ok")
                output_dir = Path(case["boxed_output_dir"])
                self.assertEqual(
                    {path.name for path in output_dir.iterdir()},
                    {"all_symbols_trades.csv", "case_summary.json"},
                )
                summary = json.loads(
                    (output_dir / "case_summary.json").read_text(encoding="utf-8")
                )
                self.assertEqual(summary["engine"], "v2")

    def test_empty_success_writes_header_only_trade_file(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            case = _case(Path(raw))
            instance = mock.Mock()
            instance.run.return_value = StrategyResult()
            with (
                mock.patch(
                    "BOX_OPT.box_pct_optimizer.load_config_mapping",
                    return_value=({}, Path("BoxVA_para/TEST.txt")),
                ),
                mock.patch(
                    "BOX_OPT.box_pct_optimizer.build_strategy_context",
                    return_value=SimpleNamespace(symbol="TEST=F"),
                ),
                mock.patch(
                    "BOX_OPT.box_pct_optimizer.create_strategy",
                    return_value=instance,
                ),
            ):
                result = bpo.run_v2_optimizer_case_group([case])[0]

            trades = pd.read_csv(
                Path(case["boxed_output_dir"]) / "all_symbols_trades.csv"
            )
            self.assertTrue(trades.empty)
            self.assertEqual(list(trades.columns), OPTIMIZER_TRADE_COLUMNS)
            self.assertEqual(result["row"]["status"], "ok")

    def test_failed_case_only_writes_summary_and_error_log(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            case = _case(Path(raw))
            with mock.patch(
                "BOX_OPT.box_pct_optimizer.load_config_mapping",
                side_effect=RuntimeError("config failed"),
            ):
                result = bpo.run_v2_optimizer_case_group([case])[0]

            output_dir = Path(case["boxed_output_dir"])
            self.assertEqual(result["row"]["status"], "failed")
            self.assertEqual(
                {path.name for path in output_dir.iterdir()},
                {"case_summary.json", "error.log"},
            )
            self.assertIn(
                "config failed",
                (output_dir / "error.log").read_text(encoding="utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
