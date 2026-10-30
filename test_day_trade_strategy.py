from __future__ import annotations

import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest
from unittest import mock

import pandas as pd

from Box import Day_trade_strategy as dts
import box_interval_batch_backtest as bib


def _bar(
    date: str,
    open_: float = 100.0,
    high: float = 106.0,
    low: float = 96.0,
    close: float = 101.0,
) -> dict:
    return {
        "Date": pd.Timestamp(date),
        "Open": open_,
        "High": high,
        "Low": low,
        "Close": close,
        "Volume": 1,
    }


def _bars_between(
    start: str,
    end: str,
    *,
    close_overrides: dict[str, float] | None = None,
) -> list[dict]:
    overrides = {
        pd.Timestamp(key): value
        for key, value in (close_overrides or {}).items()
    }
    return [
        _bar(value, close=overrides.get(pd.Timestamp(value), 101.0))
        for value in pd.date_range(pd.Timestamp(start), pd.Timestamp(end), freq="h")
    ]


def _range(
    display_start: str = "2026-07-01 21:00",
    display_end: str = "2026-07-02 03:00",
    *,
    mode: str = "support_resistance",
    high: float | None = 110.0,
    low: float | None = 90.0,
    reference: float | None = None,
) -> pd.DataFrame:
    return pd.DataFrame(
        [
            {
                "market_date": "2026-07-01",
                "display_start": pd.Timestamp(display_start),
                "display_end": pd.Timestamp(display_end),
                "box_render_mode": mode,
                "reference_level": pd.NA if reference is None else reference,
                "range_high": pd.NA if high is None else high,
                "range_low": pd.NA if low is None else low,
                "complete": True,
            }
        ]
    )


