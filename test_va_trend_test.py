from __future__ import annotations

import unittest

import pandas as pd

import va_trend_test as vtt


def _frame(rows: list[tuple[str, float, float]]) -> pd.DataFrame:
    data = []
    for date, open_price, close_price in rows:
        high = max(open_price, close_price) + 1.0
        low = min(open_price, close_price) - 1.0
        data.append(
            {
                "Date": pd.Timestamp(date),
                "Open": open_price,
                "High": high,
                "Low": low,
                "Close": close_price,
                "Volume": 1000,
            }
        )
    return pd.DataFrame(data)


class VaTrendTestTests(unittest.TestCase):
    def test_close_above_previous_resistance_turns_bullish(self) -> None:
        source = _frame(
            [
                ("2026-01-01", 100, 110),
                ("2026-01-02", 109, 105),
                ("2026-01-03", 107, 111),
            ]
        )
        result = vtt.run_va_trend_test(source, "2026-01-03", "2026-01-03", "DK")

        self.assertEqual(result.bars.iloc[0]["trend_state"], vtt.VA_TREND_STATE_BULLISH)
        self.assertEqual(result.bars.iloc[0]["trend_event"], "close_above_resistance")
        self.assertEqual(result.bars.iloc[0]["event_level"], 109.0)

    def test_bullish_return_below_breakout_resistance_turns_ranging(self) -> None:
        source = _frame(
            [
                ("2026-01-01", 100, 110),
                ("2026-01-02", 109, 105),
                ("2026-01-03", 107, 111),
                ("2026-01-04", 110, 108),
            ]
        )
        result = vtt.run_va_trend_test(source, "2026-01-01", "2026-01-04", "DK")

        self.assertEqual(result.bars.iloc[2]["trend_state"], vtt.VA_TREND_STATE_BULLISH)
        self.assertEqual(result.bars.iloc[3]["trend_state"], vtt.VA_TREND_STATE_RANGING)
        self.assertEqual(result.bars.iloc[3]["trend_event"], "returned_below_resistance")

    def test_close_below_previous_support_turns_bearish(self) -> None:
        source = _frame(
            [
                ("2026-01-01", 100, 110),
                ("2026-01-02", 109, 105),
                ("2026-01-03", 107, 111),
                ("2026-01-04", 110, 108),
                ("2026-01-05", 106, 105),
            ]
        )
        result = vtt.run_va_trend_test(source, "2026-01-01", "2026-01-05", "DK")

        self.assertEqual(result.bars.iloc[4]["trend_state"], vtt.VA_TREND_STATE_BEARISH)
        self.assertEqual(result.bars.iloc[4]["trend_event"], "close_below_support")
        self.assertEqual(result.bars.iloc[4]["event_level"], 107.0)

    def test_bearish_return_above_breakdown_support_turns_ranging(self) -> None:
        source = _frame(
            [
                ("2026-01-01", 100, 110),
                ("2026-01-02", 109, 105),
                ("2026-01-03", 107, 111),
                ("2026-01-04", 110, 108),
                ("2026-01-05", 106, 105),
                ("2026-01-06", 105, 108),
            ]
        )
        result = vtt.run_va_trend_test(source, "2026-01-01", "2026-01-06", "DK")

        self.assertEqual(result.bars.iloc[4]["trend_state"], vtt.VA_TREND_STATE_BEARISH)
        self.assertEqual(result.bars.iloc[5]["trend_state"], vtt.VA_TREND_STATE_RANGING)
        self.assertEqual(result.bars.iloc[5]["trend_event"], "returned_above_support")

    def test_history_before_start_can_supply_previous_va(self) -> None:
        source = _frame(
            [
                ("2026-01-01", 100, 110),
                ("2026-01-02", 109, 105),
                ("2026-01-03", 107, 111),
            ]
        )
        result = vtt.run_va_trend_test(source, "2026-01-03", "2026-01-03", "DK")

        self.assertEqual(len(result.bars), 1)
        self.assertEqual(result.bars.iloc[0]["latest_resistance"], 109.0)
        self.assertEqual(result.bars.iloc[0]["trend_state"], vtt.VA_TREND_STATE_BULLISH)

    def test_no_previous_va_keeps_ranging(self) -> None:
        source = _frame(
            [
                ("2026-01-01", 100, 101),
                ("2026-01-02", 101, 102),
                ("2026-01-03", 102, 103),
            ]
        )
        result = vtt.run_va_trend_test(source, "2026-01-01", "2026-01-03", "DK")

        self.assertTrue(result.bars["trend_state"].eq(vtt.VA_TREND_STATE_RANGING).all())
        self.assertEqual(result.summary["ranging_bar_count"], 3)


if __name__ == "__main__":
    unittest.main()
