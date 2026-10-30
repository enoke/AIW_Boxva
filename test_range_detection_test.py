from __future__ import annotations

import unittest

import pandas as pd

import range_detection_test as rdt


def _sideways_frame(count: int = 60) -> pd.DataFrame:
    rows = []
    for i in range(count):
        close = 100.0 + ([1.5, -1.0, 1.0, -1.5][i % 4])
        open_price = 100.0 + ([-1.0, 1.0, -0.5, 0.5][i % 4])
        rows.append(
            {
                "Date": pd.Timestamp("2026-01-01") + pd.Timedelta(days=i),
                "Open": open_price,
                "High": 103.0 if i % 6 in {0, 1} else max(open_price, close) + 0.8,
                "Low": 97.0 if i % 6 in {3, 4} else min(open_price, close) - 0.8,
                "Close": close,
                "Volume": 1000 + i * 10,
            }
        )
    return pd.DataFrame(rows)


class RangeDetectionTestTests(unittest.TestCase):
    def test_sideways_data_detects_range_with_edge_touches(self) -> None:
        result = rdt.run_range_detection_test(
            _sideways_frame(),
            "2026-01-01",
            "2026-03-15",
            rdt.RangeDetectionConfig(window_bars=12, atr_period=5, adx_period=5),
        )

        self.assertGreaterEqual(len(result.ranges), 1)
        first = result.ranges.iloc[0]
        self.assertGreaterEqual(first["top_touch_count"], 2)
        self.assertGreaterEqual(first["bottom_touch_count"], 2)
        self.assertEqual(result.summary["range_count"], len(result.ranges))

    def test_strong_trend_does_not_detect_range(self) -> None:
        rows = []
        for i in range(70):
            open_price = 100.0 + i * 2.0
            close = open_price + 1.5
            rows.append(
                {
                    "Date": pd.Timestamp("2026-01-01") + pd.Timedelta(days=i),
                    "Open": open_price,
                    "High": close + 0.5,
                    "Low": open_price - 0.5,
                    "Close": close,
                    "Volume": 1000,
                }
            )
        result = rdt.run_range_detection_test(
            pd.DataFrame(rows),
            "2026-01-01",
            "2026-03-31",
            rdt.RangeDetectionConfig(window_bars=12, atr_period=5, adx_period=5),
        )

        self.assertEqual(len(result.ranges), 0)

    def test_range_breakout_marks_up_direction(self) -> None:
        source = _sideways_frame(35)
        breakout = pd.DataFrame(
            [
                {
                    "Date": pd.Timestamp("2026-02-05"),
                    "Open": 102.0,
                    "High": 109.0,
                    "Low": 101.0,
                    "Close": 108.0,
                    "Volume": 2500,
                },
                {
                    "Date": pd.Timestamp("2026-02-06"),
                    "Open": 108.0,
                    "High": 111.0,
                    "Low": 107.0,
                    "Close": 110.0,
                    "Volume": 2600,
                },
            ]
        )
        result = rdt.run_range_detection_test(
            pd.concat([source, breakout], ignore_index=True),
            "2026-01-01",
            "2026-02-10",
            rdt.RangeDetectionConfig(
                window_bars=12,
                atr_period=5,
                adx_period=5,
                breakout_lookahead_bars=5,
            ),
        )

        self.assertGreaterEqual(len(result.ranges), 1)
        self.assertIn(rdt.RANGE_BREAKOUT_UP, set(result.ranges["breakout_direction"]))

    def test_missing_ohlc_columns_raises_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "missing required columns"):
            rdt.run_range_detection_test(
                pd.DataFrame({"Date": ["2026-01-01"], "Close": [100.0]}),
                "2026-01-01",
                "2026-01-31",
            )

    def test_start_after_end_raises_clear_error(self) -> None:
        with self.assertRaisesRegex(ValueError, "start must be earlier"):
            rdt.run_range_detection_test(_sideways_frame(), "2026-02-01", "2026-01-01")


if __name__ == "__main__":
    unittest.main()
