from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest
from unittest import mock

import pandas as pd

import strategy_overlay as so
from strategy_v2.context import build_strategy_context_from_paths
from strategy_v2.contracts import StrategyDataPaths, StrategyResult
from strategy_v2.va_strategy import BreakoutSummaryBacktestConfig, VAStrategy


def _ohlcv(dates: list[str]) -> pd.DataFrame:
    count = len(dates)
    return pd.DataFrame(
        {
            "Date": pd.to_datetime(dates),
            "Open": [100.0 + index for index in range(count)],
            "High": [102.0 + index for index in range(count)],
            "Low": [99.0 + index for index in range(count)],
            "Close": [101.0 + index for index in range(count)],
            "Volume": [1000 + index for index in range(count)],
        }
    )


class StrategyOverlayV2Tests(unittest.TestCase):
    def test_engine_is_part_of_cache_key(self) -> None:
        common = dict(
            product="SP",
            actual_product="ES=F",
            anchor_date="2020-01-01",
            box_h="5",
            box_size_mode="percent",
            initial_state="up",
        )
        legacy = so.make_overlay_cache_key(
            **common,
            engine=so.STRATEGY_ENGINE_LEGACY,
        )
        v2 = so.make_overlay_cache_key(
            **common,
            engine=so.STRATEGY_ENGINE_V2,
        )
        self.assertNotEqual(legacy, v2)
        self.assertEqual(v2[:2], ("engine", so.STRATEGY_ENGINE_V2))

    def test_context_from_paths_applies_data_end_to_every_period(self) -> None:
        with tempfile.TemporaryDirectory() as raw:
            root = Path(raw)
            dates = ["2026-01-01", "2026-01-02", "2026-01-03"]
            paths = {}
            for period in ("daily", "weekly", "monthly", "h4"):
                path = root / f"{period}.csv"
                _ohlcv(dates).to_csv(path, index=False)
                paths[period] = path
            context = build_strategy_context_from_paths(
                product="TEST",
                symbol="TEST",
                paths=StrategyDataPaths(
                    daily_csv=paths["daily"],
                    weekly_csv=paths["weekly"],
                    monthly_csv=paths["monthly"],
                    h4_csv=paths["h4"],
                ),
                anchor_date="2026-01-01",
                box_h=5,
                initial_state="up",
                data_end="2026-01-02",
            )
            for frame in (
                context.daily,
                context.weekly,
                context.monthly,
                context.h4,
            ):
                self.assertEqual(len(frame), 2)
                self.assertEqual(frame["Date"].max(), pd.Timestamp("2026-01-02"))

    def test_v2_runner_merges_pending_only_when_requested(self) -> None:
        instance = mock.Mock()
        instance.run.return_value = StrategyResult(
            trades=pd.DataFrame(
                [{"entry_date": "2026-01-01", "entry_price": 100.0}]
            ),
            pending_signals=pd.DataFrame(
                [{"record_type": "pending_breakout", "signal_date": "2026-01-02"}]
            ),
        )
        context = SimpleNamespace(product="SP")
        with mock.patch("strategy_overlay.create_strategy", return_value=instance):
            without_pending = so._run_v2_strategy(
                "VA",
                context,
                "SP",
                {},
                include_pending_signals=False,
            )
            with_pending = so._run_v2_strategy(
                "VA",
                context,
                "SP",
                {},
                include_pending_signals=True,
            )
        self.assertEqual(len(without_pending), 1)
        self.assertEqual(len(with_pending), 2)

    def test_normalize_trades_coalesces_side_per_row(self) -> None:
        trades = pd.DataFrame(
            [
                {
                    "side": pd.NA,
                    "direction": "long",
                    "breakout_direction": "short",
                    "entry_date": "2026-08-25",
                    "entry_price": 100.0,
                },
                {
                    "side": "",
                    "direction": " short ",
                    "breakout_direction": "long",
                    "entry_date": "2026-08-26",
                    "entry_price": 100.0,
                },
                {
                    "side": pd.NA,
                    "direction": pd.NA,
                    "breakout_direction": "LONG",
                    "entry_date": "2026-08-27",
                    "entry_price": 100.0,
                },
                {
                    "side": "nan",
                    "direction": "none",
                    "breakout_direction": "<NA>",
                    "entry_date": "2026-08-28",
                    "entry_price": 100.0,
                },
            ]
        )

        normalized = so._normalize_trades("VA", trades)

        self.assertEqual(normalized["side"].tolist(), ["long", "short", "long", ""])
        self.assertNotIn("nan", normalized["side"].tolist())

    def test_floating_pnl_pct_returns_na_for_missing_side(self) -> None:
        self.assertTrue(pd.isna(so.floating_pnl_pct(100, 110, pd.NA)))

    def test_v2_va_reports_incomplete_latest_retest_as_pending(self) -> None:
        weekly = _ohlcv(["2026-01-02", "2026-01-09"])
        daily = _ohlcv(["2026-01-02", "2026-01-05", "2026-01-09"])
        breakout = pd.DataFrame(
            [
                {
                    "turn_date": pd.Timestamp("2026-01-02"),
                    "level_type": "resistance",
                    "level_price": 200.0,
                    "breakout_week": pd.Timestamp("2026-01-09"),
                    "breakout_close": 201.0,
                    "breakout_type": "close_above_resistance",
                    "breakout_direction": "long",
                    "gap_weeks_from_turn_to_breakout": 1,
                    "bars_from_turn_to_breakout": 1,
                }
            ]
        )
        context = SimpleNamespace(
            product="TEST",
            symbol="TEST",
            paths=StrategyDataPaths(
                Path("daily.csv"),
                Path("weekly.csv"),
            ),
            daily=daily,
            weekly=weekly,
            monthly=pd.DataFrame(),
            h4=pd.DataFrame(),
            daily_boxes=[],
            weekly_boxes=[],
            daily_box_map=pd.DataFrame(),
            weekly_box_map=pd.DataFrame(),
            daily_turns=pd.DataFrame(),
            weekly_turns=pd.DataFrame(),
            all_turns=pd.DataFrame(),
            breakout_summary=breakout,
        )
        result = VAStrategy(
            BreakoutSummaryBacktestConfig(
                entry_mode="retest",
                include_pending_signals=True,
            )
        ).run(context)
        self.assertTrue(result.trades.empty)
        self.assertEqual(len(result.pending_signals), 1)
        self.assertEqual(
            result.pending_signals.iloc[0]["signal_status"],
            "pending_va_retest",
        )

    def test_default_engine_remains_legacy_for_public_api(self) -> None:
        overlay_context = SimpleNamespace()
        trade = pd.DataFrame(
            [{"entry_date": "2026-01-01", "entry_price": 100.0}]
        )
        normalized = pd.DataFrame([{"strategy": "BOX"}])
        with (
            mock.patch("strategy_overlay._build_context", return_value=overlay_context),
            mock.patch("strategy_overlay._run_box_strategy", return_value=trade) as legacy,
            mock.patch("strategy_overlay._run_v2_strategy") as v2,
            mock.patch("strategy_overlay._normalize_trades", return_value=normalized),
        ):
            result = so.load_strategy_overlays(
                product="SP",
                actual_product="ES=F",
                anchor_date="2020-01-01",
                box_h="5",
                box_size_mode="percent",
                initial_state="up",
                strategies=["BOX"],
                strategy_config_overrides={"BOX": {}},
            )
        legacy.assert_called_once()
        v2.assert_not_called()
        self.assertIs(result["BOX"].trades, normalized)

    def test_run_vas_overlay_uses_fixed_defaults_and_weekly_boxes(self) -> None:
        configs = []
        run_kwargs = []
        context = SimpleNamespace(
            product="SP",
            actual_product="ES=F",
            box_h="3",
            box_size_mode="percent",
            daily_csv=Path("daily.csv"),
            weekly_csv=Path("weekly.csv"),
            data_end=pd.Timestamp("2026-01-31"),
            boxes_week=[
                {
                    "box_id": 1,
                    "start_date": "2026-01-02",
                    "end_date": "2026-01-30",
                    "box_top": 110.0,
                    "box_bottom": 100.0,
                }
            ],
            weekly_turns=pd.DataFrame(
                [{"tf": "week", "type": "low", "turn_date": "2026-01-09", "value": 100.0}]
            ),
        )
        case = self

        class FakeVASStrategy:
            def __init__(self, cfg) -> None:
                configs.append(cfg)

            def run(self, **kwargs):
                run_kwargs.append(kwargs)
                boxes = pd.read_csv(configs[0].boxes_csv)
                case.assertEqual(boxes.loc[0, "box_top"], 110.0)
                return (
                    pd.DataFrame(
                        [
                            {
                                "direction": "long",
                                "turn_week_date": "2026-01-09",
                                "turn_price": 100.0,
                                "trigger_date": "2026-01-12",
                                "entry_date": "2026-01-12",
                                "entry_price": 101.0,
                                "tp_target": 110.0,
                                "exit_date": "2026-01-20",
                                "exit_price": 110.0,
                                "exit_reason": "TP",
                                "pnl_pct": 8.91,
                            }
                        ]
                    ),
                    pd.DataFrame(),
                )

        with (
            mock.patch("strategy_overlay._build_context", return_value=context) as build_context,
            mock.patch("strategy_overlay.VASSupportRetestStrategy", FakeVASStrategy),
        ):
            result = so.run_vas_overlay(
                product="SP",
                actual_product="ES=F",
                anchor_date="2018-12-21",
                box_h="3",
                box_size_mode="percent",
                initial_state="up",
                data_end="2026-01-31",
            )

        self.assertEqual(result.error, "")
        self.assertEqual(result.strategy, "VAS")
        self.assertNotIn("VAS", so.STRATEGY_NAMES)
        build_context.assert_called_once()
        self.assertEqual(build_context.call_args.kwargs["data_end"], pd.Timestamp("2026-01-31"))
        self.assertEqual(configs[0].signal_tf, "week")
        self.assertEqual(configs[0].retest_tf, "day")
        self.assertEqual(configs[0].post_retest_lookahead_periods, 2)
        self.assertEqual(configs[0].retest_tol, 0.0)
        self.assertEqual(configs[0].exit_mode, "box")
        self.assertEqual(configs[0].tp_method, "touch")
        self.assertFalse(configs[0].show_summary)
        self.assertEqual(run_kwargs[0]["weekly_csv"], "weekly.csv")
        self.assertIs(run_kwargs[0]["turns_df"], context.weekly_turns)
        self.assertEqual(result.trades.loc[0, "strategy"], "VAS")
        self.assertEqual(result.trades.loc[0, "side"], "long")
        self.assertEqual(result.trades.loc[0, "break_level"], 100.0)
        self.assertEqual(result.trades.loc[0, "tp_level"], 110.0)


if __name__ == "__main__":
    unittest.main()
