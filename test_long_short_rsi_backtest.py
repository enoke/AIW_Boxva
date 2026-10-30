from __future__ import annotations

import unittest
from unittest import mock

import pandas as pd

import long_short_rsi_backtest as lsr


def make_daily_frame(count: int, *, start: str = "2026-01-01") -> pd.DataFrame:
    dates = pd.date_range(start, periods=count, freq="D")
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


def make_long_frame(dates: list[str], closes: list[float]) -> pd.DataFrame:
    close = pd.Series(closes, dtype=float)
    return pd.DataFrame(
        {
            "Date": pd.to_datetime(dates),
            "Open": close,
            "High": close + 1.0,
            "Low": close - 1.0,
            "Close": close,
            "Volume": 1000.0,
        }
    )


def run_with_rsi(
    daily: pd.DataFrame,
    long_data: pd.DataFrame,
    rsi5: list[float],
    rsi10: list[float],
    *,
    ma_window: int = 2,
    take_profit_pct: float = 0.0,
) -> lsr.LongShortRsiBacktestResult:
    with mock.patch.object(
        lsr,
        "calculate_wilder_rsi",
        side_effect=lambda close, period: pd.Series(
            (rsi5 if period == 5 else rsi10)[: len(close)],
            index=close.index,
            dtype=float,
        ),
    ):
        return lsr.backtest_long_short_rsi_cross(
            daily,
            long_data,
            daily.iloc[0]["Date"],
            daily.iloc[-1]["Date"],
            "WK",
            ma_window,
            take_profit_pct=take_profit_pct,
            now="2027-01-01",
        )


