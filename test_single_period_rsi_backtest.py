from __future__ import annotations

import unittest
from unittest import mock

import pandas as pd

import single_period_rsi_backtest as spr


def make_frame(count: int, *, start: str = "2026-01-01", freq: str = "D") -> pd.DataFrame:
    dates = pd.date_range(start, periods=count, freq=freq)
    close = pd.Series([100.0 + index for index in range(count)], dtype=float)
    return pd.DataFrame(
        {
            "Date": dates,
            "Open": close + 0.25,
            "High": close + 1.0,
            "Low": close - 1.0,
            "Close": close,
            "Volume": 1000.0,
        }
    )


def run_with_rsi(
    frame: pd.DataFrame,
    rsi5: list[float],
    rsi10: list[float],
    *,
    period: str = "DK",
    take_profit_pct: float = 0.0,
) -> spr.SinglePeriodRsiBacktestResult:
    with mock.patch.object(
        spr,
        "calculate_wilder_rsi",
        side_effect=lambda close, rsi_period: pd.Series(
            (rsi5 if rsi_period == 5 else rsi10)[: len(close)],
            index=close.index,
            dtype=float,
        ),
    ):
        return spr.backtest_single_period_rsi_cross(
            frame,
            frame.iloc[0]["Date"],
            frame.iloc[-1]["Date"],
            period,
            take_profit_pct=take_profit_pct,
            now="2027-01-01",
        )