class BoxIntervalBacktestSessionTests(unittest.TestCase):
    def test_market_box_session_uses_dst_containing_bars(self) -> None:
        h1 = pd.DataFrame(
            _bars_between("2026-01-05 22:00", "2026-01-06 04:00")
            + _bars_between("2026-07-01 21:00", "2026-07-02 03:00")
            + _bars_between("2026-10-30 21:00", "2026-10-31 03:00")
            + _bars_between("2026-11-02 22:00", "2026-11-03 04:00")
        )
        result = dts.calculate_box_interval_diagnostics(
            h1,
            config=dts.BoxIntervalDiagnosticConfig(
                display_timezone=dts.TAIPEI_TIMEZONE,
                box_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
                box_market_session_timezone=dts.US_MARKET_TIMEZONE,
                box_market_session_start="09:30",
                box_market_session_end="16:00",
                box_h1_alignment=dts.BOX_INTERVAL_H1_ALIGNMENT_CONTAINING_BAR,
            ),
        )
        rows = {
            str(row["market_date"]): row
            for _, row in result.ranges.iterrows()
        }

        self.assertEqual(pd.Timestamp(rows["2026-01-05"]["display_start"]), pd.Timestamp("2026-01-05 22:00"))
        self.assertEqual(pd.Timestamp(rows["2026-01-05"]["display_end"]), pd.Timestamp("2026-01-06 04:00"))
        self.assertEqual(pd.Timestamp(rows["2026-07-01"]["display_start"]), pd.Timestamp("2026-07-01 21:00"))
        self.assertEqual(pd.Timestamp(rows["2026-07-01"]["display_end"]), pd.Timestamp("2026-07-02 03:00"))
        self.assertEqual(pd.Timestamp(rows["2026-10-30"]["display_start"]), pd.Timestamp("2026-10-30 21:00"))
        self.assertEqual(pd.Timestamp(rows["2026-10-30"]["display_end"]), pd.Timestamp("2026-10-31 03:00"))
        self.assertEqual(pd.Timestamp(rows["2026-11-02"]["display_start"]), pd.Timestamp("2026-11-02 22:00"))
        self.assertEqual(pd.Timestamp(rows["2026-11-02"]["display_end"]), pd.Timestamp("2026-11-03 04:00"))
        self.assertTrue((result.ranges["bar_count"] == 7).all())

    def test_market_box_session_skips_empty_regular_session_date(self) -> None:
        h1 = pd.DataFrame(
            _bars_between("2026-07-17 21:00", "2026-07-18 03:00")
            + [_bar("2026-07-20 06:00")]
        )
        result = dts.calculate_box_interval_diagnostics(
            h1,
            config=dts.BoxIntervalDiagnosticConfig(
                display_timezone=dts.TAIPEI_TIMEZONE,
                box_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
                box_market_session_timezone=dts.US_MARKET_TIMEZONE,
                box_market_session_start="09:30",
                box_market_session_end="16:00",
            ),
        )
        market_dates = set(result.ranges["market_date"].astype(str))

        self.assertIn("2026-07-17", market_dates)
        self.assertNotIn("2026-07-19", market_dates)

    def test_market_box_session_keeps_partial_regular_session_for_diagnostics(self) -> None:
        h1 = pd.DataFrame(
            _bars_between("2026-07-20 21:00", "2026-07-20 23:00")
        )
        result = dts.calculate_box_interval_diagnostics(
            h1,
            config=dts.BoxIntervalDiagnosticConfig(
                display_timezone=dts.TAIPEI_TIMEZONE,
                box_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
                box_market_session_timezone=dts.US_MARKET_TIMEZONE,
                box_market_session_start="09:30",
                box_market_session_end="16:00",
            ),
        )

        self.assertEqual(len(result.ranges), 1)
        row = result.ranges.iloc[0]
        self.assertEqual(row["market_date"], "2026-07-20")
        self.assertEqual(int(row["bar_count"]), 3)
        self.assertFalse(bool(row["complete"]))

    def test_market_backtest_window_uses_next_nyse_session(self) -> None:
        h1 = pd.DataFrame(
            [_bar("2026-07-02 03:00")]
            + _bars_between(
                "2026-07-02 21:00",
                "2026-07-03 03:00",
                close_overrides={
                    "2026-07-02 21:00": 111.0,
                    "2026-07-02 22:00": 105.0,
                },
            )
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            backtest_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
            display_timezone=dts.TAIPEI_TIMEZONE,
            backtest_market_session_timezone=dts.US_MARKET_TIMEZONE,
            backtest_market_session_start="09:30",
            backtest_market_session_end="16:00",
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(pd.Timestamp(trade["trade_start"]), pd.Timestamp("2026-07-02 21:00"))
        self.assertEqual(pd.Timestamp(trade["trade_end"]), pd.Timestamp("2026-07-03 03:00"))

    def test_market_backtest_skips_weekend_to_monday_session(self) -> None:
        h1 = pd.DataFrame(
            [_bar("2026-07-04 03:00")]
            + _bars_between(
                "2026-07-06 21:00",
                "2026-07-07 03:00",
                close_overrides={
                    "2026-07-06 21:00": 111.0,
                    "2026-07-06 22:00": 105.0,
                },
            )
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(display_start="2026-07-03 21:00", display_end="2026-07-04 03:00"),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            backtest_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
            display_timezone=dts.TAIPEI_TIMEZONE,
            backtest_market_session_timezone=dts.US_MARKET_TIMEZONE,
            backtest_market_session_start="09:30",
            backtest_market_session_end="16:00",
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
        )

        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(pd.Timestamp(trade["trade_start"]), pd.Timestamp("2026-07-06 21:00"))
        self.assertEqual(pd.Timestamp(trade["trade_end"]), pd.Timestamp("2026-07-07 03:00"))

    def test_complete_market_backtest_window_skips_weekend_candidates(self) -> None:
        h1 = pd.DataFrame(
            [_bar("2026-07-18 03:00")]
            + _bars_between("2026-07-20 21:00", "2026-07-21 03:00")
        )
        window = dts.complete_box_interval_backtest_window(
            h1,
            "2026-07-18 03:00",
            backtest_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
            display_timezone=dts.TAIPEI_TIMEZONE,
            backtest_market_session_timezone=dts.US_MARKET_TIMEZONE,
            backtest_market_session_start="09:30",
            backtest_market_session_end="16:00",
        )

        self.assertIsNotNone(window)
        assert window is not None
        self.assertEqual(window[0], pd.Timestamp("2026-07-20 21:00"))
        self.assertEqual(window[1], pd.Timestamp("2026-07-21 03:00"))

    def test_market_backtest_requires_complete_window(self) -> None:
        h1 = pd.DataFrame(
            [_bar("2026-07-02 03:00")]
            + _bars_between(
                "2026-07-02 21:00",
                "2026-07-03 02:00",
                close_overrides={
                    "2026-07-02 21:00": 111.0,
                    "2026-07-02 22:00": 105.0,
                },
            )
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            backtest_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
            display_timezone=dts.TAIPEI_TIMEZONE,
            backtest_market_session_timezone=dts.US_MARKET_TIMEZONE,
            backtest_market_session_start="09:30",
            backtest_market_session_end="16:00",
        )

        self.assertTrue(result.trades.empty)

    def test_default_cross_day_backtest_window_starts_after_completed_box(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=105.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(pd.Timestamp(trade["trade_start"]), pd.Timestamp("2026-07-02 04:00"))
        self.assertEqual(pd.Timestamp(trade["trade_end"]), pd.Timestamp("2026-07-03 03:00"))
        self.assertEqual(pd.Timestamp(trade["entry_date"]), pd.Timestamp("2026-07-02 05:00"))
        self.assertEqual(trade["entry_price"], 105.0)
        self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")

    def test_same_day_backtest_window_uses_next_matching_start_time(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 08:00", close=111.0),
                _bar("2026-07-02 09:00", close=105.0),
                _bar("2026-07-02 13:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="08:00",
            backtest_session_end="13:00",
        )
        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(pd.Timestamp(trade["trade_start"]), pd.Timestamp("2026-07-02 08:00"))
        self.assertEqual(pd.Timestamp(trade["trade_end"]), pd.Timestamp("2026-07-02 13:00"))

    def test_missing_backtest_end_bar_skips_partial_window(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=105.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)

    def test_final_bar_does_not_open_new_trade(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=105.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="05:00",
        )
        self.assertTrue(result.trades.empty)

    def test_default_tp_mode_uses_opposite_box_edge(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=105.0),
                _bar("2026-07-02 06:00", low=89.0, close=95.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "short")
        self.assertEqual(trade["tp_level"], 90.0)
        self.assertEqual(trade["exit_reason"], "TP_LEVEL")
        self.assertEqual(trade["exit_price"], 90.0)

    def test_session_close_tp_mode_ignores_opposite_box_edge(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=105.0),
                _bar("2026-07-02 06:00", low=89.0, close=95.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")
        self.assertEqual(trade["exit_price"], 100.0)

    def test_session_close_tp_mode_still_uses_sl(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=105.0),
                _bar("2026-07-02 06:00", close=112.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["exit_reason"], "SL_LEVEL")
        self.assertEqual(trade["exit_price"], 112.0)

    def test_close_based_false_break_can_return_after_multiple_bars(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", high=115.0, close=108.0),
                _bar("2026-07-02 05:00", close=112.0),
                _bar("2026-07-02 06:00", close=111.5),
                _bar("2026-07-02 07:00", close=109.5),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(pd.Timestamp(result.trades.iloc[0]["entry_date"]), pd.Timestamp("2026-07-02 07:00"))

    def test_false_break_short_requires_previous_close_below_resistance(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=111.0),
                _bar("2026-07-02 04:00", close=112.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)

    def test_false_break_long_requires_previous_close_above_support(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=89.0),
                _bar("2026-07-02 04:00", close=88.0),
                _bar("2026-07-02 05:00", close=91.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)

    def test_first_backtest_bar_can_arm_with_preceding_h1_close(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=109.0),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(pd.Timestamp(result.trades.iloc[0]["entry_date"]), pd.Timestamp("2026-07-02 05:00"))

    def test_first_backtest_bar_without_previous_h1_cannot_arm(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)

    def test_close_equal_to_level_does_not_arm_or_return(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00"),
                _bar("2026-07-02 04:00", close=110.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)

    def test_resistance_reference_can_backtest_without_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=109.0),
                _bar("2026-07-02 04:00", close=112.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-02 06:00", close=111.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(mode="resistance_reference", high=110.0, low=None, reference=110.0),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "short")
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["sl_level"], 110.0)
        self.assertEqual(trade["exit_reason"], "SL_LEVEL")

    def test_support_reference_can_backtest_without_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=91.0),
                _bar("2026-07-02 04:00", close=88.0),
                _bar("2026-07-02 05:00", close=91.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(mode="support_reference", high=None, low=90.0, reference=90.0),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "long")
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["sl_level"], 90.0)
        self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")

    def test_box_top_false_breakdown_can_enter_long_without_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=111.0),
                _bar("2026-07-02 04:00", close=109.0),
                _bar("2026-07-02 05:00", close=111.0),
                _bar("2026-07-03 03:00", close=112.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "long")
        self.assertEqual(trade["signal_boundary"], "box_top")
        self.assertEqual(trade["signal_pattern"], "false_breakdown")
        self.assertEqual(trade["signal_level"], 110.0)
        self.assertEqual(trade["sl_level"], 110.0)
        self.assertTrue(pd.isna(trade["tp_level"]))

    def test_box_bottom_false_breakout_can_enter_short_without_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=89.0),
                _bar("2026-07-02 04:00", close=91.0),
                _bar("2026-07-02 05:00", close=89.0),
                _bar("2026-07-03 03:00", close=88.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "short")
        self.assertEqual(trade["signal_boundary"], "box_bottom")
        self.assertEqual(trade["signal_pattern"], "false_breakout")
        self.assertEqual(trade["signal_level"], 90.0)
        self.assertEqual(trade["sl_level"], 90.0)
        self.assertTrue(pd.isna(trade["tp_level"]))

    def test_single_reference_line_supports_both_directions(self) -> None:
        short_h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=99.0),
                _bar("2026-07-02 04:00", close=101.0),
                _bar("2026-07-02 05:00", close=99.0),
                _bar("2026-07-03 03:00", close=98.0),
            ]
        )
        long_h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=101.0),
                _bar("2026-07-02 04:00", close=99.0),
                _bar("2026-07-02 05:00", close=101.0),
                _bar("2026-07-03 03:00", close=102.0),
            ]
        )
        ranges = _range(mode="resistance_reference", high=100.0, low=None, reference=100.0)
        short_result = dts.backtest_box_interval_strategies(
            short_h1,
            ranges,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        long_result = dts.backtest_box_interval_strategies(
            long_h1,
            ranges,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(short_result.trades.iloc[0]["side"], "short")
        self.assertEqual(long_result.trades.iloc[0]["side"], "long")
        self.assertEqual(short_result.trades.iloc[0]["signal_boundary"], "reference")
        self.assertEqual(long_result.trades.iloc[0]["signal_boundary"], "reference")

    def test_false_break_candidate_selection_uses_latest_then_nearest(self) -> None:
        candidates = [
            {
                "side": "short",
                "signal_boundary": "box_top",
                "signal_level": 110.0,
                "armed_index": 2,
            },
            {
                "side": "long",
                "signal_boundary": "box_bottom",
                "signal_level": 90.0,
                "armed_index": 3,
            },
        ]
        selected = dts._select_box_interval_false_break_candidate(candidates, 100.0)
        self.assertEqual(selected["side"], "long")

        same_side = [
            {**candidates[0], "side": "long", "armed_index": 4},
            {**candidates[1], "side": "long", "armed_index": 4},
        ]
        selected = dts._select_box_interval_false_break_candidate(same_side, 108.0)
        self.assertEqual(selected["signal_boundary"], "box_top")

    def test_false_break_candidate_tied_opposite_sides_is_skipped(self) -> None:
        candidates = [
            {"side": "short", "signal_boundary": "box_top", "signal_level": 110.0, "armed_index": 4},
            {"side": "long", "signal_boundary": "box_bottom", "signal_level": 90.0, "armed_index": 4},
        ]
        self.assertIsNone(dts._select_box_interval_false_break_candidate(candidates, 100.0))

    def test_sl_bar_can_reverse_using_independently_armed_boundary(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-10 03:00", close=100.0),
                _bar("2026-07-10 20:00", close=105.0),
                _bar("2026-07-10 21:00", close=111.0),
                _bar("2026-07-10 22:00", high=112.0, low=88.0, close=89.0),
                _bar("2026-07-10 23:00", high=113.0, low=88.0, close=112.0),
                _bar("2026-07-11 03:00", close=115.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(display_start="2026-07-09 21:00", display_end="2026-07-10 03:00"),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            same_bar_exit_priority="sl_first",
            backtest_session_start="21:00",
            backtest_session_end="03:00",
        )
        self.assertGreaterEqual(len(result.trades), 2)
        first, second = result.trades.iloc[0], result.trades.iloc[1]
        self.assertEqual(first["side"], "short")
        self.assertEqual(first["exit_reason"], "SL_LEVEL")
        self.assertEqual(pd.Timestamp(first["exit_date"]), pd.Timestamp("2026-07-10 23:00"))
        self.assertEqual(second["side"], "long")
        self.assertEqual(pd.Timestamp(second["entry_date"]), pd.Timestamp("2026-07-10 23:00"))
        self.assertEqual(second["signal_boundary"], "box_top")
        self.assertEqual(second["signal_pattern"], "false_breakdown")

    def test_tp_bar_does_not_reverse_on_same_close(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-10 03:00", close=100.0),
                _bar("2026-07-10 20:00", close=105.0),
                _bar("2026-07-10 21:00", close=111.0),
                _bar("2026-07-10 22:00", close=89.0),
                _bar("2026-07-10 23:00", high=113.0, low=89.0, close=112.0),
                _bar("2026-07-11 03:00", close=115.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(display_start="2026-07-09 21:00", display_end="2026-07-10 03:00"),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            same_bar_exit_priority="tp_first",
            backtest_session_start="21:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades.iloc[0]["exit_reason"], "TP_LEVEL")

    def test_sp_20260710_stop_reverses_long_from_latest_top_signal(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-10 03:00", close=7580.0),
                _bar("2026-07-10 20:00", close=7588.0),
                _bar("2026-07-10 21:00", high=7604.5, low=7586.75, close=7601.5),
                _bar("2026-07-10 22:00", high=7605.75, low=7552.75, close=7584.25),
                _bar("2026-07-10 23:00", high=7606.75, low=7578.5, close=7600.25),
                _bar("2026-07-11 00:00", high=7614.0, low=7600.0, close=7612.75),
                _bar("2026-07-11 03:00", high=7627.25, low=7617.75, close=7620.75),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(
                display_start="2026-07-09 21:00",
                display_end="2026-07-10 03:00",
                high=7591.5,
                low=7585.0,
            ),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            same_bar_exit_priority="sl_first",
            backtest_session_start="21:00",
            backtest_session_end="03:00",
        )
        trades = result.trades.sort_values(["entry_date", "exit_date"]).reset_index(drop=True)
        self.assertGreaterEqual(len(trades), 2)
        self.assertEqual(trades.iloc[0]["side"], "short")
        self.assertEqual(trades.iloc[0]["exit_reason"], "SL_LEVEL")
        self.assertEqual(trades.iloc[1]["side"], "long")
        self.assertEqual(pd.Timestamp(trades.iloc[1]["entry_date"]), pd.Timestamp("2026-07-10 23:00"))
        self.assertEqual(trades.iloc[1]["signal_boundary"], "box_top")
        self.assertEqual(trades.iloc[1]["signal_level"], 7591.5)
        self.assertTrue(pd.isna(trades.iloc[1]["tp_level"]))

    def test_false_break_reverse_turns_top_short_signal_into_long(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=109.0),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-03 03:00", close=111.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            false_break_reverse_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["strategy"], "false_break_reverse")
        self.assertEqual(trade["side"], "long")
        self.assertEqual(trade["signal_boundary"], "box_top")
        self.assertEqual(trade["signal_pattern"], "false_breakout")
        self.assertEqual(trade["sl_level"], 110.0)
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")

    def test_false_break_reverse_long_uses_signal_line_close_stop(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=109.0),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-02 06:00", close=108.0),
                _bar("2026-07-03 03:00", close=111.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            false_break_reverse_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "long")
        self.assertEqual(pd.Timestamp(trade["entry_date"]), pd.Timestamp("2026-07-02 05:00"))
        self.assertEqual(pd.Timestamp(trade["exit_date"]), pd.Timestamp("2026-07-02 06:00"))
        self.assertEqual(trade["exit_reason"], "SL_LEVEL")
        self.assertEqual(trade["exit_price"], 108.0)

    def test_false_break_reverse_turns_bottom_long_signal_into_short(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=91.0),
                _bar("2026-07-02 04:00", close=89.0),
                _bar("2026-07-02 05:00", close=91.0),
                _bar("2026-07-02 06:00", close=92.0),
                _bar("2026-07-03 03:00", close=89.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            false_break_reverse_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "short")
        self.assertEqual(trade["signal_boundary"], "box_bottom")
        self.assertEqual(trade["signal_pattern"], "false_breakdown")
        self.assertEqual(trade["sl_level"], 90.0)
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["exit_reason"], "SL_LEVEL")
        self.assertEqual(trade["exit_price"], 92.0)

    def test_false_break_reverse_supports_single_reference_line(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=99.0),
                _bar("2026-07-02 04:00", close=101.0),
                _bar("2026-07-02 05:00", close=99.0),
                _bar("2026-07-03 03:00", close=101.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(mode="resistance_reference", high=100.0, low=None, reference=100.0),
            false_break_enabled=False,
            false_break_reverse_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["strategy"], "false_break_reverse")
        self.assertEqual(trade["side"], "long")
        self.assertEqual(trade["signal_boundary"], "reference")
        self.assertEqual(trade["sl_level"], 100.0)

    def test_original_and_reverse_false_break_strategies_are_independent(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=109.0),
                _bar("2026-07-02 04:00", close=111.0),
                _bar("2026-07-02 05:00", close=109.0),
                _bar("2026-07-03 03:00", close=111.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=True,
            false_break_reverse_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(set(result.trades["strategy"]), {"false_break_return", "false_break_reverse"})
        self.assertEqual(set(result.trades["side"]), {"long", "short"})
        self.assertEqual(len(result.summary), 2)

    def test_false_break_inside_only_trades_returns_to_box_interior(self) -> None:
        cases = (
            (
                [
                    _bar("2026-07-02 03:00", close=100.0),
                    _bar("2026-07-02 04:00", close=112.0),
                    _bar("2026-07-02 05:00", close=108.0),
                    _bar("2026-07-03 03:00", close=100.0),
                ],
                "short",
                "box_top",
                "false_breakout",
                90.0,
            ),
            (
                [
                    _bar("2026-07-02 03:00", close=100.0),
                    _bar("2026-07-02 04:00", close=88.0),
                    _bar("2026-07-02 05:00", close=92.0),
                    _bar("2026-07-03 03:00", close=100.0),
                ],
                "long",
                "box_bottom",
                "false_breakdown",
                110.0,
            ),
        )
        for bars, side, boundary, pattern, tp_level in cases:
            with self.subTest(side=side):
                result = dts.backtest_box_interval_strategies(
                    pd.DataFrame(bars),
                    _range(),
                    strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
                    backtest_session_start="04:00",
                    backtest_session_end="03:00",
                )
                self.assertEqual(len(result.trades), 1)
                trade = result.trades.iloc[0]
                self.assertEqual(trade["strategy"], "false_break_inside")
                self.assertEqual(trade["side"], side)
                self.assertEqual(trade["signal_boundary"], boundary)
                self.assertEqual(trade["signal_pattern"], pattern)
                self.assertEqual(trade["tp_level"], tp_level)

    def test_false_break_outside_only_trades_returns_to_box_exterior(self) -> None:
        cases = (
            (
                [
                    _bar("2026-07-02 03:00", close=112.0),
                    _bar("2026-07-02 04:00", close=108.0),
                    _bar("2026-07-02 05:00", close=112.0),
                    _bar("2026-07-02 06:00", high=131.0, low=111.0, close=129.0),
                    _bar("2026-07-03 03:00", close=129.0),
                ],
                "long",
                "box_top",
                "false_breakdown",
                130.0,
            ),
            (
                [
                    _bar("2026-07-02 03:00", close=88.0),
                    _bar("2026-07-02 04:00", close=92.0),
                    _bar("2026-07-02 05:00", close=88.0),
                    _bar("2026-07-02 06:00", high=89.0, low=69.0, close=71.0),
                    _bar("2026-07-03 03:00", close=71.0),
                ],
                "short",
                "box_bottom",
                "false_breakout",
                70.0,
            ),
        )
        for bars, side, boundary, pattern, tp_level in cases:
            with self.subTest(side=side):
                result = dts.backtest_box_interval_strategies(
                    pd.DataFrame(bars),
                    _range(),
                    strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
                    backtest_session_start="04:00",
                    backtest_session_end="03:00",
                )
                self.assertEqual(len(result.trades), 1)
                trade = result.trades.iloc[0]
                self.assertEqual(trade["strategy"], "false_break_outside")
                self.assertEqual(trade["side"], side)
                self.assertEqual(trade["signal_boundary"], boundary)
                self.assertEqual(trade["signal_pattern"], pattern)
                self.assertEqual(trade["tp_level"], tp_level)
                self.assertEqual(trade["exit_reason"], "TP_LEVEL")

    def test_new_false_break_strategies_do_not_mix_final_positions(self) -> None:
        outside_sequence = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=112.0),
                _bar("2026-07-02 04:00", close=108.0),
                _bar("2026-07-02 05:00", close=112.0),
                _bar("2026-07-03 03:00", close=112.0),
            ]
        )
        inside_result = dts.backtest_box_interval_strategies(
            outside_sequence,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        outside_result = dts.backtest_box_interval_strategies(
            outside_sequence,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(inside_result.trades.empty)
        self.assertEqual(len(outside_result.trades), 1)

    def test_false_break_outside_reference_has_no_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=101.0),
                _bar("2026-07-02 04:00", close=99.0),
                _bar("2026-07-02 05:00", close=101.0),
                _bar("2026-07-03 03:00", close=102.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(
                mode="resistance_reference",
                high=100.0,
                low=None,
                reference=100.0,
            ),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "long")
        self.assertEqual(trade["signal_boundary"], "reference")
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["sl_level"], 100.0)

    def test_false_break_inside_equal_close_does_not_complete_signal(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=100.0),
                _bar("2026-07-02 04:00", close=112.0),
                _bar("2026-07-02 05:00", close=110.0),
                _bar("2026-07-02 06:00", close=108.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(
            pd.Timestamp(result.trades.iloc[0]["entry_date"]),
            pd.Timestamp("2026-07-02 06:00"),
        )

    def test_false_break_inside_can_reenter_after_new_crossing(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=100.0),
                _bar("2026-07-02 04:00", close=112.0),
                _bar("2026-07-02 05:00", close=108.0),
                _bar("2026-07-02 06:00", close=112.0),
                _bar("2026-07-02 07:00", close=108.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 2)
        self.assertEqual(list(result.trades["exit_reason"]), ["SL_LEVEL", "TRADE_SESSION_CLOSE"])
        self.assertEqual(
            list(pd.to_datetime(result.trades["entry_date"])),
            [pd.Timestamp("2026-07-02 05:00"), pd.Timestamp("2026-07-02 07:00")],
        )

    def test_false_break_outside_session_close_mode_has_no_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=112.0),
                _bar("2026-07-02 04:00", close=108.0),
                _bar("2026-07-02 05:00", close=112.0),
                _bar("2026-07-03 03:00", high=140.0, close=120.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")

    def test_selected_strategy_overrides_legacy_boolean_flags(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=100.0),
                _bar("2026-07-02 04:00", close=112.0),
                _bar("2026-07-02 05:00", close=108.0),
                _bar("2026-07-03 03:00", close=100.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            false_break_enabled=False,
            false_break_reverse_enabled=True,
            breakout_retest_enabled=True,
            session_open_outside_retest_enabled=True,
            outside_reentry_enabled=True,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(set(result.summary["strategy"]), {"false_break_inside"})
        self.assertEqual(set(result.trades["strategy"]), {"false_break_inside"})

    def test_breakout_retest_enters_long_and_uses_projected_box_width_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", high=106.0, low=104.0, close=105.0),
                _bar("2026-07-02 04:00", high=113.0, low=105.0, close=112.0),
                _bar("2026-07-02 05:00", high=114.0, low=110.0, close=111.0),
                _bar("2026-07-02 06:00", high=131.0, low=111.0, close=129.0),
                _bar("2026-07-03 03:00", high=130.0, low=128.0, close=129.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["strategy"], "breakout_retest")
        self.assertEqual(trade["side"], "long")
        self.assertEqual(trade["signal_boundary"], "box_top")
        self.assertEqual(trade["signal_pattern"], "breakout_retest")
        self.assertEqual(trade["signal_level"], 110.0)
        self.assertEqual(pd.Timestamp(trade["entry_date"]), pd.Timestamp("2026-07-02 05:00"))
        self.assertEqual(trade["entry_price"], 110.0)
        self.assertEqual(trade["tp_level"], 130.0)
        self.assertEqual(trade["sl_level"], 110.0)
        self.assertEqual(trade["exit_reason"], "TP_LEVEL")
        self.assertEqual(trade["pnl"], 20.0)
        self.assertAlmostEqual(trade["pnl_pct"], 20.0 / 110.0 * 100.0)

    def test_breakdown_retest_enters_short_and_uses_projected_box_width_tp(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", high=96.0, low=94.0, close=95.0),
                _bar("2026-07-02 04:00", high=95.0, low=87.0, close=88.0),
                _bar("2026-07-02 05:00", high=90.0, low=86.0, close=89.0),
                _bar("2026-07-02 06:00", high=89.0, low=69.0, close=71.0),
                _bar("2026-07-03 03:00", high=72.0, low=70.0, close=71.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "short")
        self.assertEqual(trade["signal_boundary"], "box_bottom")
        self.assertEqual(trade["signal_pattern"], "breakdown_retest")
        self.assertEqual(pd.Timestamp(trade["entry_date"]), pd.Timestamp("2026-07-02 05:00"))
        self.assertEqual(trade["entry_price"], 90.0)
        self.assertEqual(trade["tp_level"], 70.0)
        self.assertEqual(trade["sl_level"], 90.0)
        self.assertEqual(trade["exit_reason"], "TP_LEVEL")
        self.assertEqual(trade["pnl"], 20.0)
        self.assertAlmostEqual(trade["pnl_pct"], 20.0 / 90.0 * 100.0)

    def test_breakout_bar_cannot_also_be_its_own_retest(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=105.0),
                _bar("2026-07-02 04:00", high=113.0, low=109.0, close=112.0),
                _bar("2026-07-03 03:00", high=114.0, low=111.0, close=113.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)

    def test_failed_breakout_retest_is_cancelled(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=105.0),
                _bar("2026-07-02 04:00", high=113.0, low=111.0, close=112.0),
                _bar("2026-07-02 05:00", high=111.0, low=108.0, close=109.0),
                _bar("2026-07-03 03:00", high=109.0, low=107.0, close=108.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)

    def test_breakout_retest_session_close_mode_has_no_tp_but_keeps_sl(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=105.0),
                _bar("2026-07-02 04:00", high=113.0, low=111.0, close=112.0),
                _bar("2026-07-02 05:00", high=114.0, low=110.0, close=111.0),
                _bar("2026-07-03 03:00", high=120.0, low=115.0, close=118.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertTrue(pd.isna(trade["tp_level"]))
        self.assertEqual(trade["sl_level"], 110.0)
        self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")

    def test_breakout_retest_requires_fresh_cross_after_stop(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=105.0),
                _bar("2026-07-02 04:00", high=113.0, low=111.0, close=112.0),
                _bar("2026-07-02 05:00", high=114.0, low=110.0, close=111.0),
                _bar("2026-07-02 06:00", high=111.0, low=108.0, close=109.0),
                _bar("2026-07-02 07:00", high=113.0, low=109.0, close=112.0),
                _bar("2026-07-02 08:00", high=114.0, low=110.0, close=111.0),
                _bar("2026-07-03 03:00", high=116.0, low=112.0, close=115.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 2)
        self.assertEqual(result.trades.iloc[0]["exit_reason"], "SL_LEVEL")
        self.assertEqual(pd.Timestamp(result.trades.iloc[1]["entry_date"]), pd.Timestamp("2026-07-02 08:00"))

    def test_breakout_retest_ignores_single_reference_lines(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=99.0),
                _bar("2026-07-02 04:00", high=102.0, low=100.0, close=101.0),
                _bar("2026-07-02 05:00", high=102.0, low=100.0, close=101.0),
                _bar("2026-07-03 03:00", close=102.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(mode="resistance_reference", high=100.0, low=None, reference=100.0),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)
        self.assertEqual(result.summary.iloc[0]["strategy"], "breakout_retest")
        self.assertEqual(result.summary.iloc[0]["trade_count"], 0)

    def test_session_open_outside_retest_first_bar_long_uses_boundary_limit_price(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", high=106.0, low=104.0, close=105.0),
                _bar("2026-07-02 04:00", open_=112.0, high=114.0, low=109.0, close=111.0),
                _bar("2026-07-02 05:00", open_=111.0, high=131.0, low=111.0, close=129.0),
                _bar("2026-07-03 03:00", high=130.0, low=128.0, close=129.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            session_open_outside_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 1)
        trade = result.trades.iloc[0]
        self.assertEqual(trade["strategy"], "session_open_outside_retest")
        self.assertEqual(trade["side"], "long")
        self.assertEqual(trade["signal_boundary"], "box_top")
        self.assertEqual(trade["signal_pattern"], "outside_open_retest")
        self.assertEqual(pd.Timestamp(trade["entry_date"]), pd.Timestamp("2026-07-02 04:00"))
        self.assertEqual(trade["entry_price"], 110.0)
        self.assertEqual(trade["tp_level"], 130.0)
        self.assertEqual(trade["sl_level"], 110.0)
        self.assertEqual(trade["exit_reason"], "TP_LEVEL")
        self.assertEqual(trade["pnl"], 20.0)

    def test_session_open_outside_retest_first_bar_short_uses_boundary_limit_price(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", high=96.0, low=94.0, close=95.0),
                _bar("2026-07-02 04:00", open_=88.0, high=91.0, low=86.0, close=89.0),
                _bar("2026-07-02 05:00", open_=89.0, high=89.0, low=69.0, close=71.0),
                _bar("2026-07-03 03:00", high=72.0, low=70.0, close=71.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            session_open_outside_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["side"], "short")
        self.assertEqual(trade["signal_boundary"], "box_bottom")
        self.assertEqual(trade["entry_price"], 90.0)
        self.assertEqual(trade["tp_level"], 70.0)
        self.assertEqual(trade["exit_reason"], "TP_LEVEL")

    def test_session_open_outside_retest_does_not_arm_when_first_open_is_inside(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=105.0),
                _bar("2026-07-02 04:00", open_=100.0, high=113.0, low=99.0, close=112.0),
                _bar("2026-07-02 05:00", open_=112.0, high=114.0, low=110.0, close=111.0),
                _bar("2026-07-03 03:00", close=115.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            session_open_outside_retest_enabled=True,
            outside_reentry_enabled=False,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertTrue(result.trades.empty)
        self.assertEqual(result.summary.iloc[0]["strategy"], "session_open_outside_retest")

    def test_session_open_outside_retest_requires_outside_close_before_reentry(self) -> None:
        h1 = pd.DataFrame(
            [
                _bar("2026-07-02 03:00", close=105.0),
                _bar("2026-07-02 04:00", open_=112.0, high=113.0, low=109.0, close=109.0),
                _bar("2026-07-02 05:00", open_=109.0, high=113.0, low=109.0, close=112.0),
                _bar("2026-07-02 06:00", open_=112.0, high=113.0, low=110.0, close=111.0),
                _bar("2026-07-02 07:00", open_=111.0, high=112.0, low=108.0, close=109.0),
                _bar("2026-07-02 08:00", open_=109.0, high=113.0, low=109.0, close=112.0),
                _bar("2026-07-02 09:00", open_=112.0, high=114.0, low=110.0, close=111.0),
                _bar("2026-07-02 10:00", open_=111.0, high=131.0, low=111.0, close=130.0),
                _bar("2026-07-03 03:00", close=129.0),
            ]
        )
        result = dts.backtest_box_interval_strategies(
            h1,
            _range(),
            false_break_enabled=False,
            session_open_outside_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            backtest_session_start="04:00",
            backtest_session_end="03:00",
        )
        self.assertEqual(len(result.trades), 2)
        self.assertEqual(pd.Timestamp(result.trades.iloc[0]["entry_date"]), pd.Timestamp("2026-07-02 06:00"))
        self.assertEqual(result.trades.iloc[0]["exit_reason"], "SL_LEVEL")
        self.assertEqual(pd.Timestamp(result.trades.iloc[1]["entry_date"]), pd.Timestamp("2026-07-02 09:00"))
        self.assertEqual(result.trades.iloc[1]["exit_reason"], "TP_LEVEL")

    def test_session_open_outside_retest_supports_single_reference_lines_without_tp(self) -> None:
        cases = (
            (
                _range(mode="resistance_reference", high=100.0, low=None, reference=100.0),
                [
                    _bar("2026-07-02 03:00", close=99.0),
                    _bar("2026-07-02 04:00", open_=102.0, high=103.0, low=100.0, close=101.0),
                    _bar("2026-07-03 03:00", close=105.0),
                ],
                "long",
            ),
            (
                _range(mode="support_reference", high=None, low=100.0, reference=100.0),
                [
                    _bar("2026-07-02 03:00", close=101.0),
                    _bar("2026-07-02 04:00", open_=98.0, high=100.0, low=97.0, close=99.0),
                    _bar("2026-07-03 03:00", close=95.0),
                ],
                "short",
            ),
        )
        for ranges, bars, expected_side in cases:
            with self.subTest(side=expected_side):
                result = dts.backtest_box_interval_strategies(
                    pd.DataFrame(bars),
                    ranges,
                    false_break_enabled=False,
                    session_open_outside_retest_enabled=True,
                    outside_reentry_enabled=False,
                    backtest_session_start="04:00",
                    backtest_session_end="03:00",
                )
                trade = result.trades.iloc[0]
                self.assertEqual(trade["side"], expected_side)
                self.assertEqual(trade["signal_boundary"], "reference")
                self.assertEqual(trade["entry_price"], 100.0)
                self.assertTrue(pd.isna(trade["tp_level"]))
                self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")

    def test_weekly_diagnostic_uses_available_weekdays_and_body_turns(self) -> None:
        dk = pd.DataFrame(
            [
                _bar("2026-07-07", open_=100.0, high=106.0, low=99.0, close=105.0),
                _bar("2026-07-08", open_=106.0, high=107.0, low=101.0, close=102.0),
                _bar("2026-07-09", open_=102.0, high=103.0, low=95.0, close=96.0),
                _bar("2026-07-10", open_=95.0, high=101.0, low=94.0, close=100.0),
            ]
        )
        result = dts.calculate_box_weekly_diagnostics(
            dk,
            start_date="2026-07-06",
            end_date="2026-07-06",
            as_of="2026-07-13",
        )
        self.assertEqual(len(result.ranges), 1)
        row = result.ranges.iloc[0]
        self.assertEqual(row["market_date"], "2026-07-06")
        self.assertEqual(row["bar_count"], 4)
        self.assertEqual(row["box_render_mode"], "support_resistance")
        self.assertEqual(row["range_high"], 106.0)
        self.assertEqual(row["range_low"], 95.0)
        self.assertTrue(row["complete"])

    def test_weekly_diagnostic_marks_current_week_incomplete(self) -> None:
        dk = pd.DataFrame(
            [
                _bar("2026-07-27", open_=100.0, close=101.0),
                _bar("2026-07-28", open_=102.0, close=100.0),
            ]
        )
        result = dts.calculate_box_weekly_diagnostics(dk, as_of="2026-07-28")
        self.assertFalse(result.ranges.iloc[0]["complete"])

    def test_weekly_backtest_uses_following_week_and_last_available_close(self) -> None:
        dk = pd.DataFrame(
            [
                _bar("2026-07-10", close=104.0),
                _bar("2026-07-13", high=109.0, low=105.0, close=108.0),
                _bar("2026-07-14", high=108.0, low=104.0, close=105.0),
                _bar("2026-07-15", high=106.0, low=100.0, close=101.0),
                _bar("2026-07-16", high=103.0, low=99.0, close=100.0),
            ]
        )
        result = dts.backtest_box_weekly_strategies(
            dk,
            _range(
                display_start="2026-07-06",
                display_end="2026-07-10",
                high=106.0,
                low=95.0,
            ),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_SESSION_CLOSE,
            as_of="2026-07-20",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(pd.Timestamp(trade["trade_start"]), pd.Timestamp("2026-07-13"))
        self.assertEqual(pd.Timestamp(trade["trade_end"]), pd.Timestamp("2026-07-17"))
        self.assertEqual(pd.Timestamp(trade["entry_date"]), pd.Timestamp("2026-07-14"))
        self.assertEqual(pd.Timestamp(trade["exit_date"]), pd.Timestamp("2026-07-16"))
        self.assertEqual(trade["exit_reason"], "TRADE_SESSION_CLOSE")

    def test_weekly_backtest_accepts_single_false_break_strategy(self) -> None:
        dk = pd.DataFrame(
            [
                _bar("2026-07-10", close=100.0),
                _bar("2026-07-13", close=112.0),
                _bar("2026-07-14", close=108.0),
                _bar("2026-07-17", close=100.0),
            ]
        )
        result = dts.backtest_box_weekly_strategies(
            dk,
            _range(
                display_start="2026-07-06",
                display_end="2026-07-10",
            ),
            strategy=dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
            as_of="2026-07-20",
        )
        self.assertEqual(len(result.trades), 1)
        self.assertEqual(result.trades.iloc[0]["strategy"], "false_break_inside")
        self.assertEqual(result.trades.iloc[0]["side"], "short")

    def test_weekly_breakout_retest_uses_boundary_limit_price(self) -> None:
        dk = pd.DataFrame(
            [
                _bar("2026-07-10", high=105.0, low=103.0, close=104.0),
                _bar("2026-07-13", high=109.0, low=107.0, close=108.0),
                _bar("2026-07-14", high=109.0, low=106.0, close=107.0),
                _bar("2026-07-15", high=118.0, low=107.0, close=117.0),
                _bar("2026-07-17", high=119.0, low=116.0, close=118.0),
            ]
        )
        result = dts.backtest_box_weekly_strategies(
            dk,
            _range(
                display_start="2026-07-06",
                display_end="2026-07-10",
                high=106.0,
                low=95.0,
            ),
            false_break_enabled=False,
            breakout_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            as_of="2026-07-20",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["strategy"], "breakout_retest")
        self.assertEqual(trade["entry_price"], 106.0)
        self.assertEqual(trade["tp_level"], 117.0)
        self.assertEqual(trade["exit_reason"], "TP_LEVEL")

    def test_weekly_session_open_outside_retest_uses_first_trading_day_open(self) -> None:
        dk = pd.DataFrame(
            [
                _bar("2026-07-10", close=104.0),
                _bar("2026-07-13", open_=108.0, high=109.0, low=106.0, close=107.0),
                _bar("2026-07-14", open_=107.0, high=118.0, low=107.0, close=117.0),
                _bar("2026-07-17", high=119.0, low=116.0, close=118.0),
            ]
        )
        result = dts.backtest_box_weekly_strategies(
            dk,
            _range(
                display_start="2026-07-06",
                display_end="2026-07-10",
                high=106.0,
                low=95.0,
            ),
            false_break_enabled=False,
            session_open_outside_retest_enabled=True,
            outside_reentry_enabled=False,
            tp_mode=dts.BOX_INTERVAL_TP_MODE_BOX_EDGE,
            as_of="2026-07-20",
        )
        trade = result.trades.iloc[0]
        self.assertEqual(trade["strategy"], "session_open_outside_retest")
        self.assertEqual(pd.Timestamp(trade["entry_date"]), pd.Timestamp("2026-07-13"))
        self.assertEqual(trade["entry_price"], 106.0)
        self.assertEqual(trade["tp_level"], 117.0)
        self.assertEqual(trade["exit_reason"], "TP_LEVEL")

    def test_weekly_final_bar_does_not_open_new_trade(self) -> None:
        dk = pd.DataFrame(
            [
                _bar("2026-07-10", close=104.0),
                _bar("2026-07-13", close=108.0),
                _bar("2026-07-14", close=109.0),
                _bar("2026-07-17", low=104.0, close=105.0),
            ]
        )
        result = dts.backtest_box_weekly_strategies(
            dk,
            _range(display_start="2026-07-06", display_end="2026-07-10", high=106.0, low=95.0),
            false_break_enabled=True,
            outside_reentry_enabled=False,
            as_of="2026-07-20",
        )
        self.assertTrue(result.trades.empty)


class BoxIntervalBatchBacktestTests(unittest.TestCase):
    @staticmethod
    def _products() -> list[bib.BoxIntervalBatchProduct]:
        return [
            bib.BoxIntervalBatchProduct(product="SP", csv_path=Path("SP.csv")),
            bib.BoxIntervalBatchProduct(
                product="NAS",
                csv_path=Path("NAS.csv"),
                box_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
                box_session_start="22:00",
                box_session_end="02:00",
                box_market_session_timezone=dts.US_MARKET_TIMEZONE,
                box_market_session_start="09:30",
                box_market_session_end="16:00",
                backtest_session_mode=dts.BOX_INTERVAL_SESSION_MODE_MARKET,
                backtest_session_start="21:00",
                backtest_session_end="03:00",
                backtest_market_session_timezone=dts.US_MARKET_TIMEZONE,
                backtest_market_session_start="09:30",
                backtest_market_session_end="16:00",
            ),
        ]

    @staticmethod
    def _config(
        *,
        period: str = bib.PERIOD_H1,
        strategies: tuple[str, ...] = bib.DEFAULT_STRATEGIES,
    ) -> bib.BoxIntervalBatchConfig:
        return bib.BoxIntervalBatchConfig(
            start_date="2026-07-01",
            end_date="2026-07-10",
            period=period,
            strategies=strategies,
            max_workers=3,
            second_start_date="2026-08-01",
            second_end_date="2026-08-10",
        )

    @staticmethod
    def _diagnostic() -> SimpleNamespace:
        h1 = pd.DataFrame(
            [
                _bar("2026-06-30 21:00"),
                _bar("2026-07-01 21:00"),
                _bar("2026-07-11 03:00"),
            ]
        )
        return SimpleNamespace(h1=h1, ranges=pd.DataFrame([{"complete": True}]))

    @staticmethod
    def _backtest_result(strategy: str) -> SimpleNamespace:
        return SimpleNamespace(
            summary=pd.DataFrame(
                [
                    {
                        "strategy": strategy,
                        "trade_count": 2,
                        "total_pnl": 12.5,
                        "average_pnl": 6.25,
                        "win_rate_pct": 50.0,
                    }
                ]
            )
        )

    def test_batch_loads_and_calculates_each_product_once(self) -> None:
        progress: list[dict] = []

        def backtest(*_args, **kwargs):
            return self._backtest_result(kwargs["strategy"])

        with (
            mock.patch("box_interval_batch_backtest.kv.load_ohlcv", return_value=self._diagnostic().h1) as load,
            mock.patch("box_interval_batch_backtest.kv.filter_by_date", side_effect=lambda data, *_: data),
            mock.patch(
                "box_interval_batch_backtest.dts.calculate_box_interval_diagnostics",
                return_value=self._diagnostic(),
            ) as calculate,
            mock.patch(
                "box_interval_batch_backtest.dts.backtest_box_interval_strategies",
                side_effect=backtest,
            ) as run_strategy,
        ):
            result = bib.run_box_interval_batch_backtest(
                self._products(),
                self._config(),
                progress_callback=progress.append,
            )

        self.assertEqual(load.call_count, 2)
        self.assertEqual(calculate.call_count, 4)
        self.assertEqual(run_strategy.call_count, 28)
        box_starts = {
            call.kwargs["config"].market_session_start
            for call in calculate.call_args_list
        }
        self.assertEqual(box_starts, {"21:00", "22:00"})
        box_modes = {
            call.kwargs["config"].box_session_mode
            for call in calculate.call_args_list
        }
        self.assertEqual(box_modes, {"fixed", "market"})
        backtest_starts = {
            call.kwargs["backtest_session_start"]
            for call in run_strategy.call_args_list
        }
        self.assertEqual(backtest_starts, {"04:00", "21:00"})
        backtest_modes = {
            call.kwargs["backtest_session_mode"]
            for call in run_strategy.call_args_list
        }
        self.assertEqual(backtest_modes, {"fixed", "market"})
        self.assertEqual(len(result), 14)
        self.assertEqual(len(progress), 14)
        self.assertEqual(progress[-1]["completed"], 14)
        self.assertEqual(set(result["status"]), {"success"})
        self.assertTrue((result["period1_trade_count"] == 2).all())
        self.assertTrue((result["period2_trade_count"] == 2).all())
        self.assertTrue((result["period1_total_pnl"] == 12.5).all())
        self.assertTrue((result["period2_total_pnl"] == 12.5).all())
        self.assertTrue((result["diff_total_pnl"] == 0).all())

    def test_batch_product_failure_does_not_stop_other_products(self) -> None:
        strategy = dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE

        def load(path):
            if Path(path).name == "SP.csv":
                raise FileNotFoundError("missing SP")
            return self._diagnostic().h1

        with (
            mock.patch("box_interval_batch_backtest.kv.load_ohlcv", side_effect=load),
            mock.patch("box_interval_batch_backtest.kv.filter_by_date", side_effect=lambda data, *_: data),
            mock.patch(
                "box_interval_batch_backtest.dts.calculate_box_interval_diagnostics",
                return_value=self._diagnostic(),
            ),
            mock.patch(
                "box_interval_batch_backtest.dts.backtest_box_interval_strategies",
                return_value=self._backtest_result(strategy),
            ),
        ):
            result = bib.run_box_interval_batch_backtest(
                self._products(),
                self._config(strategies=(strategy,)),
            )

        sp = result[result["product"] == "SP"].iloc[0]
        nas = result[result["product"] == "NAS"].iloc[0]
        self.assertEqual(sp["status"], "error")
        self.assertIn("missing SP", sp["error"])
        self.assertEqual(nas["status"], "success")

    def test_batch_period_failure_preserves_other_period_result(self) -> None:
        strategy = dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE

        def calculate(*_args, **kwargs):
            if pd.Timestamp(kwargs["start_date"]).date().isoformat() == "2026-08-01":
                raise ValueError("period2 bad data")
            return self._diagnostic()

        with (
            mock.patch("box_interval_batch_backtest.kv.load_ohlcv", return_value=self._diagnostic().h1),
            mock.patch("box_interval_batch_backtest.kv.filter_by_date", side_effect=lambda data, *_: data),
            mock.patch(
                "box_interval_batch_backtest.dts.calculate_box_interval_diagnostics",
                side_effect=calculate,
            ),
            mock.patch(
                "box_interval_batch_backtest.dts.backtest_box_interval_strategies",
                return_value=self._backtest_result(strategy),
            ),
        ):
            result = bib.run_box_interval_batch_backtest(
                self._products()[:1],
                self._config(strategies=(strategy,)),
            )

        row = result.iloc[0]
        self.assertEqual(row["period1_status"], "success")
        self.assertEqual(row["period2_status"], "error")
        self.assertEqual(row["status"], "error")
        self.assertEqual(int(row["period1_trade_count"]), 2)
        self.assertIn("period2 bad data", row["period2_error"])
        self.assertIn("period2 bad data", row["error"])

    def test_batch_daily_period_uses_weekly_diagnostic_and_backtest(self) -> None:
        strategy = dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_OUTSIDE
        with (
            mock.patch("box_interval_batch_backtest.kv.load_ohlcv", return_value=self._diagnostic().h1),
            mock.patch("box_interval_batch_backtest.kv.filter_by_date", side_effect=lambda data, *_: data),
            mock.patch(
                "box_interval_batch_backtest.dts.calculate_box_weekly_diagnostics",
                return_value=self._diagnostic(),
            ) as calculate,
            mock.patch(
                "box_interval_batch_backtest.dts.backtest_box_weekly_strategies",
                return_value=self._backtest_result(strategy),
            ) as backtest,
        ):
            result = bib.run_box_interval_batch_backtest(
                self._products()[:1],
                self._config(period=bib.PERIOD_DAILY, strategies=(strategy,)),
            )

        self.assertEqual(calculate.call_count, 2)
        self.assertEqual(backtest.call_count, 2)
        self.assertEqual(backtest.call_args.kwargs["strategy"], strategy)
        self.assertEqual(result.iloc[0]["status"], "success")

    def test_batch_cancelled_before_start_returns_every_strategy(self) -> None:
        with mock.patch("box_interval_batch_backtest.kv.load_ohlcv") as load:
            result = bib.run_box_interval_batch_backtest(
                self._products()[:1],
                self._config(),
                stop_requested=lambda: True,
            )
        load.assert_not_called()
        self.assertEqual(len(result), len(bib.DEFAULT_STRATEGIES))
        self.assertEqual(set(result["status"]), {"cancelled"})

    def test_batch_result_save_and_load_roundtrip_metadata(self) -> None:
        result = pd.DataFrame(
            [
                {
                    "product": "SP",
                    "strategy": dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
                    "period1_trade_count": 3,
                    "period1_total_pnl": 10.5,
                    "period1_average_pnl": 3.5,
                    "period1_win_rate_pct": 66.67,
                    "period1_status": "success",
                    "period1_error": "",
                    "period2_trade_count": 4,
                    "period2_total_pnl": 15.5,
                    "period2_average_pnl": 3.875,
                    "period2_win_rate_pct": 75.0,
                    "period2_status": "success",
                    "period2_error": "",
                    "diff_trade_count": 1,
                    "diff_total_pnl": 5.0,
                    "diff_average_pnl": 0.375,
                    "diff_win_rate_pct": 8.33,
                    "status": "success",
                    "error": "",
                }
            ]
        )
        config = self._config(strategies=(dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,))
        with tempfile.TemporaryDirectory() as tmp:
            output_dir = bib.save_box_interval_batch_result(
                Path(tmp),
                result,
                config,
                self._products(),
                saved_at="2026-07-30 12:34:56",
            )
            loaded, metadata = bib.load_box_interval_batch_result(output_dir)
            metadata_payload = json.loads((output_dir / bib.RESULT_METADATA_FILENAME).read_text(encoding="utf-8"))

        self.assertEqual(output_dir.name, "20260730_123456")
        self.assertEqual(list(loaded.columns), list(bib.BATCH_RESULT_COLUMNS))
        self.assertEqual(loaded.iloc[0]["product"], "SP")
        self.assertEqual(metadata["start_date"], "2026-07-01")
        self.assertEqual(metadata["end_date"], "2026-07-10")
        self.assertEqual(metadata["second_start_date"], "2026-08-01")
        self.assertEqual(metadata["second_end_date"], "2026-08-10")
        self.assertEqual(metadata_payload["periods"][1]["start_date"], "2026-08-01")
        self.assertEqual(metadata["products"], ["SP", "NAS"])
        self.assertEqual(metadata["product_session_configs"][0]["box_session_mode"], "fixed")
        self.assertEqual(metadata["product_session_configs"][1]["box_session_mode"], "market")
        self.assertEqual(metadata["product_session_configs"][1]["backtest_session_mode"], "market")
        self.assertEqual(metadata["product_session_configs"][1]["box_session_start"], "22:00")
        self.assertEqual(metadata["product_session_configs"][1]["backtest_session_start"], "21:00")
        self.assertEqual(metadata["product_session_configs"][1]["box_market_session_start"], "09:30")
        self.assertEqual(
            metadata_payload["product_session_configs"][0]["box_market_session_timezone"],
            dts.US_MARKET_TIMEZONE,
        )
        self.assertEqual(metadata_payload["result_count"], 1)

    def test_batch_result_load_fills_missing_columns(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / bib.RESULT_CSV_FILENAME
            pd.DataFrame(
                [
                    {
                        "product": "SP",
                        "strategy": dts.BOX_INTERVAL_STRATEGY_FALSE_BREAK_INSIDE,
                        "trade_count": 1,
                    }
                ]
            ).to_csv(csv_path, index=False, encoding="utf-8-sig")
            loaded, metadata = bib.load_box_interval_batch_result(csv_path)

        self.assertEqual(metadata, {})
        self.assertEqual(list(loaded.columns), list(bib.BATCH_RESULT_COLUMNS))
        self.assertEqual(int(loaded.iloc[0]["period1_trade_count"]), 1)
        self.assertEqual(str(loaded.iloc[0]["period2_trade_count"]), "")
        self.assertEqual(str(loaded.iloc[0]["period2_status"]), "")
        self.assertEqual(str(loaded.iloc[0]["status"]), "")

    def test_batch_result_load_empty_file_fails(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / bib.RESULT_CSV_FILENAME
            csv_path.write_text("", encoding="utf-8")
            with self.assertRaises(ValueError):
                bib.load_box_interval_batch_result(csv_path)


if __name__ == "__main__":
    unittest.main()
