import math
import unittest
from unittest import mock

import pandas as pd

import h4_rsi_backtest as h4r


def make_h4_frame(count: int = 80) -> pd.DataFrame:
    dates = pd.date_range("2026-01-01", periods=count, freq="4h")
    close = pd.Series([100.0 + 10.0 * math.sin(index / 4.0) for index in range(count)])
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


class H4RsiBacktestTests(unittest.TestCase):
    def test_crosses_fill_at_next_bar_open_and_never_short(self) -> None:
        frame = make_h4_frame(41)
        result = h4r.backtest_h4_rsi_cross(
            frame,
            frame.iloc[0]["Date"],
            frame.iloc[-1]["Date"],
            now="2027-01-01",
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["entry_signal_time"], frame.iloc[22]["Date"])
        self.assertEqual(trade["entry_date"], frame.iloc[23]["Date"])
        self.assertAlmostEqual(float(trade["entry_price"]), float(frame.iloc[23]["Open"]))
        self.assertEqual(trade["exit_signal_time"], frame.iloc[34]["Date"])
        self.assertEqual(trade["exit_date"], frame.iloc[35]["Date"])
        self.assertAlmostEqual(float(trade["exit_price"]), float(frame.iloc[35]["Open"]))
        self.assertEqual(trade["exit_reason"], h4r.H4_RSI_EXIT_DEATH_CROSS)
        self.assertNotIn("side", result.trades.columns)

    def test_first_in_range_bar_uses_previous_warmup_bar(self) -> None:
        frame = make_h4_frame(41)
        result = h4r.backtest_h4_rsi_cross(
            frame,
            frame.iloc[22]["Date"],
            frame.iloc[-1]["Date"],
            now="2027-01-01",
        )

        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades.iloc[0]["entry_signal_time"], frame.iloc[22]["Date"])
        self.assertEqual(result.trades.iloc[0]["entry_date"], frame.iloc[23]["Date"])

    def test_range_does_not_inherit_position_opened_before_start(self) -> None:
        frame = make_h4_frame(35)
        result = h4r.backtest_h4_rsi_cross(
            frame,
            frame.iloc[25]["Date"],
            frame.iloc[-1]["Date"],
            now="2027-01-01",
        )

        self.assertTrue(result.trades.empty)

    def test_open_position_is_closed_at_last_completed_bar_close(self) -> None:
        frame = make_h4_frame(31)
        result = h4r.backtest_h4_rsi_cross(
            frame,
            frame.iloc[0]["Date"],
            frame.iloc[-1]["Date"],
            now="2027-01-01",
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["exit_reason"], h4r.H4_RSI_EXIT_END_OF_RANGE)
        self.assertEqual(trade["exit_date"], frame.iloc[-1]["Date"])
        self.assertAlmostEqual(float(trade["exit_price"]), float(frame.iloc[-1]["Close"]))
        self.assertEqual(int(trade["holding_bars"]), 8)

    def test_signal_on_last_bar_has_no_fill(self) -> None:
        frame = make_h4_frame(23)
        result = h4r.backtest_h4_rsi_cross(
            frame,
            frame.iloc[0]["Date"],
            frame.iloc[-1]["Date"],
            now="2027-01-01",
        )

        self.assertTrue(bool(result.bars.iloc[-1]["golden_cross"]))
        self.assertTrue(result.trades.empty)

    def test_equal_rsi_on_previous_bar_is_not_a_cross(self) -> None:
        frame = make_h4_frame(13)
        rsi5 = pd.Series([float("nan")] * 10 + [40.0, 50.0, 55.0])
        rsi10 = pd.Series([float("nan")] * 10 + [45.0, 50.0, 52.0])

        with mock.patch.object(
            h4r,
            "calculate_wilder_rsi",
            side_effect=lambda _close, period: rsi5.copy() if period == 5 else rsi10.copy(),
        ):
            result = h4r.backtest_h4_rsi_cross(
                frame,
                frame.iloc[0]["Date"],
                frame.iloc[-1]["Date"],
                now="2027-01-01",
            )

        self.assertFalse(bool(result.bars.iloc[-1]["golden_cross"]))
        self.assertTrue(result.trades.empty)

    def test_incomplete_last_bar_is_excluded(self) -> None:
        frame = make_h4_frame(20)
        last_start = pd.Timestamp(frame.iloc[-1]["Date"])
        result = h4r.backtest_h4_rsi_cross(
            frame,
            frame.iloc[0]["Date"],
            frame.iloc[-1]["Date"],
            now=last_start + pd.Timedelta(hours=3, minutes=59),
        )

        self.assertEqual(len(result.bars), len(frame) - 1)
        self.assertEqual(result.bars.iloc[-1]["Date"], frame.iloc[-2]["Date"])

    def test_summary_uses_compounding_and_reports_drawdown(self) -> None:
        trades = pd.DataFrame(
            {
                "pnl": [-1.0, 1.0],
                "pnl_pct": [-10.0, 10.0],
            }
        )
        summary = h4r.summarize_h4_rsi_trades(trades)

        self.assertEqual(summary["trade_count"], 2)
        self.assertEqual(summary["win_count"], 1)
        self.assertEqual(summary["loss_count"], 1)
        self.assertAlmostEqual(float(summary["win_rate_pct"]), 50.0)
        self.assertAlmostEqual(float(summary["cumulative_return_pct"]), -1.0)
        self.assertAlmostEqual(float(summary["max_drawdown_pct"]), -10.0)

    def test_invalid_ohlc_contract_is_rejected(self) -> None:
        with self.assertRaisesRegex(ValueError, "缺少必要欄位"):
            h4r.backtest_h4_rsi_cross(
                pd.DataFrame({"Date": ["2026-01-01"], "Close": [100.0]}),
                "2026-01-01",
                "2026-01-02",
                now="2027-01-01",
            )


if __name__ == "__main__":
    unittest.main()