class LongShortRsiBacktestTests(unittest.TestCase):
    def test_long_bars_include_ma_rsi_crosses_and_allowed_columns(self) -> None:
        daily = make_daily_frame(7)
        long_data = make_long_frame(
            ["2026-01-01", "2026-01-02", "2026-01-03", "2026-01-04"],
            [10.0, 12.0, 10.0, 8.0],
        )
        daily_rsi5 = [40.0, 40.0, 60.0, 60.0, 40.0, 40.0, 40.0]
        daily_rsi10 = [50.0] * 7
        long_rsi5 = [40.0, 60.0, 40.0, 45.0]
        long_rsi10 = [50.0, 50.0, 50.0, 50.0]

        def fake_rsi(close: pd.Series, period: int) -> pd.Series:
            values = daily_rsi5 if len(close) == len(daily) and period == 5 else daily_rsi10
            if len(close) == len(long_data):
                values = long_rsi5 if period == 5 else long_rsi10
            return pd.Series(values, index=close.index, dtype=float)

        with mock.patch.object(lsr, "calculate_wilder_rsi", side_effect=fake_rsi):
            result = lsr.backtest_long_short_rsi_cross(
                daily,
                long_data,
                daily.iloc[0]["Date"],
                daily.iloc[-1]["Date"],
                "WK",
                2,
                now="2027-01-01",
            )

        self.assertEqual(list(result.long_bars.columns), [
            "Date",
            "Open",
            "High",
            "Low",
            "Close",
            "Volume",
            "trend_ma",
            "Rsi5",
            "Rsi10",
            "golden_cross",
            "death_cross",
            "long_allowed",
            "short_allowed",
        ])
        long_bars = result.long_bars.reset_index(drop=True)
        self.assertTrue(pd.isna(long_bars.loc[0, "trend_ma"]))
        self.assertAlmostEqual(float(long_bars.loc[1, "trend_ma"]), 11.0)
        self.assertAlmostEqual(float(long_bars.loc[2, "trend_ma"]), 11.0)
        self.assertTrue(bool(long_bars.loc[1, "golden_cross"]))
        self.assertTrue(bool(long_bars.loc[2, "death_cross"]))
        self.assertTrue(bool(long_bars.loc[1, "long_allowed"]))
        self.assertFalse(bool(long_bars.loc[1, "short_allowed"]))
        self.assertFalse(bool(long_bars.loc[2, "long_allowed"]))
        self.assertTrue(bool(long_bars.loc[2, "short_allowed"]))

    def test_custom_short_rsi_periods_drive_daily_cross_without_changing_long_rsi_periods(self) -> None:
        daily = make_daily_frame(6)
        long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 12.0])
        periods_seen: list[int] = []

        def fake_rsi(close: pd.Series, period: int) -> pd.Series:
            periods_seen.append(int(period))
            if len(close) == len(daily):
                values = {
                    3: [40.0, 40.0, 60.0, 55.0, 45.0, 45.0],
                    8: [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
                }[int(period)]
            else:
                values = {
                    5: [25.0, 35.0],
                    10: [30.0, 40.0],
                }[int(period)]
            return pd.Series(values, index=close.index, dtype=float)

        with mock.patch.object(lsr, "calculate_wilder_rsi", side_effect=fake_rsi):
            result = lsr.backtest_long_short_rsi_cross(
                daily,
                long_data,
                daily.iloc[0]["Date"],
                daily.iloc[-1]["Date"],
                "WK",
                2,
                short_rsi_fast_period=3,
                short_rsi_slow_period=8,
                now="2027-01-01",
            )

        self.assertEqual(periods_seen, [3, 8, 5, 10])
        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["entry_signal_time"], daily.iloc[2]["Date"])
        self.assertAlmostEqual(float(trade["entry_rsi5"]), 60.0)
        self.assertAlmostEqual(float(trade["entry_rsi10"]), 50.0)
        self.assertAlmostEqual(float(result.long_bars.iloc[0]["Rsi5"]), 25.0)
        self.assertAlmostEqual(float(result.long_bars.iloc[0]["Rsi10"]), 30.0)

    def test_invalid_short_rsi_periods_raise_value_error(self) -> None:
        daily = make_daily_frame(6)
        long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 12.0])

        for fast_period, slow_period in ((0, 10), (5, 0), (10, 10), (11, 10), ("x", 10)):
            with self.subTest(fast_period=fast_period, slow_period=slow_period):
                with self.assertRaises(ValueError):
                    lsr.backtest_long_short_rsi_cross(
                        daily,
                        long_data,
                        daily.iloc[0]["Date"],
                        daily.iloc[-1]["Date"],
                        "WK",
                        2,
                        short_rsi_fast_period=fast_period,
                        short_rsi_slow_period=slow_period,
                        now="2027-01-01",
                    )

    def test_long_entry_uses_long_period_ma_and_next_day_open(self) -> None:
        daily = make_daily_frame(6)
        long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 12.0])

        result = run_with_rsi(
            daily,
            long_data,
            [40.0, 40.0, 60.0, 55.0, 45.0, 45.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], lsr.LONG_SHORT_RSI_SIDE_LONG)
        self.assertEqual(trade["trend_period"], "WK")
        self.assertEqual(int(trade["ma_window"]), 2)
        self.assertEqual(trade["trend_date"], pd.Timestamp("2026-01-03"))
        self.assertAlmostEqual(float(trade["trend_close"]), 12.0)
        self.assertAlmostEqual(float(trade["trend_ma"]), 11.0)
        self.assertEqual(trade["entry_signal_time"], daily.iloc[2]["Date"])
        self.assertEqual(trade["entry_date"], daily.iloc[3]["Date"])
        self.assertAlmostEqual(float(trade["entry_price"]), float(daily.iloc[3]["Open"]))
        self.assertEqual(trade["exit_signal_time"], daily.iloc[4]["Date"])
        self.assertEqual(trade["exit_date"], daily.iloc[5]["Date"])
        self.assertEqual(trade["exit_reason"], lsr.LONG_SHORT_RSI_EXIT_CROSS)

    def test_short_entry_is_mirrored_and_pnl_uses_short_direction(self) -> None:
        daily = make_daily_frame(6)
        daily["Open"] = [100.0, 100.0, 100.0, 98.0, 96.0, 95.0]
        daily["Close"] = [100.0, 100.0, 99.0, 97.0, 96.0, 94.0]
        long_data = make_long_frame(["2026-01-01", "2026-01-03"], [12.0, 10.0])

        result = run_with_rsi(
            daily,
            long_data,
            [60.0, 60.0, 40.0, 45.0, 55.0, 55.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], lsr.LONG_SHORT_RSI_SIDE_SHORT)
        self.assertEqual(trade["entry_signal_time"], daily.iloc[2]["Date"])
        self.assertEqual(trade["entry_date"], daily.iloc[3]["Date"])
        self.assertEqual(trade["exit_signal_time"], daily.iloc[4]["Date"])
        self.assertEqual(trade["exit_date"], daily.iloc[5]["Date"])
        self.assertAlmostEqual(float(trade["entry_price"]), 98.0)
        self.assertAlmostEqual(float(trade["exit_price"]), 95.0)
        self.assertAlmostEqual(float(trade["pnl"]), 3.0)
        self.assertGreater(float(trade["pnl_pct"]), 0.0)

    def test_rsi_exit_can_reverse_at_same_next_day_open(self) -> None:
        daily = make_daily_frame(7)
        daily["Open"] = [100.0, 100.0, 100.0, 103.0, 101.0, 99.0, 97.0]
        daily["Close"] = [100.0, 101.0, 102.0, 101.0, 99.0, 98.0, 96.0]
        long_data = make_long_frame(
            ["2026-01-01", "2026-01-03", "2026-01-05"],
            [10.0, 12.0, 8.0],
        )

        result = run_with_rsi(
            daily,
            long_data,
            [40.0, 40.0, 60.0, 60.0, 40.0, 40.0, 40.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        )

        self.assertEqual(len(result.trades), 2)
        first = result.trades.iloc[0]
        second = result.trades.iloc[1]
        self.assertEqual(first["side"], lsr.LONG_SHORT_RSI_SIDE_LONG)
        self.assertEqual(first["exit_date"], daily.iloc[5]["Date"])
        self.assertEqual(second["side"], lsr.LONG_SHORT_RSI_SIDE_SHORT)
        self.assertEqual(second["entry_signal_time"], daily.iloc[4]["Date"])
        self.assertEqual(second["entry_date"], first["exit_date"])
        self.assertAlmostEqual(float(second["entry_price"]), float(first["exit_price"]))
        self.assertEqual(second["exit_reason"], lsr.LONG_SHORT_RSI_EXIT_END_OF_RANGE)

    def test_ma_flip_does_not_force_exit_without_rsi_cross(self) -> None:
        daily = make_daily_frame(6)
        long_data = make_long_frame(
            ["2026-01-01", "2026-01-03", "2026-01-04"],
            [10.0, 12.0, 8.0],
        )

        result = run_with_rsi(
            daily,
            long_data,
            [40.0, 40.0, 60.0, 60.0, 60.0, 60.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], lsr.LONG_SHORT_RSI_SIDE_LONG)
        self.assertEqual(trade["exit_reason"], lsr.LONG_SHORT_RSI_EXIT_END_OF_RANGE)
        self.assertEqual(trade["exit_date"], daily.iloc[-1]["Date"])
        self.assertAlmostEqual(float(trade["exit_price"]), float(daily.iloc[-1]["Close"]))

    def test_no_entry_when_ma_missing_equal_or_signal_has_no_next_bar(self) -> None:
        daily = make_daily_frame(4)
        rsi5 = [40.0, 40.0, 60.0, 60.0]
        rsi10 = [50.0, 50.0, 50.0, 50.0]

        with self.subTest("ma_missing"):
            long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 12.0])
            result = run_with_rsi(daily, long_data, rsi5, rsi10, ma_window=3)
            self.assertTrue(result.trades.empty)

        with self.subTest("ma_equal"):
            long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 10.0])
            result = run_with_rsi(daily, long_data, rsi5, rsi10)
            self.assertTrue(result.trades.empty)

        with self.subTest("last_bar_signal"):
            daily_last = make_daily_frame(3)
            long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 12.0])
            result = run_with_rsi(
                daily_last,
                long_data,
                [40.0, 40.0, 60.0],
                [50.0, 50.0, 50.0],
            )
            self.assertTrue(result.trades.empty)

    def test_long_take_profit_uses_daily_high_and_exact_target_price_on_entry_day(self) -> None:
        daily = make_daily_frame(6)
        long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 12.0])
        entry_price = float(daily.iloc[3]["Open"])
        daily.loc[3, "High"] = entry_price * 1.02

        result = run_with_rsi(
            daily,
            long_data,
            [40.0, 40.0, 60.0, 60.0, 60.0, 60.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            take_profit_pct=1.0,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], lsr.LONG_SHORT_RSI_SIDE_LONG)
        self.assertEqual(trade["exit_reason"], lsr.LONG_SHORT_RSI_EXIT_TAKE_PROFIT)
        self.assertEqual(trade["exit_signal_time"], daily.iloc[3]["Date"])
        self.assertEqual(trade["exit_date"], daily.iloc[3]["Date"])
        self.assertAlmostEqual(float(trade["exit_price"]), entry_price * 1.01)
        self.assertAlmostEqual(float(trade["pnl_pct"]), 1.0)

    def test_short_take_profit_uses_daily_low_and_short_pnl_direction(self) -> None:
        daily = make_daily_frame(6)
        daily["Open"] = [100.0, 100.0, 100.0, 98.0, 96.0, 95.0]
        daily["Close"] = [100.0, 100.0, 99.0, 97.0, 96.0, 94.0]
        daily.loc[3, "Low"] = 95.0
        long_data = make_long_frame(["2026-01-01", "2026-01-03"], [12.0, 10.0])

        result = run_with_rsi(
            daily,
            long_data,
            [60.0, 60.0, 40.0, 40.0, 40.0, 40.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            take_profit_pct=2.0,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], lsr.LONG_SHORT_RSI_SIDE_SHORT)
        self.assertEqual(trade["exit_reason"], lsr.LONG_SHORT_RSI_EXIT_TAKE_PROFIT)
        self.assertAlmostEqual(float(trade["entry_price"]), 98.0)
        self.assertAlmostEqual(float(trade["exit_price"]), 98.0 * 0.98)
        self.assertAlmostEqual(float(trade["pnl"]), 98.0 * 0.02)
        self.assertAlmostEqual(float(trade["pnl_pct"]), 2.0)

    def test_take_profit_has_priority_over_same_day_rsi_reversal(self) -> None:
        daily = make_daily_frame(7)
        daily["Open"] = [100.0, 100.0, 100.0, 103.0, 101.0, 99.0, 97.0]
        daily["Close"] = [100.0, 101.0, 102.0, 101.0, 99.0, 98.0, 96.0]
        entry_price = float(daily.iloc[3]["Open"])
        daily.loc[3, "High"] = entry_price * 1.005
        daily.loc[4, "High"] = entry_price * 1.02
        long_data = make_long_frame(
            ["2026-01-01", "2026-01-03", "2026-01-05"],
            [10.0, 12.0, 8.0],
        )

        result = run_with_rsi(
            daily,
            long_data,
            [40.0, 40.0, 60.0, 60.0, 40.0, 40.0, 40.0],
            [50.0, 50.0, 50.0, 50.0, 50.0, 50.0, 50.0],
            take_profit_pct=1.0,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["exit_reason"], lsr.LONG_SHORT_RSI_EXIT_TAKE_PROFIT)
        self.assertEqual(trade["exit_date"], daily.iloc[4]["Date"])

    def test_invalid_take_profit_pct_raises_value_error(self) -> None:
        daily = make_daily_frame(6)
        long_data = make_long_frame(["2026-01-01", "2026-01-03"], [10.0, 12.0])

        for take_profit_pct in (-1, "x"):
            with self.subTest(take_profit_pct=take_profit_pct):
                with self.assertRaises(ValueError):
                    lsr.backtest_long_short_rsi_cross(
                        daily,
                        long_data,
                        daily.iloc[0]["Date"],
                        daily.iloc[-1]["Date"],
                        "WK",
                        2,
                        take_profit_pct=take_profit_pct,
                        now="2027-01-01",
                    )

    def test_summary_uses_compounding_drawdown_and_side_counts(self) -> None:
        trades = pd.DataFrame(
            {
                "side": [lsr.LONG_SHORT_RSI_SIDE_LONG, lsr.LONG_SHORT_RSI_SIDE_SHORT],
                "pnl": [-1.0, 1.0],
                "pnl_pct": [-10.0, 10.0],
            }
        )

        summary = lsr.summarize_long_short_rsi_trades(trades)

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
        self.assertAlmostEqual(float(summary["long_win_rate_pct"]), 0.0)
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