class SinglePeriodRsiBacktestTests(unittest.TestCase):
    def test_bars_include_ohlcv_rsi_and_cross_columns(self) -> None:
        frame = make_frame(4)

        result = run_with_rsi(
            frame,
            [40.0, 40.0, 60.0, 45.0],
            [50.0, 50.0, 50.0, 50.0],
        )

        for column in (
            "Date",
            "Open",
            "High",
            "Low",
            "Close",
            "Volume",
            "Rsi5",
            "Rsi10",
            "golden_cross",
            "death_cross",
        ):
            self.assertIn(column, result.bars.columns)
        self.assertTrue(bool(result.bars.iloc[2]["golden_cross"]))
        self.assertTrue(bool(result.bars.iloc[3]["death_cross"]))

    def test_long_entry_uses_golden_cross_and_next_bar_open(self) -> None:
        frame = make_frame(6)

        result = run_with_rsi(
            frame,
            [40.0, 40.0, 60.0, 60.0, 60.0, 60.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], spr.SINGLE_PERIOD_RSI_SIDE_LONG)
        self.assertEqual(trade["entry_signal_time"], frame.iloc[2]["Date"])
        self.assertEqual(trade["entry_date"], frame.iloc[3]["Date"])
        self.assertAlmostEqual(float(trade["entry_price"]), float(frame.iloc[3]["Open"]))
        self.assertEqual(trade["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_END_OF_RANGE)

    def test_short_entry_uses_death_cross_and_short_pnl_direction(self) -> None:
        frame = make_frame(6)
        frame["Open"] = [100.0, 100.0, 100.0, 98.0, 96.0, 95.0]
        frame["Close"] = [100.0, 100.0, 99.0, 97.0, 96.0, 94.0]

        result = run_with_rsi(
            frame,
            [60.0, 60.0, 40.0, 40.0, 40.0, 40.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], spr.SINGLE_PERIOD_RSI_SIDE_SHORT)
        self.assertEqual(trade["entry_signal_time"], frame.iloc[2]["Date"])
        self.assertEqual(trade["entry_date"], frame.iloc[3]["Date"])
        self.assertAlmostEqual(float(trade["entry_price"]), 98.0)
        self.assertEqual(trade["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_END_OF_RANGE)
        self.assertAlmostEqual(float(trade["exit_price"]), 94.0)
        self.assertAlmostEqual(float(trade["pnl"]), 4.0)
        self.assertGreater(float(trade["pnl_pct"]), 0.0)

    def test_rsi_reverse_cross_exits_and_reverses_at_same_next_bar_open(self) -> None:
        frame = make_frame(7)
        frame["Open"] = [100.0, 100.0, 100.0, 103.0, 101.0, 99.0, 97.0]
        frame["Close"] = [100.0, 101.0, 102.0, 101.0, 99.0, 98.0, 96.0]

        result = run_with_rsi(
            frame,
            [40.0, 40.0, 60.0, 60.0, 40.0, 40.0, 40.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        )

        self.assertEqual(len(result.trades), 2)
        first = result.trades.iloc[0]
        second = result.trades.iloc[1]
        self.assertEqual(first["side"], spr.SINGLE_PERIOD_RSI_SIDE_LONG)
        self.assertEqual(first["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_CROSS)
        self.assertEqual(first["exit_signal_time"], frame.iloc[4]["Date"])
        self.assertEqual(first["exit_date"], frame.iloc[5]["Date"])
        self.assertAlmostEqual(float(first["exit_price"]), 99.0)
        self.assertEqual(second["side"], spr.SINGLE_PERIOD_RSI_SIDE_SHORT)
        self.assertEqual(second["entry_signal_time"], frame.iloc[4]["Date"])
        self.assertEqual(second["entry_date"], first["exit_date"])
        self.assertAlmostEqual(float(second["entry_price"]), float(first["exit_price"]))
        self.assertEqual(second["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_END_OF_RANGE)

    def test_take_profit_zero_leaves_position_to_rsi_or_range_exit(self) -> None:
        frame = make_frame(6)
        entry_price = float(frame.iloc[3]["Open"])
        frame.loc[3, "High"] = entry_price * 1.25

        result = run_with_rsi(
            frame,
            [40.0, 40.0, 60.0, 60.0, 60.0, 60.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            take_profit_pct=0,
        )

        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades.iloc[0]["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_END_OF_RANGE)

    def test_long_take_profit_uses_high_and_exact_target_price_on_entry_bar(self) -> None:
        frame = make_frame(6)
        entry_price = float(frame.iloc[3]["Open"])
        frame.loc[3, "High"] = entry_price * 1.02

        result = run_with_rsi(
            frame,
            [40.0, 40.0, 60.0, 60.0, 60.0, 60.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            take_profit_pct=1.0,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_TAKE_PROFIT)
        self.assertEqual(trade["exit_signal_time"], frame.iloc[3]["Date"])
        self.assertEqual(trade["exit_date"], frame.iloc[3]["Date"])
        self.assertAlmostEqual(float(trade["exit_price"]), entry_price * 1.01)
        self.assertAlmostEqual(float(trade["pnl_pct"]), 1.0)
        self.assertEqual(int(trade["holding_bars"]), 1)

    def test_short_take_profit_uses_low_and_short_pnl_direction(self) -> None:
        frame = make_frame(6)
        frame["Open"] = [100.0, 100.0, 100.0, 98.0, 96.0, 95.0]
        frame["Close"] = [100.0, 100.0, 99.0, 97.0, 96.0, 94.0]
        frame.loc[3, "Low"] = 95.0

        result = run_with_rsi(
            frame,
            [60.0, 60.0, 40.0, 40.0, 40.0, 40.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            take_profit_pct=2.0,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], spr.SINGLE_PERIOD_RSI_SIDE_SHORT)
        self.assertEqual(trade["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_TAKE_PROFIT)
        self.assertAlmostEqual(float(trade["entry_price"]), 98.0)
        self.assertAlmostEqual(float(trade["exit_price"]), 98.0 * 0.98)
        self.assertAlmostEqual(float(trade["pnl"]), 98.0 * 0.02)
        self.assertAlmostEqual(float(trade["pnl_pct"]), 2.0)

    def test_take_profit_has_priority_over_same_bar_rsi_reversal(self) -> None:
        frame = make_frame(7)
        frame["Open"] = [100.0, 100.0, 100.0, 103.0, 101.0, 99.0, 97.0]
        frame["Close"] = [100.0, 101.0, 102.0, 101.0, 99.0, 98.0, 96.0]
        entry_price = float(frame.iloc[3]["Open"])
        frame.loc[3, "High"] = entry_price * 1.005
        frame.loc[4, "High"] = entry_price * 1.02

        result = run_with_rsi(
            frame,
            [40.0, 40.0, 60.0, 60.0, 40.0, 40.0, 40.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            take_profit_pct=1.0,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["exit_reason"], spr.SINGLE_PERIOD_RSI_EXIT_TAKE_PROFIT)
        self.assertEqual(trade["exit_date"], frame.iloc[4]["Date"])

    def test_last_bar_signal_has_no_fill_and_open_position_closes_at_last_close(self) -> None:
        with self.subTest("last_bar_signal"):
            frame = make_frame(3)
            result = run_with_rsi(
                frame,
                [40.0, 40.0, 60.0],
                [50.0, 50.0, 50.0],
            )
            self.assertTrue(bool(result.bars.iloc[-1]["golden_cross"]))
            self.assertTrue(result.trades.empty)

        with self.subTest("end_of_range_close"):
            frame = make_frame(6)
            result = run_with_rsi(
                frame,
                [40.0, 40.0, 60.0, 60.0, 60.0, 60.0],
                [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            )
            trade = result.trades.iloc[0]
            self.assertEqual(trade["exit_date"], frame.iloc[-1]["Date"])
            self.assertAlmostEqual(float(trade["exit_price"]), float(frame.iloc[-1]["Close"]))

    def test_invalid_take_profit_pct_raises_value_error(self) -> None:
        frame = make_frame(6)
        for take_profit_pct in (-1, "x"):
            with self.subTest(take_profit_pct=take_profit_pct):
                with self.assertRaises(ValueError):
                    spr.backtest_single_period_rsi_cross(
                        frame,
                        frame.iloc[0]["Date"],
                        frame.iloc[-1]["Date"],
                        "DK",
                        take_profit_pct=take_profit_pct,
                        now="2027-01-01",
                    )

    def test_h4_period_excludes_incomplete_last_bar(self) -> None:
        frame = make_frame(5, freq="4h")
        last_start = pd.Timestamp(frame.iloc[-1]["Date"])

        result = spr.backtest_single_period_rsi_cross(
            frame,
            frame.iloc[0]["Date"],
            frame.iloc[-1]["Date"],
            "4HK",
            now=last_start + pd.Timedelta(hours=3, minutes=59),
        )

        self.assertEqual(len(result.bars), len(frame) - 1)
        self.assertEqual(result.bars.iloc[-1]["Date"], frame.iloc[-2]["Date"])

    def test_summary_uses_compounding_drawdown_and_side_counts(self) -> None:
        trades = pd.DataFrame(
            {
                "side": [spr.SINGLE_PERIOD_RSI_SIDE_LONG, spr.SINGLE_PERIOD_RSI_SIDE_SHORT],
                "pnl": [-1.0, 1.0],
                "pnl_pct": [-10.0, 10.0],
            }
        )

        summary = spr.summarize_single_period_rsi_trades(trades)

        self.assertEqual(summary["trade_count"], 2)
        self.assertEqual(summary["long_count"], 1)
        self.assertEqual(summary["short_count"], 1)
        self.assertEqual(summary["win_count"], 1)
        self.assertEqual(summary["loss_count"], 1)
        self.assertAlmostEqual(float(summary["win_rate_pct"]), 50.0)
        self.assertAlmostEqual(float(summary["cumulative_return_pct"]), -1.0)
        self.assertAlmostEqual(float(summary["max_drawdown_pct"]), -10.0)
        self.assertEqual(summary["long_win_count"], 0)
        self.assertEqual(summary["long_loss_count"], 1)
        self.assertAlmostEqual(float(summary["long_total_pnl"]), -1.0)
        self.assertAlmostEqual(float(summary["long_cumulative_return_pct"]), -10.0)
        self.assertAlmostEqual(float(summary["long_max_drawdown_pct"]), -10.0)
        self.assertEqual(summary["short_win_count"], 1)
        self.assertEqual(summary["short_loss_count"], 0)
        self.assertAlmostEqual(float(summary["short_win_rate_pct"]), 100.0)
        self.assertAlmostEqual(float(summary["short_total_pnl"]), 1.0)
        self.assertAlmostEqual(float(summary["short_cumulative_return_pct"]), 10.0)
        self.assertAlmostEqual(float(summary["short_max_drawdown_pct"]), 0.0)


if __name__ == "__main__":
    unittest.main()
