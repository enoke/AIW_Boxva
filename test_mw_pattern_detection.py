from __future__ import annotations

from dataclasses import replace
import unittest
from unittest import mock

import numpy as np
import pandas as pd

import mw_pattern_detection as mw


M_CANDLES = [(100, 110), (110, 103), (104, 106), (106, 109), (110, 105)]


def candles(rows=None, *, kind="M", weekly=False):
    rows = M_CANDLES if rows is None else rows
    if kind == "W":
        rows = [(200 - o, 200 - c) for o, c in rows]
    dates = pd.date_range("2025-12-19" if weekly else "2025-01-01", periods=len(rows), freq="W-FRI" if weekly else "D")
    return pd.DataFrame([
        {"Date": date, "Open": o, "High": max(o, c) + 1, "Low": min(o, c) - 1, "Close": c, "Volume": 1000}
        for date, (o, c) in zip(dates, rows)
    ])


def detect(source, **kwargs):
    return mw.run_mw_pattern_detection(source, kwargs.pop("start", "2020-01-01"), kwargs.pop("end", "2026-12-31"), **kwargs)


class MwPatternDetectionTests(unittest.TestCase):
    def test_adjacent_classic_va_values_and_candidate_time(self):
        result = detect(candles())
        self.assertEqual(result.patterns["pattern_type"].tolist(), ["M"])
        row = result.patterns.iloc[0]
        self.assertEqual((row.first_value, row.neckline, row.second_value), (110, 104, 109))
        self.assertEqual(row.gap_bars, 3)
        self.assertEqual(row.candidate_date, pd.Timestamp("2025-01-05"))
        self.assertEqual(row.status, "candidate")
        self.assertTrue(pd.isna(row.confirmation_date))
        self.assertEqual(result.turns.type.tolist(), ["resistance", "support", "resistance"])
        self.assertAlmostEqual(row.difference_pct, 1 / 109.5 * 100)
        self.assertAlmostEqual(row.depth_pct, 5 / 104 * 100)

    def test_m_and_w_touch_is_not_confirmation_then_strict_break_confirms(self):
        rows = M_CANDLES + [(105, 104), (104, 103)]
        for kind in ("M", "W"):
            with self.subTest(kind=kind):
                touched = detect(candles(rows[:-1], kind=kind)).patterns.iloc[0]
                self.assertEqual(touched.status, "candidate")
                row = detect(candles(rows, kind=kind)).patterns.iloc[0]
                self.assertEqual(row.pattern_type, kind)
                self.assertEqual(row.status, "confirmed")
                self.assertEqual(row.confirmation_date, pd.Timestamp("2025-01-07"))
                self.assertEqual(row.confirmation_close, 103 if kind == "M" else 97)

    def test_confirmation_on_candidate_bar(self):
        rows = M_CANDLES[:-1] + [(110, 103)]
        for kind in ("M", "W"):
            row = detect(candles(rows, kind=kind)).patterns.iloc[0]
            self.assertEqual(row.status, "confirmed")
            self.assertEqual(row.confirmation_date, row.candidate_date)

    def test_invalidation_is_strict_and_terminal(self):
        for kind in ("M", "W"):
            equal = detect(candles(M_CANDLES + [(105, 110)], kind=kind)).patterns.iloc[0]
            self.assertEqual(equal.status, "candidate")
            source = candles(M_CANDLES + [(105, 111), (110, 102)], kind=kind)
            row = detect(source).patterns.iloc[0]
            self.assertEqual(row.status, "invalidated")
            self.assertEqual(row.terminal_date, pd.Timestamp("2025-01-06"))
            self.assertTrue(pd.isna(row.confirmation_date))

    def test_confirmation_wait_includes_candidate_and_last_allowed_bar(self):
        config = replace(mw.MwPatternConfig(), confirmation_wait_bars=1)
        result = detect(candles(M_CANDLES + [(105, 103)]), config=config)
        self.assertEqual(result.patterns.iloc[0].status, "confirmed")
        late = detect(candles(M_CANDLES + [(106, 105), (105, 103)]), config=config)
        self.assertEqual(late.patterns.iloc[0].status, "expired")
        self.assertEqual(late.patterns.iloc[0].terminal_date, pd.Timestamp("2025-01-07"))
        zero = detect(candles(M_CANDLES + [(105, 103)]), config=replace(config, confirmation_wait_bars=0))
        self.assertEqual(zero.patterns.iloc[0].status, "expired")

    def test_price_thresholds_are_inclusive(self):
        cfg = replace(mw.MwPatternConfig(), max_difference_pct=1 / 109.5 * 100, min_depth_pct=5 / 104 * 100)
        self.assertEqual(len(detect(candles(), config=cfg).patterns), 1)
        self.assertTrue(detect(candles(), config=replace(cfg, max_difference_pct=cfg.max_difference_pct - .001)).patterns.empty)
        self.assertTrue(detect(candles(), config=replace(cfg, min_depth_pct=cfg.min_depth_pct + .001)).patterns.empty)

    def test_bar_spacing_boundaries(self):
        cfg = replace(mw.MwPatternConfig(), min_gap_bars=3, max_gap_bars=3)
        self.assertEqual(len(detect(candles(), config=cfg).patterns), 1)
        self.assertTrue(detect(candles(), config=replace(cfg, min_gap_bars=4, max_gap_bars=4)).patterns.empty)
        self.assertTrue(detect(candles(), config=replace(cfg, min_gap_bars=2, max_gap_bars=2)).patterns.empty)

    def test_doji_and_non_alternating_turns_do_not_bridge(self):
        source = candles([(100, 110), (110, 104), (104, 104), (104, 108), (108, 103)])
        result = detect(source)
        self.assertEqual(result.turns.type.tolist(), ["resistance", "resistance"])
        self.assertTrue(result.patterns.empty)

    def test_invalid_neck_geometry_is_rejected(self):
        source = candles([(90, 100), (100, 98), (103, 108), (110, 105)])
        self.assertTrue(detect(source, config=replace(mw.MwPatternConfig(), min_gap_bars=2)).patterns.empty)

    def test_cross_start_confirmation_retains_three_point_chart_context(self):
        source = candles(M_CANDLES + [(105, 104), (104, 103)])
        result = detect(source, start="2025-01-07")
        self.assertEqual(len(result.patterns), 1)
        self.assertEqual(result.bars.Date.min(), pd.Timestamp("2025-01-02"))
        self.assertEqual(result.summary["bar_count"], 1)
        self.assertEqual(result.summary["context_bar_count"], 6)
        self.assertTrue(detect(source, start="2025-01-08").patterns.empty)

    def test_end_truncation_and_prefix_invariance(self):
        source = candles(M_CANDLES + [(105, 104), (104, 103), (103, 115), (115, 102)])
        previous_terminals = {}
        for length in range(1, len(source) + 1):
            prefix = detect(source.iloc[:length])
            bounded = detect(source, end=source.iloc[length - 1].Date)
            pd.testing.assert_frame_equal(prefix.patterns, bounded.patterns)
            for row in prefix.patterns.itertuples():
                if row.pattern_id in previous_terminals:
                    self.assertEqual((row.status, row.terminal_date), previous_terminals[row.pattern_id])
                if row.status != "candidate":
                    previous_terminals[row.pattern_id] = row.status, row.terminal_date
            self.assertTrue(prefix.patterns.pattern_id.is_unique)

    def test_weekly_current_week_excluded_until_next_monday(self):
        source = candles(M_CANDLES + [(105, 103)], weekly=True)
        with mock.patch.object(mw, "_current_week_start", return_value=pd.Timestamp("2026-01-19")):
            current = detect(source, period="WK")
            self.assertEqual(current.patterns.iloc[0].status, "candidate")
            self.assertEqual(current.bars.Date.max(), pd.Timestamp("2026-01-16"))
            self.assertEqual(current.summary["excluded_week_bars"], 1)
            historical = detect(source, period="WK", end="2026-01-09")
            self.assertTrue(historical.patterns.empty)
        with mock.patch.object(mw, "_current_week_start", return_value=pd.Timestamp("2026-01-26")):
            completed = detect(source, period="WK")
            self.assertEqual(completed.patterns.iloc[0].status, "confirmed")
            self.assertEqual(completed.patterns.iloc[0].confirmation_date, pd.Timestamp("2026-01-23"))

    def test_empty_or_no_va_returns_stable_columns(self):
        for source in (pd.DataFrame(columns=mw.OHLCV_COLUMNS), candles([(100, 101), (101, 102)])):
            result = detect(source)
            self.assertTrue(result.patterns.empty)
            self.assertEqual(list(result.patterns.columns), mw.PATTERN_COLUMNS)
            self.assertEqual(list(result.turns.columns), mw.TURN_COLUMNS)
            self.assertEqual(result.summary["pattern_count"], 0)

    def test_cleaning_duplicates_timezone_and_optional_volume(self):
        source = candles().drop(columns="Volume")
        duplicate = source.iloc[[2]].copy()
        duplicate["Close"] = 1
        source = pd.concat([duplicate, source.iloc[::-1]], ignore_index=True)
        source["Date"] = source.Date.map(lambda date: date.tz_localize("Asia/Taipei").isoformat())
        result = detect(source)
        self.assertEqual(len(result.patterns), 1)
        self.assertEqual(result.bars.Volume.sum(), 0)
        self.assertEqual(len(result.bars), 5)

    def test_invalid_input_and_configuration(self):
        for kwargs in ({"start": "bad"}, {"end": "bad"}, {"start": "2026-01-01", "end": "2025-01-01"}, {"period": "MK"}):
            with self.subTest(kwargs=kwargs), self.assertRaises(ValueError):
                detect(candles(), **kwargs)
        with self.assertRaises(ValueError):
            detect(candles().drop(columns="Close"))
        for changes in (
            {"max_difference_pct": np.nan}, {"min_depth_pct": -1}, {"confirmation_wait_bars": 1.5},
            {"max_gap_bars": np.inf}, {"min_gap_bars": 1}, {"min_gap_bars": 4, "max_gap_bars": 3},
        ):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                detect(candles(), config=replace(mw.MwPatternConfig(), **changes))

    def test_period_defaults(self):
        self.assertEqual(mw.MwPatternConfig.for_period("日線"), mw.MwPatternConfig())
        weekly = mw.MwPatternConfig.for_period("週線")
        self.assertEqual((weekly.min_depth_pct, weekly.min_gap_bars, weekly.max_gap_bars, weekly.confirmation_wait_bars), (3, 2, 26, 12))


if __name__ == "__main__":
    unittest.main()
